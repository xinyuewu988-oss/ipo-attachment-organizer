import csv
import json
from pathlib import Path
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from .database import build_database
from .attachment_index import write_attachment_index
from .naming import naming_suggestions


def _safe_cell(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    value = ILLEGAL_CHARACTERS_RE.sub("", str(value))[:32767]
    if value.startswith(("=", "+", "-", "@")):
        value = "'" + value
    return value


def write_reports(scanner, directory, run_id=None, directory_selection=None,
                  working_paper_analyses=None, matching_result=None, naming_rules=None):
    directory = Path(directory)
    analyses = working_paper_analyses or {}
    selection = directory_selection
    directory.mkdir(parents=True, exist_ok=False)
    semantic_classification = getattr(scanner, "semantic_classification", None)
    if semantic_classification:
        scanner.events.append({"time": datetime.now(timezone.utc).isoformat(),
                               "event": "semantic_classification", **semantic_classification})
    if matching_result is not None:
        scanner.events.append({"time": datetime.now(timezone.utc).isoformat(),
                               "event": "semantic_matching", "status": matching_result.semantic_status,
                               "requests": matching_result.semantic_attempts,
                               "errors": sorted(set(matching_result.semantic_errors))})
    inventory = directory / "File_Inventory.xlsx"
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Inventory")
    columns = ["File ID", "File Name", "File Path", "File Extension", "File Size",
               "Creation Time", "Modification Time", "SHA-256", "File Type",
               "Extraction Status", "OCR Required", "Duplicate Of",
               "Archive Path", "Issues", "Category Code", "Suggested Category",
               "Classification Reason", "Confidence", "Needs Review", "Candidates"]
    sheet.append(columns)
    for record in scanner.records:
        row = record.to_dict()
        item = scanner.classifications[record.file_id]
        sheet.append([_safe_cell(value) for value in (
            row["file_id"], row["name"], row["path"], row["extension"], row["size"],
            row["created"], row["modified"], row["sha256"], row["file_type"],
            row["status"], row["ocr_required"], row["duplicate_of"],
            row["archive_path"], "; ".join(row["issues"]),
            item.category_code, item.category_name, item.reason, item.confidence,
            item.needs_review, ", ".join(item.candidates))])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:T{len(scanner.records) + 1}"
    review = workbook.create_sheet("Classification")
    review.append(["File ID", "File Name", "File Path", "Suggested Category",
                   "Category Code", "Confidence", "Reason", "Candidates", "Needs Review"])
    for record in scanner.records:
        item = scanner.classifications[record.file_id]
        review.append([_safe_cell(value) for value in (
            record.file_id, record.name, record.path, item.category_name,
            item.category_code, item.confidence, item.reason,
            ", ".join(item.candidates), item.needs_review)])
    review.freeze_panes = "A2"
    review.auto_filter.ref = f"A1:I{len(scanner.records) + 1}"
    workbook.save(inventory)
    _record_report_write(scanner, inventory)

    content = directory / "Extracted_Text.jsonl"
    with content.open("w", encoding="utf-8", newline="\n") as stream:
        for block in scanner.blocks:
            stream.write(json.dumps(block, ensure_ascii=False) + "\n")
    _record_report_write(scanner, content)

    exceptions = directory / "Exceptions.csv"
    with exceptions.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["File ID", "File Path", "Status", "Issue"])
        for record in scanner.records:
            for issue in record.issues:
                writer.writerow([record.file_id, _safe_cell(record.path),
                                 record.status, issue])
    _record_report_write(scanner, exceptions)

    summary = scanner.summary()
    category_names = {}
    for item in scanner.classifications.values():
        category_names[item.category_code] = item.category_name
    category_lines = [
        f"- {code} {category_names[code]}: {count}"
        for code, count in summary["classifications"].items() if count
    ]
    paper_review_count = sum(
        item.analysis_status == "needs_review" for item in analyses.values()
    )
    matching_lines = "- Attachment matching status: not_requested\n"
    if matching_result is not None:
        level_counts = {
            level: sum(item.match_level == level for item in matching_result.matches)
            for level in ("HIGH", "MEDIUM", "LOW")
        }
        matching_lines = (
            f"- Attachment matching status: {matching_result.status}\n"
            f"- Matching targets: {len(matching_result.targets)}\n"
            f"- Candidate matches: {len(matching_result.matches)}\n"
            f"- Unmatched targets: {len(matching_result.unmatched_targets)}\n"
            f"- Semantic matching: {matching_result.semantic_status}\n"
            f"- Semantic requests: {matching_result.semantic_attempts}\n"
            f"- Semantic errors: {', '.join(sorted(set(matching_result.semantic_errors))) or 'none'}\n"
            f"- Match levels (heuristic): HIGH {level_counts['HIGH']}, "
            f"MEDIUM {level_counts['MEDIUM']}, LOW {level_counts['LOW']}\n"
        )
    (directory / "Summary_Report.md").write_text(
        "# File inventory summary\n\n"
        f"- Project root: {summary['root']}\n"
        f"- Files scanned: {summary['scanned_files']}\n"
        f"- Parsed files: {summary['parsed_files']}\n"
        f"- OCR required: {summary['ocr_required']}\n"
        f"- Duplicate files: {summary['duplicates']}\n"
        f"- Exceptions: {summary['exceptions']}\n"
        f"- Archive members: {summary['archive_members']}\n"
        f"- Needs classification review: {summary['needs_classification_review']}\n\n"
        f"- Semantic classification: {semantic_classification['status'] if semantic_classification else 'disabled'}\n"
        f"- Semantic classification suggestions: {semantic_classification['suggestions'] if semantic_classification else 0}\n\n"
        "## Suggested categories\n\n"
        + ("\n".join(category_lines) + "\n" if category_lines else "- None\n")
        + f"\n- Working-paper directory status: {selection.status if selection else 'not_requested'}\n"
        + f"- Working papers analyzed: {len(analyses)}\n"
        + f"- Working papers flagged for review: {paper_review_count}\n"
        + matching_lines
        + "- Working-paper analysis: Working_Paper_Analysis.xlsx\n"
        + "\n- SQLite index: Database/project_index.sqlite\n"
        "- Files copied: 0\n\n"
        "These reports record extracted references, explicit requests and heuristic candidate matches. "
        "They do not confirm matches or judge evidence sufficiency.\n",
        encoding="utf-8")
    _record_report_write(scanner, directory / "Summary_Report.md")

    analysis_report = directory / "Working_Paper_Analysis.xlsx"
    analysis_book = Workbook(write_only=True)
    selection_sheet = analysis_book.create_sheet("Directory Selection")
    selection_sheet.append(["Status", "Selected Directory", "Candidates", "Reason"])
    selection_sheet.append([
        selection.status if selection else "not_requested",
        _safe_cell(selection.selected_path) if selection else None,
        _safe_cell("; ".join(selection.candidates)) if selection else "",
        selection.reason if selection else "working_paper_analysis_not_requested",
    ])
    papers_sheet = analysis_book.create_sheet("Working Papers")
    papers_sheet.append([
        "File ID", "File Path", "Paper Number", "Number Candidates", "Paper Name",
        "Paper Type", "Counterparties", "Contract Numbers", "Transaction Numbers",
        "Content Summary", "Extraction Status", "Analysis Status", "Anomalies",
    ])
    reference_sheet = analysis_book.create_sheet("Attachment References")
    reference_sheet.append([
        "File ID", "Paper Number", "Paper Name", "Attachment Number",
        "Attachment Name", "Evidence Location", "Evidence Text",
    ])
    requirements_sheet = analysis_book.create_sheet("Required Attachments")
    requirements_sheet.append([
        "File ID", "Paper Number", "Paper Name", "Required Item Types",
        "Request Text", "Evidence Location", "Status",
    ])
    for item in analyses.values():
        papers_sheet.append([_safe_cell(value) for value in (
            item.file_id, item.file_path, item.paper_number,
            ", ".join(item.paper_number_candidates), item.paper_name, item.paper_type,
            json.dumps(item.counterparties, ensure_ascii=False),
            json.dumps(item.contract_numbers, ensure_ascii=False),
            json.dumps(item.transaction_numbers, ensure_ascii=False),
            item.content_summary, item.extraction_status, item.analysis_status,
            "; ".join(item.anomalies))])
        for reference in item.attachment_references:
            reference_sheet.append([_safe_cell(value) for value in (
                item.file_id, item.paper_number, item.paper_name, reference.number,
                reference.name, reference.evidence_location, reference.evidence_text)])
        for requirement in item.required_attachments:
            requirements_sheet.append([_safe_cell(value) for value in (
                item.file_id, item.paper_number, item.paper_name,
                ", ".join(requirement.item_types), requirement.request_text,
                requirement.evidence_location, requirement.status)])
    analysis_book.save(analysis_report)
    _record_report_write(scanner, analysis_report)

    if matching_result is not None:
        matching_report = directory / "Attachment_Matching_Plan.xlsx"
        _write_matching_report(matching_report, matching_result)
        _record_report_write(scanner, matching_report)
        review_template = directory / "Attachment_Review_Template.csv"
        _write_review_template(review_template, analyses, matching_result, naming_rules)
        _record_report_write(scanner, review_template)
        index_path = directory / "Attachment_Index.csv"
        _write_initial_index(index_path, analyses, matching_result)
        _record_report_write(scanner, index_path)
        matching_exceptions = directory / "Matching_Exceptions.csv"
        _write_matching_exceptions(matching_exceptions, scanner, selection, matching_result)
        _record_report_write(scanner, matching_exceptions)

    database_path = directory / "Database" / "project_index.sqlite"
    build_database(scanner, database_path, run_id or directory.name, summary,
                   directory_selection, analyses, matching_result)
    _record_report_write(scanner, database_path)

    log = directory / "operation_log.jsonl"
    with log.open("w", encoding="utf-8", newline="\n") as stream:
        for event in scanner.events:
            stream.write(json.dumps(event, ensure_ascii=True) + "\n")
    return summary


