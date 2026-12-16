from collections import defaultdict
from datetime import datetime, timezone
from importlib.resources import files as package_files
import json
from pathlib import Path
import re
import sqlite3


SCHEMA = package_files("ipo_organizer").joinpath("schema.sql").read_text(encoding="utf-8")


def _clean(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value.encode("utf-8", errors="replace").decode("utf-8")
    return value


def build_database(scanner, database_path: Path, run_id: str, summary: dict,
                   directory_selection=None, working_paper_analyses=None,
                   matching_result=None):
    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        with connection:
            connection.execute(
                """INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, _clean(summary["root"]), datetime.now(timezone.utc).isoformat(),
                 summary["scanned_files"], summary["parsed_files"], summary["ocr_required"],
                 summary["duplicates"], summary["exceptions"]),
            )
            file_rows = []
            for record in scanner.records:
                file_rows.append((
                    run_id, record.file_id, _clean(record.name), _clean(record.path),
                    record.extension, record.size, record.created, record.modified,
                    record.sha256, record.file_type, record.status, int(record.ocr_required),
                    record.duplicate_of, _clean(record.archive_path),
                ))
            connection.executemany(
                """INSERT INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                file_rows,
            )
            classifications = scanner.classifications
            connection.executemany(
                """INSERT INTO classifications VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [(run_id, file_id, item.category_code, item.category_name, item.confidence,
                  item.reason, json.dumps(item.candidates, ensure_ascii=True),
                  int(item.needs_review))
                 for file_id, item in classifications.items()],
            )
            if directory_selection is None:
                selection_row = (run_id, "not_requested", None, "[]",
                                 "working_paper_analysis_not_requested")
            else:
                selection_row = (
                    run_id, directory_selection.status,
                    _clean(directory_selection.selected_path),
                    json.dumps(directory_selection.candidates, ensure_ascii=True),
                    directory_selection.reason,
                )
            connection.execute(
                """INSERT INTO working_paper_directory_selection VALUES (?, ?, ?, ?, ?)""",
                selection_row,
            )
            analyses = working_paper_analyses or {}
            connection.executemany(
                """INSERT INTO working_papers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(run_id, item.file_id, _clean(item.file_path), item.paper_number,
                  json.dumps(item.paper_number_candidates, ensure_ascii=True),
                  _clean(item.paper_name), _clean(item.paper_type),
                  json.dumps(item.counterparties, ensure_ascii=True),
                  json.dumps(item.contract_numbers, ensure_ascii=True),
                  json.dumps(item.transaction_numbers, ensure_ascii=True),
                  _clean(item.content_summary), item.extraction_status, item.analysis_status,
                  json.dumps(item.anomalies, ensure_ascii=True))
                 for item in analyses.values()],
            )
            reference_rows = []
            requirement_rows = []
            for item in analyses.values():
                reference_rows.extend(
                    (run_id, item.file_id, index, _clean(reference.number),
                     _clean(reference.name), _clean(reference.evidence_location),
                     _clean(reference.evidence_text))
                    for index, reference in enumerate(item.attachment_references, 1)
                )
                requirement_rows.extend(
                    (run_id, item.file_id, requirement.requirement_id,
                     json.dumps(requirement.item_types, ensure_ascii=True),
                     _clean(requirement.request_text),
                     _clean(requirement.evidence_location), requirement.status)
                    for requirement in item.required_attachments
                )
            connection.executemany(
                """INSERT INTO attachment_references VALUES (?, ?, ?, ?, ?, ?, ?)""",
                reference_rows,
            )
            connection.executemany(
                """INSERT INTO attachment_requirements VALUES (?, ?, ?, ?, ?, ?, ?)""",
                requirement_rows,
            )
            if matching_result is not None:
                connection.executemany(
                    """INSERT INTO matching_targets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [(run_id, target.paper_file_id, target.target_id, target.target_type,
                      _clean(target.target_label), _clean(target.item_type),
                      _clean(target.attachment_number), _clean(target.source_location),
                      _clean(target.source_text), target.match_status, target.review_status,
                      target.candidate_count, int(target.candidates_truncated))
                     for target in matching_result.targets],
                )
                connection.executemany(
                    """INSERT INTO attachment_matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [(run_id, item.paper_file_id, item.target_id, item.candidate_file_id,
                      item.match_level, item.rank_score, item.match_method,
                      json.dumps(item.match_reasons, ensure_ascii=True),
                      _clean(item.working_paper_location),
                      _clean(item.working_paper_evidence),
                      _clean(item.candidate_location), _clean(item.candidate_evidence),
                      item.review_status)
                     for item in matching_result.matches],
                )
            block_rows = []
            fts_rows = []
            counters = defaultdict(int)
            for block in scanner.blocks:
                file_id = block["file_id"]
                block_rows.append((
                    run_id, file_id, counters[file_id], _clean(block["location"]),
                    _clean(block["text"]),
                    json.dumps(block["details"], ensure_ascii=True, default=str),
                ))
                fts_rows.append((run_id, file_id, _clean(block["location"]), _clean(block["text"])))
                counters[file_id] += 1
            fts_rows.extend(
                (run_id, record.file_id, "file_metadata",
                 _clean(f"{record.name} {record.path}"))
                for record in scanner.records
            )
            connection.executemany(
                """INSERT INTO extracted_blocks VALUES (?, ?, ?, ?, ?, ?)""", block_rows
            )
            connection.executemany(
                """INSERT INTO document_search VALUES (?, ?, ?, ?)""", fts_rows
            )
        connection.execute("PRAGMA optimize")
    return database_path


