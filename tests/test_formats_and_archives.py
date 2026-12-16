from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from ipo_organizer.archives import UnsafeArchive, checked_members
from ipo_organizer.formats import identify
from ipo_organizer.limits import Limits


def make_zip(name="proof.txt", text=b"evidence"):
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr(name, text)
    return stream.getvalue()


def test_signatures_override_filename():
    assert identify(b"%PDF-1.7", "wrong.txt") == "pdf"
    assert identify(b"\x89PNG\r\n\x1a\n", "image.bin") == "png"
    assert identify(b"PK\x03\x04", "evidence.xlsx") == "xlsx"


def test_zip_slip_is_rejected():
    with pytest.raises(UnsafeArchive, match="unsafe_member_path"):
        checked_members(make_zip("../outside.txt"), Limits())


def test_absolute_and_drive_paths_are_rejected():
    for name in ("/outside.txt", "C:/outside.txt", "..\\outside.txt"):
        with pytest.raises(UnsafeArchive):
            checked_members(make_zip(name), Limits())


def test_zip_bomb_ratio_is_rejected():
    with pytest.raises(UnsafeArchive, match="compression_ratio_limit"):
        checked_members(make_zip(text=b"A" * 200_000), Limits(max_ratio=10))


def test_member_limit_is_enforced():
    with pytest.raises(UnsafeArchive, match="member_count_limit"):
        checked_members(make_zip(), Limits(max_members=0))


def test_malformed_zip_is_reported():
    from ipo_organizer.parsers import parse
    result = parse(b"PK\x03\x04broken", "xlsx", Limits(), "none")
    assert result.status == "error"