def _record_report_write(scanner, path):
    scanner.events.append({
        "time": datetime.now(timezone.utc).isoformat(),
        "event": "report_created",
        "file": path.name,
    })


def _write_initial_index(path, analyses, matching_result):
    targets = {(item.paper_file_id, item.target_id): item for item in matching_result.targets}
    rows = []
    for match in matching_result.matches:
        paper = analyses[match.paper_file_id]
        target = targets[(match.paper_file_id, match.target_id)]
        rows.append({"paper_file_id": match.paper_file_id,
                     "working_paper_number": paper.paper_number,
                     "working_paper_name": paper.paper_name, "target_id": match.target_id,
                     "attachment_number": target.attachment_number,
                     "candidate_file_id": match.candidate_file_id,
                     "attachment_name": match.file_name, "original_file_path": match.file_path,
                     "match_method": match.match_method, "match_level": match.match_level,
                     "review_status": match.review_status, "operation_status": "not_copied"})
    write_attachment_index(path, rows)


def _write_matching_exceptions(path, scanner, selection, matching_result):
    rows = []
    for target in matching_result.targets:
        if target.candidate_count == 0:
            rows.append(("missing_candidate", target.paper_file_id, target.target_id,
                         "", "", target.target_label))
        elif target.candidate_count > 1:
            rows.append(("ambiguous_matches", target.paper_file_id, target.target_id,
                         "", "", f"{target.candidate_count} candidates"))
    linked = {item.candidate_file_id for item in matching_result.matches}
    selected = Path(selection.selected_path).resolve() if selection and selection.selected_path else None
    names = {}
    for record in scanner.records:
        if record.duplicate_of:
            rows.append(("duplicate_file", "", "", record.file_id, record.path,
                         record.duplicate_of))
        if record.sha256:
            names.setdefault(record.name.casefold(), []).append(record)
        source = (record.archive_path or record.path).split("!/", 1)[0]
        source_path = Path(source).resolve()
        if (record.file_id not in linked and (not selected or not source_path.is_relative_to(selected))
                and record.file_type not in {"zip", "unsupported_archive"}):
            rows.append(("unlinked_file", "", "", record.file_id, record.path,
                         "No candidate link in the displayed plan"))
    for records in names.values():
        if len({record.sha256 for record in records}) > 1:
            for record in records:
                rows.append(("potential_version_conflict", "", "", record.file_id,
                             record.path, "Same filename with different SHA-256"))
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["issue", "paper_file_id", "target_id", "file_id", "file_path", "details"])
        writer.writerows([_safe_cell(value) for value in row] for row in rows)


