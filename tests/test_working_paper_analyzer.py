import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from docx import Document
from openpyxl import Workbook, load_workbook

from ipo_organizer.cli import main
from ipo_organizer.reporting import write_reports
from ipo_organizer.scanner import ProjectScanner
from ipo_organizer.working_paper_analyzer import (
    analyze_selected_directory,
    analyze_working_paper,
    select_working_paper_directory,
)


def test_excel_working_paper_fields_and_reports_are_traceable(tmp_path):
    root = tmp_path / "项目"
    paper_dir = root / "工作底稿"
    paper_dir.mkdir(parents=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "销售核查"
    sheet.append(["客户名称", "合同编号", "交易编号", "附件编号", "附件名称"])
    sheet.append(["客户甲", "HT-2026-01", "TR-2026-01", "1", "销售合同"])
    sheet["A3"] = "请提供销售合同及发票"
    workbook.save(paper_dir / "4-3-2 销售核查.xlsx")

    scanner = ProjectScanner(root, tmp_path / "output", ocr_backend="none")
    scanner.scan()
    selection = select_working_paper_directory(root, scanner.output)
    analyses = analyze_selected_directory(scanner, selection)
    assert selection.status == "selected"
    assert len(analyses) == 1

    paper = next(iter(analyses.values()))
    assert paper.paper_number == "4-3-2"
    assert paper.paper_name == "销售核查"
    assert paper.paper_type == "销售核查"
    assert paper.counterparties == [{
        "name": "客户甲",
        "evidence_location": "sheet:销售核查!A1; sheet:销售核查!A2",
    }]
    assert paper.contract_numbers[0]["number"] == "HT-2026-01"
    assert paper.transaction_numbers[0]["number"] == "TR-2026-01"
    assert any(item.number == "1" and item.name == "销售合同"
               for item in paper.attachment_references)
    assert "发票" in paper.required_attachments[0].item_types
    assert paper.required_attachments[0].evidence_location == "sheet:销售核查!A3"
    assert paper.analysis_status == "needs_review"

    run_dir = tmp_path / "run"
    write_reports(scanner, run_dir, "phase3-test", selection, analyses)
    report = load_workbook(run_dir / "Working_Paper_Analysis.xlsx", data_only=True)
    assert report["Working Papers"]["C2"].value == "4-3-2"
    assert report["Attachment References"]["E2"].value == "销售合同"
    assert "Required Attachments" in report.sheetnames
    with sqlite3.connect(run_dir / "Database" / "project_index.sqlite") as connection:
        assert connection.execute("select count(*) from working_papers").fetchone()[0] == 1
        assert connection.execute("select count(*) from attachment_references").fetchone()[0] >= 1
        assert connection.execute("select count(*) from attachment_requirements").fetchone()[0] == 1


def test_word_table_fields_and_explicit_request_are_extracted(tmp_path):
    root = tmp_path / "项目"
    paper_dir = root / "工作底稿"
    paper_dir.mkdir(parents=True)
    document = Document()
    document.add_paragraph("4-3-3 客户访谈")
    table = document.add_table(rows=2, cols=4)
    for cell, value in zip(table.rows[0].cells,
                           ("客户名称", "客户乙", "合同编号", "HT-2026-02")):
        cell.text = value
    for cell, value in zip(table.rows[1].cells,
                           ("附件编号", "2", "附件名称", "访谈纪要")):
        cell.text = value
    document.add_paragraph("请补充合同及发票。")
    document.save(paper_dir / "客户访谈.docx")

    scanner = ProjectScanner(root, tmp_path / "output", ocr_backend="none")
    scanner.scan()
    selection = select_working_paper_directory(root, scanner.output)
    paper = next(iter(analyze_selected_directory(scanner, selection).values()))

    assert paper.paper_number == "4-3-3"
    assert paper.paper_name == "客户访谈"
    assert paper.counterparties[0]["name"] == "客户乙"
    assert paper.counterparties[0]["evidence_location"].endswith("table:2/r1c2")
    assert paper.contract_numbers[0]["number"] == "HT-2026-02"
    assert any(item.number == "2" and item.name == "访谈纪要"
               for item in paper.attachment_references)
    assert "发票" in paper.required_attachments[0].item_types


def test_multiple_directories_require_confirmation_and_empty_candidates_are_ignored(tmp_path):
    root = tmp_path / "项目"
    (root / "工作底稿").mkdir(parents=True)
    (root / "工作底稿" / "source.txt").write_text("synthetic", encoding="utf-8")
    (root / "客户底稿" / "子目录").mkdir(parents=True)
    (root / "客户底稿" / "source.txt").write_text("synthetic", encoding="utf-8")
    (root / "空底稿" / "仅空目录").mkdir(parents=True)

    selection = select_working_paper_directory(root, root / "output")
    assert selection.status == "needs_confirmation"
    assert len(selection.candidates) == 2
    scanner = ProjectScanner(root, root / "output", ocr_backend="none")
    scanner.scan()
    assert not analyze_selected_directory(scanner, selection)


def test_explicit_working_papers_directory_must_be_inside_project_not_output(tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    output = root / "output"
    output.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    for selected in (outside, output):
        try:
            select_working_paper_directory(root, output, selected)
        except ValueError as exc:
            assert str(exc) == "working_papers_directory_must_be_within_project_root"
        else:
            raise AssertionError("invalid working-papers directory should be rejected")


def test_conflicting_numbers_are_preserved_and_no_request_is_invented():
    record = SimpleNamespace(
        file_id="synthetic-file", file_path="", path="synthetic.xlsx",
        name="4-3-2 销售核查.xlsx", extension=".xlsx", status="ok",
    )
    analysis = analyze_working_paper(record, [{
        "location": "sheet:销售核查!A1",
        "text": "4-3-3 客户核查",
    }, {
        "location": "sheet:销售核查!A2",
        "text": "合同已签署，交易正常。",
    }])

    assert analysis.paper_number is None
    assert analysis.paper_number_candidates == ["4-3-2", "4-3-3"]
    assert "paper_number_conflict" in analysis.anomalies
    assert analysis.required_attachments == []
    assert analysis.analysis_status == "needs_review"


def test_cli_runs_analysis_for_explicit_directory(tmp_path):
    root = tmp_path / "项目"
    paper_dir = root / "working papers"
    paper_dir.mkdir(parents=True)
    workbook = Workbook()
    workbook.active["A1"] = "请提供发票"
    workbook.save(paper_dir / "4-3-4 销售核查.xlsx")

    with TemporaryDirectory(prefix=".phase3-cli-", dir=Path.cwd()) as output_base:
        assert main([str(root), "--output", output_base, "--ocr-backend", "none",
                     "--working-papers-dir", "working papers"]) == 0
        run_dir = next(Path(output_base).iterdir())
        report = load_workbook(run_dir / "Working_Paper_Analysis.xlsx", data_only=True)
        assert report["Directory Selection"]["A2"].value == "selected"
        assert report["Working Papers"]["C2"].value == "4-3-4"
