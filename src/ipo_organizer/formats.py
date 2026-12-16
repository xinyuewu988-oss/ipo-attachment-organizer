from pathlib import PurePosixPath
from zipfile import ZipFile
from io import BytesIO


def identify(head: bytes, name: str) -> str:
    """Identify supported formats from signatures, with extension as a hint."""
    ext = PurePosixPath(name.lower()).suffix
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        # Office packages are ZIPs. Validate their structure before parsing.
        return {".xlsx": "xlsx", ".xlsm": "xlsx", ".docx": "docx",
                ".pptx": "pptx"}.get(ext, "zip")
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "legacy_office"
    if head.startswith((b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c")):
        return "unsupported_archive"
    if ext in {".txt", ".csv", ".tsv", ".md", ".json", ".xml"}:
        return "text"
    return "unknown"
