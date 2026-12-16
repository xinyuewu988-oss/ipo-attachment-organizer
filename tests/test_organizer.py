import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from docx import Document

from ipo_organizer.attachment_matcher import match_attachments
import ipo_organizer.organizer as organizer
from ipo_organizer.organizer import apply_review
from ipo_organizer.reporting import write_reports
from ipo_organizer.scanner import ProjectScanner
from ipo_organizer.working_paper_analyzer import (
    analyze_selected_directory,
    select_working_paper_directory,
)


def _make_run(base, shared=False):
    root = base / "project"
    paper_dir = root / "Working_Papers"
    source_dir = root / "Original_Documents"
    paper_dir.mkdir(parents=True)
    source_dir.mkdir(parents=True)
    document = Document()
    document.add_paragraph("4-3-2 客户销售核查")
    document.add_paragraph("客户名称：客户甲")
    document.add_paragraph("合同编号：HT2025-001")
    document.add_paragraph("附件1：客户甲销售合同")
    if shared:
        document.add_paragraph("附件2：客户甲销售合同")
    paper_path = paper_dir / "4-3-2 客户销售核查.docx"
    document.save(paper_path)
    source = source_dir / "客户甲销售合同.txt"
    source.write_text("客户名称：客户甲；合同编号 HT2025-001；销售合同", encoding="utf-8")
    source_hash = sha256(source.read_bytes()).hexdigest()

    scanner = ProjectScanner(root, base / "outputs", ocr_backend="none")
    scanner.scan()
    selection = select_working_paper_directory(root, scanner.output)
    analyses = analyze_selected_directory(scanner, selection)
    matching = match_attachments(scanner, selection, analyses)
    run_dir = base / "run"
    write_reports(scanner, run_dir, "organizer-test", selection, analyses, matching)
    return run_dir, source, source_hash


