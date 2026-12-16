import csv
from pathlib import Path


INDEX_COLUMNS = [
    "paper_file_id", "working_paper_number", "working_paper_name", "target_id",
    "attachment_number", "candidate_file_id", "attachment_name", "original_file_path",
    "organized_file_path", "planned_file_path", "match_method", "match_level",
    "review_status", "operation_status",
]


def write_attachment_index(path, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=INDEX_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            safe = {}
            for key, value in row.items():
                value = "" if value is None else str(value)
                safe[key] = "'" + value if value.startswith(("=", "+", "-", "@")) else value
            writer.writerow(safe)