def _write_matching_report(path, matching_result):
    target_by_key = {(item.paper_file_id, item.target_id): item
                     for item in matching_result.targets}
    workbook = Workbook(write_only=True)
    summary = workbook.create_sheet("Summary")
    summary.append(["Metric", "Value"])
    summary.append(["Status", _safe_cell(matching_result.status)])
    summary.append(["Targets", len(matching_result.targets)])
    summary.append(["Candidate matches", len(matching_result.matches)])
    summary.append(["Unmatched targets", len(matching_result.unmatched_targets)])
    for level in ("HIGH", "MEDIUM", "LOW"):
        summary.append([f"{level} matches (heuristic)",
                        sum(item.match_level == level for item in matching_result.matches)])
    summary.append(["Semantic matching", matching_result.semantic_status])
    summary.append(["Semantic requests", matching_result.semantic_attempts])
    summary.append(["Semantic errors", ", ".join(sorted(set(matching_result.semantic_errors))) or "none"])
    summary.append(["Rank score", "Heuristic ordering only; not a probability"])

    plan = workbook.create_sheet("Matching Plan")
    plan.append([
        "Working Paper File ID", "Target ID", "Target Type", "Target",
        "Required Item Type", "Attachment Number", "Candidate File ID",
        "Candidate File Name", "Candidate File Path", "Category",
        "Match Level", "Rank Score", "Match Method", "Match Reasons",
        "Working Paper Evidence Location", "Working Paper Evidence",
        "Candidate Evidence Location", "Candidate Evidence", "SHA-256",
        "Duplicate Of", "Extraction Status", "Review Status",
    ])
    for item in matching_result.matches:
        target = target_by_key[(item.paper_file_id, item.target_id)]
        plan.append([_safe_cell(value) for value in (
            item.paper_file_id, item.target_id, target.target_type,
            target.target_label, target.item_type, target.attachment_number,
            item.candidate_file_id, item.file_name, item.file_path,
            item.category_name, item.match_level, item.rank_score,
            item.match_method, "; ".join(item.match_reasons),
            item.working_paper_location, item.working_paper_evidence,
            item.candidate_location, item.candidate_evidence, item.file_sha256,
            item.duplicate_of, item.extraction_status, item.review_status,
        )])
    plan.freeze_panes = "A2"
    plan.auto_filter.ref = f"A1:V{len(matching_result.matches) + 1}"

    unmatched = workbook.create_sheet("Unmatched Targets")
    unmatched.append([
        "Working Paper File ID", "Target ID", "Target Type", "Target",
        "Required Item Type", "Attachment Number", "Source Location",
        "Source Text", "Review Status",
    ])
    for target in matching_result.unmatched_targets:
        unmatched.append([_safe_cell(value) for value in (
            target.paper_file_id, target.target_id, target.target_type,
            target.target_label, target.item_type, target.attachment_number,
            target.source_location, target.source_text, target.review_status,
        )])
    unmatched.freeze_panes = "A2"
    unmatched.auto_filter.ref = f"A1:I{len(matching_result.unmatched_targets) + 1}"
    workbook.save(path)


