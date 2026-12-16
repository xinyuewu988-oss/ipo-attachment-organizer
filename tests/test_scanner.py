from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import zipfile

from openpyxl import load_workbook
from pypdf import PdfWriter

from ipo_organizer.reporting import write_reports
from ipo_organizer.scanner import ProjectScanner


def write(path, data=b"test"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_500_mixed_files_and_chinese_paths(tmp_path):
    root = tmp_path / "项目资料"
    original_hashes = {}
    for index in range(500):
        path = write(root / "客户资料" / f"资料-{index:04d}.bin", f"第{index}份".encode())
        original_hashes[path] = sha256(path.read_bytes()).hexdigest()
    for index in range(10):
        path = root / "合同" / f"合同-{index}.pdf"
        pdf = PdfWriter()
        pdf.add_blank_page(width=72, height=72)
        pdf.add_metadata({"/Subject": f"simulated-{index}"})
        buffer = BytesIO()
        pdf.write(buffer)
        write(path, buffer.getvalue())
        original_hashes[path] = sha256(path.read_bytes()).hexdigest()
    path = write(root / "合同" / "重复文件.txt", b"duplicate")
    duplicate = write(root / "副本.txt", b"duplicate")
    original_hashes[path] = original_hashes[duplicate] = sha256(path.read_bytes()).hexdigest()
    zip_path = root / "压缩包.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("内层/资料.txt", "交易资料")
    original_hashes[zip_path] = sha256(zip_path.read_bytes()).hexdigest()

    scanner = ProjectScanner(root, tmp_path / "output", ocr_backend="none")
    records = scanner.scan()
    assert len(records) == 514
    assert sum(record.duplicate_of is not None for record in records) == 1
    assert any(record.path.endswith("压缩包.zip!/内层/资料.txt") for record in records)
    assert all(sha256(path.read_bytes()).hexdigest() == digest
               for path, digest in original_hashes.items())


def test_corrupt_zip_is_reported_and_scan_continues(tmp_path):
    root = tmp_path / "root"
    write(root / "bad.zip", b"PK\x03\x04broken")
    write(root / "good.txt", b"continue")
    records = ProjectScanner(root, tmp_path / "out", ocr_backend="none").scan()
    bad = next(record for record in records if record.name == "bad.zip")
    good = next(record for record in records if record.name == "good.txt")
    assert bad.status == "error"
    assert "invalid_zip" in bad.issues
    assert good.status == "ok"


def test_output_directory_is_excluded_when_inside_project(tmp_path):
    root = tmp_path / "root"
    write(root / "input.txt")
    output = root / "results"
    write(output / "old.txt")
    records = ProjectScanner(root, output, ocr_backend="none").scan()
    assert [record.name for record in records] == ["input.txt"]


def test_reports_are_unique_and_formula_safe(tmp_path):
    root = tmp_path / "root"
    write(root / "=HYPERLINK.txt")
    scanner = ProjectScanner(root, tmp_path / "out", ocr_backend="none")
    scanner.scan()
    output = tmp_path / "run"
    summary = write_reports(scanner, output)
    assert summary["scanned_files"] == 1
    workbook = load_workbook(output / "File_Inventory.xlsx", data_only=False)
    assert workbook.active["B2"].value == "'=HYPERLINK.txt"
    assert workbook.active["E2"].value == len(b"test")
    assert workbook.active["K2"].value is False
    assert "Classification" in workbook.sheetnames
    assert workbook["Classification"]["E2"].value == "R"
    assert (output / "operation_log.jsonl").is_file()
    events = [json.loads(line) for line in
              (output / "operation_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[0]["event"] == "file_scanned"
    assert {event["file"] for event in events if event["event"] == "report_created"} == {
        "File_Inventory.xlsx", "Extracted_Text.jsonl", "Exceptions.csv",
        "Summary_Report.md", "Working_Paper_Analysis.xlsx", "project_index.sqlite"
    }


def test_report_refuses_overwrite(tmp_path):
    scanner = ProjectScanner(tmp_path, tmp_path / "out", ocr_backend="none")
    scanner.scan()
    output = tmp_path / "existing"
    output.mkdir()
    try:
        write_reports(scanner, output)
    except FileExistsError:
        pass
    else:
        raise AssertionError("must not overwrite a prior run")
