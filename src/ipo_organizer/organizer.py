import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import uuid

from .attachment_index import write_attachment_index


REVIEW_COLUMNS = {
    "paper_file_id", "target_id", "candidate_file_id", "decision",
    "output_folder", "output_name", "review_note",
}


def _hash_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_default_component(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value)).strip(" .")
    value = value[:150].rstrip(" .")
    if not value or value in {".", ".."}:
        return "Unsorted"
    return value


def _is_reparse_point(path):
    try:
        info = Path(path).lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & 0x400))


def _validate_user_component(value, label):
    value = value.strip()
    if (not value or value in {".", ".."} or Path(value).is_absolute()
            or "/" in value or "\\" in value
            or re.search(r'[<>:"|?*\x00-\x1f]', value)
            or value.endswith((" ", "."))):
        raise ValueError(f"invalid_{label}")
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", value, re.I):
        raise ValueError(f"invalid_{label}")
    return value[:180]


def _csv_safe(value):
    value = "" if value is None else str(value)
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


def _load_run(database_path):
    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT run_id, project_root FROM runs ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            raise ValueError("run_database_empty")
        return row["run_id"], Path(row["project_root"]).resolve()


def _load_matches(database_path, run_id):
    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row
        return {
            (row["paper_file_id"], row["target_id"], row["candidate_file_id"]): dict(row)
            for row in connection.execute(
                """SELECT m.run_id, m.paper_file_id, m.target_id, m.candidate_file_id,
                          m.match_level, m.match_method, m.review_status, f.file_path, f.file_name,
                          f.sha256, f.archive_path, f.extraction_status, f.duplicate_of,
                          t.target_label, t.attachment_number, w.paper_number, w.paper_name
                   FROM attachment_matches m
                   JOIN files f ON f.run_id=m.run_id AND f.file_id=m.candidate_file_id
                   JOIN matching_targets t ON t.run_id=m.run_id
                       AND t.paper_file_id=m.paper_file_id AND t.target_id=m.target_id
                   JOIN working_papers w ON w.run_id=m.run_id AND w.file_id=m.paper_file_id
                   WHERE m.run_id=?""",
                (run_id,),
            )
        }


def _read_review(review_path, matches):
    rows = []
    seen = set()
    with Path(review_path).open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not REVIEW_COLUMNS.issubset(reader.fieldnames):
            raise ValueError("review_template_columns_missing")
        for row in reader:
            key = (row["paper_file_id"].strip(), row["target_id"].strip(),
                   row["candidate_file_id"].strip())
            if not all(key):
                continue
            if key not in matches:
                raise ValueError("review_row_not_in_matching_plan")
            if key in seen:
                raise ValueError("duplicate_review_row")
            seen.add(key)
            decision = (row.get("decision") or "").strip().casefold()
            if decision not in {"", "pending", "approved", "rejected"}:
                raise ValueError("invalid_review_decision")
            item = matches[key].copy()
            item.update({
                "decision": decision,
                "output_folder": (row.get("output_folder") or "").strip(),
                "output_name": (row.get("output_name") or "").strip(),
                "review_note": (row.get("review_note") or "").strip(),
            })
            rows.append(item)
    if seen != set(matches):
        raise ValueError("review_template_missing_candidate_rows")
    return rows


def _destination(item, organized_root):
    if _is_reparse_point(organized_root):
        raise ValueError("organized_directory_is_reparse_point")
    if item["output_folder"]:
        folder = _validate_user_component(item["output_folder"], "output_folder")
    else:
        label = " ".join(value for value in
                         (item["paper_number"], item["paper_name"]) if value)
        folder = _safe_default_component(label or f"Working_Paper_{item['paper_file_id'][:8]}")
    source_name = Path(item["file_name"]).name
    if item["output_name"]:
        name = _validate_user_component(item["output_name"], "output_name")
        source_suffix = Path(source_name).suffix
        if not Path(name).suffix:
            name += source_suffix
        elif Path(name).suffix.casefold() != source_suffix.casefold():
            raise ValueError("output_extension_must_match_source")
    else:
        name = _safe_default_component(source_name)
    destination_folder = organized_root / folder
    if _is_reparse_point(destination_folder):
        raise ValueError("destination_folder_is_reparse_point")
    destination = destination_folder / name
    run_dir = organized_root.parent.resolve()
    if (not organized_root.resolve().is_relative_to(run_dir)
            or not destination.resolve().is_relative_to(organized_root.resolve())):
        raise ValueError("destination_outside_organized_directory")
    return destination