def _write_review_template(path, analyses, matching_result, naming_rules=None):
    papers = analyses
    targets = {(target.paper_file_id, target.target_id): target
               for target in matching_result.targets}
    suggestions = naming_suggestions(naming_rules, analyses, matching_result.targets, matching_result.matches)
    columns = [
        "paper_file_id", "working_paper_number", "working_paper_name",
        "target_id", "target_label", "attachment_number", "candidate_file_id",
        "candidate_file_name", "candidate_file_path", "match_level", "decision",
        "output_folder", "output_name", "review_note",
    ]
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for match in matching_result.matches:
            target = targets[(match.paper_file_id, match.target_id)]
            paper = papers[match.paper_file_id]
            writer.writerow({key: _safe_cell(value) for key, value in {
                "paper_file_id": match.paper_file_id,
                "working_paper_number": paper.paper_number,
                "working_paper_name": paper.paper_name,
                "target_id": target.target_id,
                "target_label": target.target_label,
                "attachment_number": target.attachment_number,
                "candidate_file_id": match.candidate_file_id,
                "candidate_file_name": match.file_name,
                "candidate_file_path": match.file_path,
                "match_level": match.match_level,
                "decision": "",
                "output_folder": suggestions.get((match.paper_file_id, match.target_id,
                                                   match.candidate_file_id), {}).get("output_folder", ""),
                "output_name": suggestions.get((match.paper_file_id, match.target_id,
                                                 match.candidate_file_id), {}).get("output_name", ""),
                "review_note": "",
            }.items()})
