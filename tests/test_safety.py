from io import BytesIO
import zipfile

from PIL import Image

from ipo_organizer.limits import Limits
from ipo_organizer.parsers import parse
from ipo_organizer.scanner import ProjectScanner


def archive(entries):
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w") as result:
        for name, content in entries:
            result.writestr(name, content)
    return stream.getvalue()


def test_nested_zip_is_indexed_with_source_mapping(tmp_path):
    root = tmp_path / "project"
    inner = archive([("record.txt", b"support")])
    outer = archive([("nested.zip", inner)])
    (root / "original.zip").parent.mkdir()
    (root / "original.zip").write_bytes(outer)
    records = ProjectScanner(root, tmp_path / "out", ocr_backend="none").scan()
    member = next(record for record in records if record.name == "record.txt")
    assert member.path.endswith("original.zip!/nested.zip!/record.txt")
    assert member.archive_path.endswith("original.zip!/nested.zip")


def test_nested_zip_depth_is_bounded(tmp_path):
    limits = Limits(max_depth=0)
    root = tmp_path / "project"
    root.mkdir()
    (root / "outer.zip").write_bytes(archive([("inner.zip", archive([("file.txt", b"x")]))]))
    records = ProjectScanner(root, tmp_path / "out", limits=limits, ocr_backend="none").scan()
    container = next(record for record in records if record.name == "outer.zip")
    assert "archive_depth_limit" in container.issues
    assert not any(record.name == "file.txt" for record in records)


def test_image_without_ocr_is_retained_as_pending():
    stream = BytesIO()
    Image.new("RGB", (16, 16), "white").save(stream, format="PNG")
    result = parse(stream.getvalue(), "png", Limits(), "none")
    assert result.status == "needs_ocr"
    assert result.ocr_required
    assert "ocr_disabled" in result.issues


def test_same_name_different_contents_are_not_duplicates(tmp_path):
    root = tmp_path / "project"
    (root / "A").mkdir(parents=True)
    (root / "B").mkdir()
    (root / "A" / "statement.txt").write_text("version one")
    (root / "B" / "statement.txt").write_text("version two")
    records = ProjectScanner(root, tmp_path / "out", ocr_backend="none").scan()
    assert len(records) == 2
    assert all(record.duplicate_of is None for record in records)


def test_symlink_is_reported_without_following(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    link = root / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        return
    records = ProjectScanner(root, tmp_path / "out", ocr_backend="none").scan()
    assert len(records) == 1
    assert records[0].status == "skipped"
    assert "symlink_or_reparse_point" in records[0].issues


def test_nested_archive_cannot_escape_member_budget(tmp_path):
    limits = Limits(max_members=2)
    root = tmp_path / "project"
    root.mkdir()
    (root / "outer.zip").write_bytes(archive([
        ("inner.zip", archive([("first.txt", b"x"), ("second.txt", b"y")])),
        ("outer.txt", b"z"),
    ]))
    records = ProjectScanner(root, tmp_path / "out", limits=limits, ocr_backend="none").scan()
    container = next(record for record in records if record.name == "inner.zip")
    assert "project_archive_member_limit" in container.issues
    assert not any(record.name == "second.txt" for record in records)