def _set_decisions(review_file, decision, **updates):
    with review_file.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        columns = reader.fieldnames
    assert rows
    for key, value in updates.items():
        rows[0][key] = value
    rows[0]["decision"] = decision
    with review_file.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def test_dry_run_then_explicit_apply_copies_approved_source_and_logs_it(tmp_path):
    run_dir, source, original_hash = _make_run(tmp_path)
    review_file = run_dir / "Attachment_Review_Template.csv"
    _set_decisions(review_file, "approved")

    preview = apply_review(run_dir, review_file)
    assert preview["files_copied"] == 0
    assert not (run_dir / "Organized_Attachments").exists()
    assert source.read_bytes() and sha256(source.read_bytes()).hexdigest() == original_hash
    preview_rows = list(csv.DictReader(
        (run_dir / "Copy_Preview.csv").open("r", encoding="utf-8-sig", newline="")))
    assert any(row["status"] == "would_copy" for row in preview_rows)

    applied = apply_review(run_dir, review_file, apply=True)
    assert applied["files_copied"] == 1
    copied_rows = list(csv.DictReader(
        (run_dir / "Copy_Preview.csv").open("r", encoding="utf-8-sig", newline="")))
    copied = next(row for row in copied_rows if row["status"] == "copied")
    destination = Path(copied["output_path"])
    assert destination.read_bytes() == source.read_bytes()
    assert sha256(destination.read_bytes()).hexdigest() == original_hash
    assert sha256(source.read_bytes()).hexdigest() == original_hash

    with sqlite3.connect(run_dir / "Database" / "project_index.sqlite") as connection:
        assert connection.execute(
            "select count(*) from organization_operations where action='copy' and status='copied'"
        ).fetchone()[0] == 1
        assert connection.execute(
            "select count(*) from attachment_matches where review_status='approved'"
        ).fetchone()[0] == 1
    events = [json.loads(line) for line in
              (run_dir / "operation_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(event["event"] == "attachment_reviewed" and event["status"] == "copied"
               for event in events)


def test_apply_rejects_changed_source_and_does_not_copy_it(tmp_path):
    run_dir, source, _ = _make_run(tmp_path)
    review_file = run_dir / "Attachment_Review_Template.csv"
    _set_decisions(review_file, "approved")
    source.write_text("external edit after scan", encoding="utf-8")

    result = apply_review(run_dir, review_file, apply=True)

    assert result["files_copied"] == 0
    rows = list(csv.DictReader(
        (run_dir / "Copy_Preview.csv").open("r", encoding="utf-8-sig", newline="")))
    assert rows[0]["status"] == "source_changed_since_scan"
    assert not (run_dir / "Organized_Attachments").exists()


def test_apply_requires_explicit_approval_and_rejects_unsafe_output_folder(tmp_path):
    run_dir, _, _ = _make_run(tmp_path / "pending")
    review_file = run_dir / "Attachment_Review_Template.csv"
    result = apply_review(run_dir, review_file, apply=True)
    assert result["files_copied"] == 0
    assert not (run_dir / "Organized_Attachments").exists()

    other_run, _, _ = _make_run(tmp_path / "unsafe")
    other_review = other_run / "Attachment_Review_Template.csv"
    _set_decisions(other_review, "approved", output_folder="../outside")
    result = apply_review(other_run, other_review, apply=True)
    assert result["files_copied"] == 0
    rows = list(csv.DictReader(
        (other_run / "Copy_Preview.csv").open("r", encoding="utf-8-sig", newline="")))
    assert rows[0]["status"] == "invalid_output_folder"


def test_apply_refuses_reparse_point_organized_directory(tmp_path, monkeypatch):
    run_dir, _, _ = _make_run(tmp_path / "linked")
    review_file = run_dir / "Attachment_Review_Template.csv"
    _set_decisions(review_file, "approved")
    organized_root = run_dir / "Organized_Attachments"
    original_check = organizer._is_reparse_point
    monkeypatch.setattr(
        organizer, "_is_reparse_point",
        lambda path: Path(path) == organized_root or original_check(path),
    )

    result = apply_review(run_dir, review_file, apply=True)

    assert result["files_copied"] == 0
    rows = list(csv.DictReader(
        (run_dir / "Copy_Preview.csv").open("r", encoding="utf-8-sig", newline="")))
    assert rows[0]["status"] == "organized_directory_is_reparse_point"
    assert not organized_root.exists()


def test_shared_source_and_repeat_apply_do_not_duplicate_files(tmp_path):
    run_dir, _, _ = _make_run(tmp_path, shared=True)
    review_file = run_dir / "Attachment_Review_Template.csv"
    with review_file.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        rows, columns = list(reader), reader.fieldnames
    assert len(rows) >= 2
    for row in rows:
        row["decision"] = "approved"
    with review_file.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

    assert apply_review(run_dir, review_file, apply=True)["files_copied"] == 1
    assert apply_review(run_dir, review_file, apply=True)["files_copied"] == 0
    with (run_dir / "Attachment_Index.csv").open(encoding="utf-8-sig", newline="") as stream:
        index = list(csv.DictReader(stream))
    assert len({row["organized_file_path"] for row in index if row["organized_file_path"]}) == 1
    assert any(row["operation_status"] == "reused_copy" for row in index)


def test_existing_destination_gets_unique_name_without_overwriting(tmp_path):
    run_dir, _, _ = _make_run(tmp_path)
    review_file = run_dir / "Attachment_Review_Template.csv"
    _set_decisions(review_file, "approved")
    apply_review(run_dir, review_file)
    with (run_dir / "Copy_Preview.csv").open(encoding="utf-8-sig", newline="") as stream:
        planned = Path(next(csv.DictReader(stream))["output_path"])
    planned.parent.mkdir(parents=True)
    planned.write_text("existing file", encoding="utf-8")

    assert apply_review(run_dir, review_file, apply=True)["files_copied"] == 1
    assert planned.read_text(encoding="utf-8") == "existing file"
    assert apply_review(run_dir, review_file, apply=True)["files_copied"] == 0
