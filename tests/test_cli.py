import json
from pathlib import Path

from ipo_organizer.cli import main


def test_cli_runs_twice_without_touching_input(tmp_path, capsys):
    root = tmp_path / "项目"
    root.mkdir()
    source = root / "合同.txt"
    source.write_text("模拟合同", encoding="utf-8")
    original = source.read_bytes()
    output = root / "结果"

    assert main([str(root), "--output", str(output), "--ocr-backend", "none"]) == 0
    first_run = Path(capsys.readouterr().out.splitlines()[0].split(": ", 1)[1])
    assert first_run.is_dir()
    assert (first_run / "File_Inventory.xlsx").is_file()
    events = [json.loads(line) for line in
              (first_run / "operation_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(event.get("event") == "report_created" for event in events)
    assert source.read_bytes() == original

    assert main([str(root), "--output", str(output), "--ocr-backend", "none"]) == 0
    second_run = Path(capsys.readouterr().out.splitlines()[0].split(": ", 1)[1])
    assert second_run.is_dir()
    assert second_run != first_run
    assert source.read_bytes() == original
    assert len(list(output.iterdir())) == 2


def test_missing_input_fails_without_creating_output(tmp_path, capsys):
    output = tmp_path / "out"
    assert main([str(tmp_path / "missing"), "--output", str(output)]) == 2
    assert not output.exists()
    assert "Run failed" in capsys.readouterr().out