def _validate_source(item, project_root):
    if item["archive_path"] or "!/" in item["file_path"]:
        raise ValueError("archive_member_copy_not_supported")
    source_path = Path(item["file_path"]).absolute()
    if not source_path.is_relative_to(project_root):
        raise ValueError("source_path_outside_project_or_not_file")
    cursor = Path(source_path.anchor)
    for part in source_path.parts[1:]:
        cursor /= part
        if _is_reparse_point(cursor):
            raise ValueError("source_reparse_point")
    source = source_path.resolve(strict=True)
    if not source.is_relative_to(project_root) or not source.is_file():
        raise ValueError("source_path_outside_project_or_not_file")
    info = source.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("source_not_regular_file")
    if not item["sha256"] or _hash_file(source) != item["sha256"]:
        raise ValueError("source_changed_since_scan")
    return source


def _write_csv(path, columns, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows([{key: _csv_safe(value) for key, value in row.items()}
                          for row in rows])


def _set_review_statuses(database_path, run_id, rows):
    timestamp = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(database_path) as connection, connection:
        for item in rows:
            if item["decision"] not in {"approved", "rejected"}:
                connection.execute(
                    """UPDATE attachment_matches SET review_status='pending_review'
                       WHERE run_id=? AND paper_file_id=? AND target_id=? AND candidate_file_id=?""",
                    (run_id, item["paper_file_id"], item["target_id"],
                     item["candidate_file_id"]),
                )
                continue
            connection.execute(
                """UPDATE attachment_matches SET review_status=?
                   WHERE run_id=? AND paper_file_id=? AND target_id=? AND candidate_file_id=?""",
                (item["decision"], run_id, item["paper_file_id"], item["target_id"],
                 item["candidate_file_id"]),
            )
            connection.execute(
                """INSERT INTO organization_operations
                   (operation_id, run_id, paper_file_id, target_id, candidate_file_id,
                    source_path, output_path, action, status, details_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, 'review', ?, ?, ?)""",
                (uuid.uuid4().hex, run_id, item["paper_file_id"], item["target_id"],
                 item["candidate_file_id"], item["file_path"], item["decision"],
                 json.dumps({"review_note": item["review_note"]}, ensure_ascii=True), timestamp),
            )
        connection.execute(
            """UPDATE matching_targets SET review_status=CASE
                 WHEN EXISTS (SELECT 1 FROM attachment_matches m
                    WHERE m.run_id=matching_targets.run_id
                      AND m.paper_file_id=matching_targets.paper_file_id
                      AND m.target_id=matching_targets.target_id
                      AND m.review_status='approved') THEN 'approved'
                 WHEN NOT EXISTS (SELECT 1 FROM attachment_matches m
                    WHERE m.run_id=matching_targets.run_id
                      AND m.paper_file_id=matching_targets.paper_file_id
                      AND m.target_id=matching_targets.target_id
                      AND m.review_status='pending_review') THEN 'rejected'
                 ELSE 'pending_review' END
               WHERE run_id=? AND EXISTS (SELECT 1 FROM attachment_matches m
                    WHERE m.run_id=matching_targets.run_id
                      AND m.paper_file_id=matching_targets.paper_file_id
                      AND m.target_id=matching_targets.target_id)""",
            (run_id,),
        )


def _insert_operation(database_path, run_id, item, action, status, output_path=None,
                      details=None, operation_id=None):
    operation_id = operation_id or uuid.uuid4().hex
    with sqlite3.connect(database_path) as connection, connection:
        connection.execute(
            """INSERT INTO organization_operations
               (operation_id, run_id, paper_file_id, target_id, candidate_file_id,
                source_path, output_path, action, status, details_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (operation_id, run_id, item["paper_file_id"], item["target_id"],
             item["candidate_file_id"], item["file_path"],
             str(output_path) if output_path else None, action, status,
             json.dumps(details or {}, ensure_ascii=True), datetime.now(timezone.utc).isoformat()),
        )
    return operation_id


def _update_operation(database_path, operation_id, status, output_path=None, details=None):
    with sqlite3.connect(database_path) as connection, connection:
        connection.execute(
            """UPDATE organization_operations
               SET status=?, output_path=COALESCE(?, output_path), details_json=?
               WHERE operation_id=?""",
            (status, str(output_path) if output_path else None,
             json.dumps(details or {}, ensure_ascii=True), operation_id),
        )


def _recorded_copy(database_path, run_id, destination):
    with sqlite3.connect(database_path) as connection:
        return connection.execute(
            """SELECT 1 FROM organization_operations WHERE run_id=? AND output_path=?
               AND action='copy' AND status='copied' LIMIT 1""",
            (run_id, str(destination)),
        ).fetchone() is not None


def _verified_previous_copy(database_path, run_id, destination, expected_hash):
    try:
        return (_recorded_copy(database_path, run_id, destination)
                and not _is_reparse_point(destination) and destination.is_file()
                and _hash_file(destination) == expected_hash)
    except OSError:
        return False


def _unique_destination(destination, expected_hash):
    return destination.with_name(
        f"{destination.stem[:120]}__{expected_hash[:12]}{destination.suffix}")


def _write_organized_index(run_dir, database_path, run_id, review_rows, operation_rows):
    with sqlite3.connect(database_path) as connection:
        copies = {
            (paper, target, candidate): output
            for paper, target, candidate, output in connection.execute(
                """SELECT paper_file_id,target_id,candidate_file_id,output_path
                   FROM organization_operations WHERE run_id=? AND action='copy'
                     AND status IN ('copied','already_copied','reused_copy')
                   ORDER BY created_at""", (run_id,))
        }
    rows = []
    for item, operation in zip(review_rows, operation_rows):
        key = (item["paper_file_id"], item["target_id"], item["candidate_file_id"])
        rows.append({"paper_file_id": key[0], "working_paper_number": item["paper_number"],
                     "working_paper_name": item["paper_name"], "target_id": key[1],
                     "attachment_number": item["attachment_number"], "candidate_file_id": key[2],
                     "attachment_name": item["file_name"], "original_file_path": item["file_path"],
                     "organized_file_path": copies.get(key),
                     "planned_file_path": operation["output_path"],
                     "match_method": item["match_method"], "match_level": item["match_level"],
                     "review_status": item["decision"] or "pending_review",
                     "operation_status": operation["status"]})
    write_attachment_index(run_dir / "Attachment_Index.csv", rows)


def _copy_checked(source, destination, expected_hash):
    destination.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with source.open("rb") as input_stream, destination.open("xb") as output_stream:
            created = True
            shutil.copyfileobj(input_stream, output_stream, length=1024 * 1024)
            output_stream.flush()
            os.fsync(output_stream.fileno())
        shutil.copystat(source, destination, follow_symlinks=False)
        source_hash = _hash_file(source)
        copied_hash = _hash_file(destination)
        if source_hash != expected_hash or copied_hash != expected_hash:
            raise ValueError("source_changed_during_copy")
        return copied_hash
    except Exception:
        if created:
            destination.unlink(missing_ok=True)
        raise


def _append_operation_log(run_dir, event, payload):
    log_path = run_dir / "operation_log.jsonl"
    with log_path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                                 "event": event, **payload}, ensure_ascii=True) + "\n")


def _completeness_rows(database_path, run_id, rows, operation_rows):
    reports = []
    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row
        for target in connection.execute(
                """SELECT paper_file_id,target_id,target_label,source_location,match_status
                   FROM matching_targets WHERE run_id=?""", (run_id,)):
            decisions = [item["decision"] for item in rows
                         if item["paper_file_id"] == target["paper_file_id"]
                         and item["target_id"] == target["target_id"]]
            if target["match_status"] == "unmatched":
                reports.append({"paper_file_id": target["paper_file_id"],
                                "target_id": target["target_id"],
                                "issue": "no_candidate_found",
                                "details": target["target_label"],
                                "source_location": target["source_location"]})
            elif "approved" not in decisions:
                reports.append({"paper_file_id": target["paper_file_id"],
                                "target_id": target["target_id"],
                                "issue": "no_candidate_approved",
                                "details": target["target_label"],
                                "source_location": target["source_location"]})
        versions = connection.execute(
            """SELECT m.paper_file_id,m.target_id,LOWER(f.file_name) AS file_name,
                      COUNT(DISTINCT f.sha256) AS versions,GROUP_CONCAT(f.file_path) AS paths
               FROM attachment_matches m JOIN files f
                 ON f.run_id=m.run_id AND f.file_id=m.candidate_file_id
               WHERE m.run_id=? AND m.review_status='approved'
               GROUP BY m.paper_file_id,m.target_id,LOWER(f.file_name)
               HAVING COUNT(DISTINCT f.sha256)>1""", (run_id,)
        ).fetchall()
        reports.extend({
            "paper_file_id": row["paper_file_id"], "target_id": row["target_id"],
            "issue": "approved_version_conflict", "details": row["paths"],
            "source_location": "file_name",
        } for row in versions)
    for operation in operation_rows:
        if operation["status"] not in {"copied", "would_copy", "rejected", "pending_review",
                                       "already_copied", "reused_copy", "would_reuse"}:
            reports.append({"paper_file_id": operation["paper_file_id"],
                            "target_id": operation["target_id"],
                            "issue": operation["status"],
                            "details": operation["details"],
                            "source_location": operation["source_path"]})
        if operation.get("duplicate_of"):
            reports.append({"paper_file_id": operation["paper_file_id"],
                            "target_id": operation["target_id"],
                            "issue": "duplicate_source_file",
                            "details": operation["duplicate_of"],
                            "source_location": operation["source_path"]})
    return reports


def apply_review(run_directory, review_file, apply=False):
    run_dir = Path(run_directory).expanduser().resolve(strict=True)
    database_path = run_dir / "Database" / "project_index.sqlite"
    if not database_path.is_file():
        raise ValueError("run_database_not_found")
    run_id, project_root = _load_run(database_path)
    matches = _load_matches(database_path, run_id)
    review_rows = _read_review(review_file, matches)
    _set_review_statuses(database_path, run_id, review_rows)

    organized_root = run_dir / "Organized_Attachments"
    operation_rows = []
    for item in review_rows:
        decision = item["decision"]
        base = {
            "paper_file_id": item["paper_file_id"], "target_id": item["target_id"],
            "candidate_file_id": item["candidate_file_id"],
            "file_path": item["file_path"], "source_path": item["file_path"],
            "sha256": item["sha256"],
            "output_path": "",
            "action": "copy" if decision == "approved" else "review",
            "decision": decision or "pending_review", "status": "pending_review",
            "match_level": item["match_level"], "details": item["review_note"],
            "duplicate_of": None, "custom_name": bool(item["output_name"]),
        }
        if decision == "rejected":
            base["status"] = "rejected"
        elif decision == "approved":
            try:
                source = _validate_source(item, project_root)
                destination = _destination(item, organized_root)
                base["output_path"] = str(destination)
                base["source"] = source
                base["duplicate_of"] = item.get("duplicate_of")
                base["status"] = "approved"
            except (OSError, ValueError) as exc:
                base["status"] = str(exc) if isinstance(exc, ValueError) else "source_unavailable"
                base["details"] = base["status"]
        operation_rows.append(base)

    initial_groups = {}
    for item in operation_rows:
        if item["status"] == "approved":
            initial_groups.setdefault(item["output_path"].casefold(), []).append(item)
    for grouped in initial_groups.values():
        different_files = len({item["sha256"] for item in grouped}) > 1
        for item in grouped:
            destination = Path(item["output_path"])
            previous = _verified_previous_copy(database_path, run_id, destination, item["sha256"])
            occupied = destination.exists() or _is_reparse_point(destination)
            if not item["custom_name"] and not previous and (different_files or occupied):
                item["output_path"] = str(_unique_destination(destination, item["sha256"]))
                item["details"] = "unique_name_for_destination_conflict"

    destination_groups = {}
    for item in operation_rows:
        if item["status"] == "approved":
            destination_groups.setdefault(item["output_path"].casefold(), []).append(item)
    shared_with = {}
    for grouped in destination_groups.values():
        if len(grouped) > 1:
            if len({item["sha256"] for item in grouped}) == 1:
                for item in grouped[1:]:
                    shared_with[id(item)] = grouped[0]
                    item["status"] = "shared_destination"
            else:
                for item in grouped:
                    item["status"] = "destination_conflict"
                    item["details"] = "multiple_approved_rows_target_same_destination"
                continue
        primary = grouped[0]
        destination = Path(primary["output_path"])
        if destination.exists() or _is_reparse_point(destination):
            if _verified_previous_copy(database_path, run_id, destination, primary["sha256"]):
                primary["status"] = "already_copied"
                primary["details"] = "previous_copy_sha256_verified"
            else:
                primary["status"] = "destination_exists"
                primary["details"] = "destination_file_already_exists"

    if not apply:
        for item in operation_rows:
            if item["status"] == "approved":
                item["status"] = "would_copy"
            elif item["status"] == "shared_destination":
                item["status"] = ("would_reuse" if shared_with[id(item)]["status"]
                                  in {"would_copy", "already_copied"} else "copy_dependency_failed")

    operation_ids = {}
    for item in operation_rows:
        if item["decision"] not in {"approved", "rejected"}:
            continue
        op_id = _insert_operation(
            database_path, run_id, item, item["action"], "pending",
            item["output_path"] or None,
            {"decision": item["decision"], "match_level": item["match_level"]},
        )
        operation_ids[id(item)] = op_id

    if apply:
        for item in operation_rows:
            if item["status"] == "shared_destination":
                item["status"] = ("reused_copy" if shared_with[id(item)]["status"]
                                  in {"copied", "already_copied"} else "copy_dependency_failed")
                item["details"] = "shared_destination_" + item["status"]
            if item["status"] != "approved":
                if item["decision"] == "approved":
                    _update_operation(database_path, operation_ids[id(item)],
                                      item["status"], details={"reason": item["details"]})
                continue
            try:
                copied_hash = _copy_checked(item["source"], Path(item["output_path"]),
                                             item["sha256"])
                item["status"] = "copied"
                item["details"] = f"sha256_verified:{copied_hash}"
            except (OSError, ValueError) as exc:
                item["status"] = str(exc) if isinstance(exc, ValueError) else "copy_failed"
                item["details"] = item["status"]
            _update_operation(database_path, operation_ids[id(item)], item["status"],
                              Path(item["output_path"]), {"details": item["details"]})
    else:
        for item in operation_rows:
            if item["decision"] in {"approved", "rejected"}:
                _update_operation(database_path, operation_ids[id(item)], item["status"],
                                  Path(item["output_path"]) if item["output_path"] else None,
                                  {"details": item["details"]})

    report_rows = [{key: value for key, value in item.items()
                    if key not in {"source"}} for item in operation_rows]
    preview_path = run_dir / "Copy_Preview.csv"
    columns = ["paper_file_id", "target_id", "candidate_file_id", "source_path",
               "output_path", "decision", "match_level", "status", "details"]
    _write_csv(preview_path, columns, report_rows)
    _write_organized_index(run_dir, database_path, run_id, review_rows, operation_rows)

    completeness = _completeness_rows(database_path, run_id, review_rows, operation_rows)
    completeness_path = run_dir / "Completeness_Report.csv"
    _write_csv(completeness_path,
               ["paper_file_id", "target_id", "issue", "details", "source_location"],
               completeness)
    exceptions = [{key: item.get(key, "") for key in
                   ("paper_file_id", "target_id", "candidate_file_id", "status", "details", "source_path")}
                  for item in operation_rows if item["status"] not in
                  {"would_copy", "copied", "rejected", "pending_review", "already_copied",
                   "reused_copy", "would_reuse"}]
    exceptions_path = run_dir / "Organization_Exceptions.csv"
    _write_csv(exceptions_path,
               ["paper_file_id", "target_id", "candidate_file_id", "status", "details", "source_path"],
               exceptions)
    copied = sum(item["status"] == "copied" for item in operation_rows)
    summary = {
        "run_id": run_id,
        "review_rows": len(review_rows),
        "approved_rows": sum(item["decision"] == "approved" for item in review_rows),
        "rejected_rows": sum(item["decision"] == "rejected" for item in review_rows),
        "pending_rows": sum(item["decision"] in {"", "pending"} for item in review_rows),
        "files_copied": copied,
        "apply_requested": bool(apply),
        "unmatched_or_unapproved_targets": len({
            (item["paper_file_id"], item["target_id"])
            for item in completeness
            if item["issue"] in {"no_candidate_found", "no_candidate_approved"}
        }),
        "exceptions": len(exceptions),
    }
    (run_dir / "Organization_Summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _append_summary_report(run_dir / "Summary_Report.md", summary)
    for item in operation_rows:
        if item["decision"] in {"approved", "rejected"}:
            _append_operation_log(run_dir, "attachment_reviewed", {
                "paper_file_id": item["paper_file_id"], "target_id": item["target_id"],
                "candidate_file_id": item["candidate_file_id"],
                "decision": item["decision"], "status": item["status"],
                "output_path": item["output_path"] or None,
            })
    _append_operation_log(run_dir, "organization_report_created", {
        "files_copied": copied, "apply_requested": bool(apply),
    })
    return summary


def _append_summary_report(path, summary):
    marker = "## Attachment organization update\n"
    existing = Path(path).read_text(encoding="utf-8") if Path(path).exists() else ""
    existing = existing.split(marker, 1)[0].rstrip()
    section = (
        f"{marker}\n"
        f"- Review rows: {summary['review_rows']}\n"
        f"- Approved rows: {summary['approved_rows']}\n"
        f"- Rejected rows: {summary['rejected_rows']}\n"
        f"- Pending rows: {summary['pending_rows']}\n"
        f"- Files copied in this operation: {summary['files_copied']}\n"
        f"- Unmatched or unapproved targets: {summary['unmatched_or_unapproved_targets']}\n"
        f"- Organization exceptions: {summary['exceptions']}\n"
        f"- Apply requested: {summary['apply_requested']}\n"
    )
    Path(path).write_text(existing + "\n\n" + section, encoding="utf-8")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Preview or apply human-approved attachment copies.")
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("review_file", type=Path)
    parser.add_argument("--apply", action="store_true",
                        help="Copy only rows explicitly marked approved")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        summary = apply_review(args.run_directory, args.review_file, args.apply)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Review run failed: {type(exc).__name__}: {exc}")
        return 2
    print(f"Run ID: {summary['run_id']}")
    print(f"Review rows: {summary['review_rows']}")
    print(f"Files copied: {summary['files_copied']}")
    print(f"Apply requested: {summary['apply_requested']}")
    print(f"Organization exceptions: {summary['exceptions']}")
    return 0
