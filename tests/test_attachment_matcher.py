import sqlite3

from docx import Document
from openpyxl import load_workbook

from ipo_organizer.attachment_matcher import match_attachments
from ipo_organizer.reporting import write_reports
from ipo_organizer.scanner import ProjectScanner
from ipo_organizer.working_paper_analyzer import (
    analyze_selected_directory,
    select_working_paper_directory,
)


def _write_working_paper(path, number):
    path.parent.mkdir(parents=True, exist_ok=True)
    document = Document()
    document.add_paragraph(f"{number} 客户销售核查")
    document.add_paragraph("客户名称：客户甲")
    document.add_paragraph("合同编号：HT2025-001")
    document.add_paragraph("交易编号：TR2025-001")
    document.add_paragraph("附件1：客户甲销售合同")
    document.add_paragraph("请提供销售合同和发票，并补充税务机关证明文件。")
    document.add_paragraph("还请补充海关放行凭证。")
    document.save(path)


def test_matching_ranks_candidates_with_reasons_and_preserves_many_to_many(tmp_path):
    root = tmp_path / "项目"
    papers = root / "Working_Papers"
    originals = root / "Original_Documents"
    _write_working_paper(papers / "4-3-2 客户销售核查.docx", "4-3-2")
    _write_working_paper(papers / "4-3-3 客户回款核查.docx", "4-3-3")

    good_text = "客户名称：客户甲；合同编号 HT2025-001；销售合同"
    good = originals / "合同" / "客户甲销售合同.txt"
    good.parent.mkdir(parents=True)
    good.write_text(good_text, encoding="utf-8")
    duplicate = originals / "重复副本" / "合同副本.txt"
    duplicate.parent.mkdir(parents=True)
    duplicate.write_text(good_text, encoding="utf-8")
    wrong = originals / "旧版本" / "客户甲销售合同.txt"
    wrong.parent.mkdir(parents=True)
    wrong.write_text("客户名称：客户乙；合同编号 HT2024-999；销售合同", encoding="utf-8")
    invoice = originals / "客户甲发票.txt"
    invoice.write_text("客户名称：客户甲；发票", encoding="utf-8")

    scanner = ProjectScanner(root, tmp_path / "output", ocr_backend="none")
    scanner.scan()
    selection = select_working_paper_directory(root, scanner.output)
    analyses = analyze_selected_directory(scanner, selection)
    matching = match_attachments(scanner, selection, analyses)

    assert matching.status == "ready"
    assert any(target.target_type == "required_document" for target in matching.targets)
    reference_targets = {(target.paper_file_id, target.target_id)
                         for target in matching.targets
                         if target.target_type == "attachment_reference"}
    referenced = [item for item in matching.matches
                  if (item.paper_file_id, item.target_id) in reference_targets
                  and "exact_filename" in item.match_method]
    paper_ids = {paper.file_id for paper in analyses.values()}
    shared_candidate = next(item.candidate_file_id for item in referenced)
    assert {item.paper_file_id for item in referenced
            if item.candidate_file_id == shared_candidate} == paper_ids
    assert all(item.review_status == "pending_review" for item in matching.matches)

    wrong_match = next(item for item in matching.matches
                       if item.file_path == str(wrong)
                       and (item.paper_file_id, item.target_id) in reference_targets)
    assert wrong_match.match_level == "MEDIUM"
    assert any("不同合同编号" in reason for reason in wrong_match.match_reasons)

    duplicate_matches = [item for item in matching.matches
                         if item.file_path == str(duplicate)]
    assert duplicate_matches
    assert all(item.duplicate_of for item in duplicate_matches)
    assert any("contract_number" in item.match_method and item.match_level == "MEDIUM"
               for item in duplicate_matches)
    assert any("多个强匹配候选" in reason for item in duplicate_matches
               for reason in item.match_reasons)
    assert any("text:1" in item.candidate_location for item in duplicate_matches)
    assert any(item.file_path == str(invoice) and item.match_level in {"LOW", "MEDIUM"}
               for item in matching.matches)

    run_dir = tmp_path / "run"
    write_reports(scanner, run_dir, "phase4-test", selection, analyses, matching)
    report = load_workbook(run_dir / "Attachment_Matching_Plan.xlsx", data_only=True)
    assert report["Matching Plan"].max_row == len(matching.matches) + 1
    assert report["Unmatched Targets"].max_row >= 2
    with sqlite3.connect(run_dir / "Database" / "project_index.sqlite") as connection:
        assert connection.execute("select count(*) from matching_targets").fetchone()[0] == len(matching.targets)
        assert connection.execute("select count(*) from attachment_matches").fetchone()[0] == len(matching.matches)
        assert connection.execute("select count(distinct paper_file_id) from attachment_matches").fetchone()[0] == 2


def test_matcher_does_not_run_without_a_confirmed_directory():
    from ipo_organizer.working_paper_analyzer import DirectorySelection

    selection = DirectorySelection("needs_confirmation", None, ["A", "B"],
                                   "multiple_candidate_directories")
    result = match_attachments(None, selection, {})

    assert result.status == "needs_confirmation"
    assert result.targets == []
    assert result.matches == []