def search(database_path: Path, query: str, limit: int = 50):
    query = query.strip()
    if not query:
        raise ValueError("search_query_empty")
    limit = max(1, min(int(limit), 500))
    database_uri = Path(database_path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri,
                         uri=True) as connection:
        connection.row_factory = sqlite3.Row
        if len(query) >= 3:
            match = '"' + query.replace('"', '""') + '"'
            rows = connection.execute(
                """SELECT f.file_id, f.file_name, f.file_path, f.file_type,
                          s.location, COALESCE(b.content, s.content) AS excerpt,
                          c.category_code,
                          c.category_name, c.confidence, c.needs_review
                   FROM document_search s
                   JOIN files f ON f.run_id=s.run_id AND f.file_id=s.file_id
                   LEFT JOIN extracted_blocks b ON b.run_id=s.run_id AND b.file_id=s.file_id
                       AND b.location=s.location AND b.content=s.content
                   LEFT JOIN classifications c ON c.run_id=f.run_id AND c.file_id=f.file_id
                   WHERE document_search MATCH ?
                   ORDER BY bm25(document_search)
                   LIMIT ?""",
                (match, limit),
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT f.file_id, f.file_name, f.file_path, f.file_type,
                          'file_metadata' AS location,
                          f.file_name || ' ' || f.file_path AS excerpt, c.category_code,
                          c.category_name, c.confidence, c.needs_review
                   FROM files f
                   LEFT JOIN classifications c ON c.run_id=f.run_id AND c.file_id=f.file_id
                   WHERE instr(f.file_name, ?) > 0 OR instr(f.file_path, ?) > 0
                   UNION ALL
                   SELECT f.file_id, f.file_name, f.file_path, f.file_type,
                          b.location, b.content AS excerpt, c.category_code,
                          c.category_name, c.confidence, c.needs_review
                   FROM extracted_blocks b
                   JOIN files f ON f.run_id=b.run_id AND f.file_id=b.file_id
                   LEFT JOIN classifications c ON c.run_id=f.run_id AND c.file_id=f.file_id
                   WHERE instr(b.content, ?) > 0
                   LIMIT ?""",
                (query, query, query, limit),
            ).fetchall()
        return [dict(row) for row in rows]
