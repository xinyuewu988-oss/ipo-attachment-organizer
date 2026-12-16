from pathlib import Path
import sqlite3

from ipo_organizer.database import search
from ipo_organizer.reporting import write_reports
from ipo_organizer.scanner import ProjectScanner


def test_database_keeps_file_text_classification_and_searchable_fields(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "销售合同-HT2025-001.txt").write_text(
        "销售合同 客户A 合同编号 HT2025-001", encoding="utf-8")
    scanner = ProjectScanner(root, tmp_path / "out", ocr_backend="none")
    scanner.scan()
    run_dir = tmp_path / "run"
    write_reports(scanner, run_dir, "test-run")
    database = run_dir / "Database" / "project_index.sqlite"

    results = search(database, "HT2025-001")
    text_result = next(result for result in results if result["location"] == "text:1")
    assert text_result["category_code"] == "E"
    assert "客户A" in text_result["excerpt"]

    by_name = search(database, "HT2025-001.txt")
    assert by_name
    assert any(result["location"] == "file_metadata" for result in by_name)

    short_query = search(database, "客户")
    assert short_query

    with sqlite3.connect(database) as connection:
        assert connection.execute("select count(*) from runs").fetchone()[0] == 1
        assert connection.execute("select count(*) from files").fetchone()[0] == 1
        assert connection.execute("select count(*) from extracted_blocks").fetchone()[0] == 1
        assert connection.execute("select count(*) from classifications").fetchone()[0] == 1


def test_search_query_is_bound_and_empty_query_rejected(tmp_path):
    database = tmp_path / "missing.sqlite"
    try:
        search(database, "")
    except ValueError as exc:
        assert str(exc) == "search_query_empty"
    else:
        raise AssertionError("empty queries should be rejected")
