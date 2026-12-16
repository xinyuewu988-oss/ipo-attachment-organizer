from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import stat
from zipfile import BadZipFile, ZipFile
from io import BytesIO

from .archives import UnsafeArchive, checked_members, read_member
from .classifier import RuleClassifier
from .formats import identify
from .limits import Limits
from .models import FileRecord
from .parsers import parse


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def _fingerprint(path):
    return hashlib.sha256(str(path).encode("utf-8", errors="surrogatepass")).hexdigest()[:20]


def _hash_stream(stream, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    while chunk := stream.read(chunk_size):
        digest.update(chunk)
    return digest.hexdigest()


def _is_link(info):
    attrs = getattr(info, "st_file_attributes", 0)
    return (stat.S_ISLNK(info.st_mode)
            or bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)))


class ProjectScanner:
    def __init__(self, root: Path, output: Path, limits: Limits | None = None,
                 ocr_backend: str = "auto", category_config: Path | None = None):
        self.root = root.resolve(strict=True)
        self.output = output.resolve()
        if not self.root.is_dir():
            raise ValueError("input_root_not_directory")
        if self.output == self.root or self.root in self.output.parents:
            # Output inside the source would otherwise become a future input.
            self.excluded_output = self.output
        else:
            self.excluded_output = None
        self.limits = limits or Limits()
        self.ocr_backend = ocr_backend
        self.category_config = category_config
        self.seen_hashes = {}
        self.records = []
        self.blocks = []
        self.extracted_chars = 0
        self.extraction_truncated = False
        self.events = []
        self.classifications = {}

    def _record(self, display_path, name, extension, size, created, modified, archive_path=None):
        return FileRecord(_fingerprint(display_path), name, display_path, extension, size,
                          created, modified, archive_path=archive_path)

    @staticmethod
    def _unchanged(path, initial, opened, stream):
        after = os.fstat(stream.fileno())
        current = path.stat()
        identity = lambda item: (item.st_size, item.st_mtime_ns, item.st_dev, item.st_ino)
        if (initial.st_size, initial.st_mtime_ns) != (opened.st_size, opened.st_mtime_ns):
            return False
        # Windows DirEntry.stat(follow_symlinks=False) may omit file identifiers.
        if ((initial.st_dev or initial.st_ino)
                and (initial.st_dev, initial.st_ino) != (opened.st_dev, opened.st_ino)):
            return False
        return identity(opened) == identity(after) == identity(current)

    def _scan_physical(self, path: Path):
        stack = [(path, 0)]
        while stack:
            current, archive_depth = stack.pop()
            try:
                entries = sorted(os.scandir(current), key=lambda item: item.name.casefold())
            except OSError:
                record = self._record(str(current), current.name, current.suffix.lower(),
                                      None, None, None)
                record.status = "error"
                record.issues.append("directory_unreadable")
                yield record, None, None
                continue
            directories = []
            for entry in entries:
                try:
                    item = Path(entry.path)
                    info = entry.stat(follow_symlinks=False)
                    if _is_link(info):
                        record = self._record(str(item), item.name, item.suffix.lower(),
                                              info.st_size, None, _iso(info.st_mtime))
                        record.status = "skipped"
                        record.issues.append("symlink_or_reparse_point")
                        yield record, None, None
                        continue
                    resolved = item.resolve()
                    if self.excluded_output and (resolved == self.excluded_output
                                                 or self.excluded_output in resolved.parents):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        directories.append(item)
                    elif stat.S_ISREG(info.st_mode):
                        yield from self._scan_file(item, info, archive_depth)
                except OSError:
                    record = self._record(entry.path, entry.name, Path(entry.name).suffix.lower(),
                                          None, None, None)
                    record.status = "error"
                    record.issues.append("file_stat_failed")
                    yield record, None, None
            stack.extend((directory, archive_depth) for directory in reversed(directories))

    def _scan_file(self, path, initial, archive_depth):
        record = self._record(str(path), path.name, path.suffix.lower(), initial.st_size,
                              _iso(getattr(initial, "st_birthtime", initial.st_ctime))
                              if os.name == "nt" or hasattr(initial, "st_birthtime") else None,
                              _iso(initial.st_mtime))
        try:
            with path.open("rb") as stream:
                opened = os.fstat(stream.fileno())
                head = stream.read(16)
                stream.seek(0)
                record.sha256 = _hash_stream(stream)
                if not self._unchanged(path, initial, opened, stream):
                    record.status = "changed_during_scan"
                    record.issues.append("file_changed_during_scan")
                    yield record, None, None
                    return
                record.file_type = identify(head, path.name)
                if record.file_type == "unknown" and path.suffix.lower() in {
                        ".pdf", ".xlsx", ".xlsm", ".docx", ".pptx", ".zip",
                        ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
                    record.file_type = "corrupt_or_mislabeled"
                record.duplicate_of = self.seen_hashes.setdefault(record.sha256, record.file_id)
                if record.duplicate_of == record.file_id:
                    record.duplicate_of = None
                if initial.st_size > self.limits.max_document_bytes:
                    record.status = "skipped"
                    record.issues.append("document_size_limit")
                    yield record, None, None
                    return
                stream.seek(0)
                data = stream.read(self.limits.max_document_bytes + 1)
                if not self._unchanged(path, initial, opened, stream):
                    record.status = "changed_during_scan"
                    record.issues.append("file_changed_during_scan")
                    yield record, None, None
                    return
            yield from self._process_data(record, data, archive_depth, None)
        except OSError:
            record.status = "error"
            record.issues.append("file_read_failed")
            yield record, None, None

    def _process_data(self, record, data, archive_depth, archive_path, budget=None):
        record.archive_path = archive_path
        if record.file_type == "corrupt_or_mislabeled":
            record.status = "error"
            record.issues.append("signature_mismatch")
            yield record, None, None
            return
        if record.file_type in {"zip", "xlsx", "docx", "pptx"}:
            if len(data) > self.limits.max_document_bytes:
                record.status = "skipped"
                record.issues.append("document_size_limit")
                yield record, None, None
                return
            try:
                members = checked_members(data, self.limits)
            except (BadZipFile, OSError, UnsafeArchive) as exc:
                record.status = "error"
                record.issues.append(str(exc) if isinstance(exc, UnsafeArchive)
                                     else "invalid_zip")
                yield record, None, None
                return
            if record.file_type in {"xlsx", "docx", "pptx"}:
                parsed = parse(data, record.file_type, self.limits, self.ocr_backend)
                record.status, record.ocr_required = parsed.status, parsed.ocr_required
                record.issues.extend(parsed.issues)
                self._store_blocks(record, parsed.blocks)
            else:
                record.status = "ok"
                if budget is None:
                    budget = {"members": 0, "bytes": 0}
                if archive_depth >= self.limits.max_depth:
                    if members:
                        record.issues.append("archive_depth_limit")
                        record.status = "partial"
                    yield record, None, None
                    return
                with ZipFile(BytesIO(data)) as archive:
                    for member in members:
                        budget["members"] += 1
                        budget["bytes"] += member.file_size
                        if budget["members"] > self.limits.max_members:
                            record.issues.append("project_archive_member_limit")
                            record.status = "partial"
                            break
                        if budget["bytes"] > self.limits.max_archive_bytes:
                            record.issues.append("project_archive_size_limit")
                            record.status = "partial"
                            break
                        if member.is_dir():
                            continue
                        try:
                            member_data = read_member(archive, member, self.limits)
                            virtual = f"{record.path}!/{member.filename}"
                            info = FileRecord(
                                _fingerprint(virtual), Path(member.filename).name, virtual,
                                Path(member.filename).suffix.lower(), member.file_size,
                                None, datetime(*member.date_time).isoformat(),
                                sha256=hashlib.sha256(member_data).hexdigest(),
                                file_type=identify(member_data[:16], member.filename),
                                archive_path=record.path,
                            )
                            info.duplicate_of = self.seen_hashes.setdefault(info.sha256, info.file_id)
                            if info.duplicate_of == info.file_id:
                                info.duplicate_of = None
                            yield from self._process_data(info, member_data, archive_depth + 1,
                                                          record.path, budget)
                        except (UnsafeArchive, BadZipFile, OSError) as exc:
                            child = self._record(f"{record.path}!/{member.filename}",
                                                 Path(member.filename).name,
                                                 Path(member.filename).suffix.lower(),
                                                 member.file_size, None, None, record.path)
                            child.status = "error"
                            child.issues.append(str(exc) if isinstance(exc, UnsafeArchive)
                                                else "archive_member_read_failed")
                            yield child, None, None
            yield record, None, None
            return
        if record.file_type in {"unsupported_archive", "legacy_office"}:
            record.status = "unsupported"
            record.issues.append("format_unsupported")
        elif record.file_type in {"pdf", "xlsx", "docx", "pptx", "png", "jpeg", "tiff", "text"}:
            parsed = parse(data, record.file_type, self.limits, self.ocr_backend)
            record.status, record.ocr_required = parsed.status, parsed.ocr_required
            record.issues.extend(parsed.issues)
            self._store_blocks(record, parsed.blocks)
        else:
            record.status = "unsupported"
            record.issues.append("format_unsupported")
        yield record, None, None

    def _store_blocks(self, record, blocks):
        for block in blocks:
            if len(self.blocks) >= self.limits.max_extracted_blocks:
                self.extraction_truncated = True
                record.issues.append("project_extraction_block_limit")
                break
            available = self.limits.max_extracted_chars - self.extracted_chars
            if available <= 0:
                self.extraction_truncated = True
                record.issues.append("project_extraction_text_limit")
                break
            text = block.text[:available]
            self.extracted_chars += len(text)
            self.blocks.append({"file_id": record.file_id, "path": record.path,
                                "location": block.location, "text": text,
                                "details": block.details})
            if len(text) < len(block.text):
                self.extraction_truncated = True
                record.issues.append("project_extraction_text_limit")
                break

    def scan(self):
        for record, _, _ in self._scan_physical(self.root):
            self.records.append(record)
            self.events.append({"time": datetime.now(timezone.utc).isoformat(),
                                "event": "file_scanned", "file_id": record.file_id,
                                "status": record.status})
        classifier = RuleClassifier(self.category_config)
        blocks_by_file = {}
        for block in self.blocks:
            blocks_by_file.setdefault(block["file_id"], []).append(block["text"])
        for record in self.records:
            if record.archive_path and "!/" in record.path:
                relative_path = PurePosixPath(record.path.split("!/", 1)[1]).parent.as_posix()
            else:
                relative_path = Path(record.path).parent.relative_to(self.root).as_posix()
            self.classifications[record.file_id] = classifier.classify(
                record.name, relative_path,
                "\n".join(blocks_by_file.get(record.file_id, [])), record.file_type)
        return self.records

    def summary(self):
        statuses = Counter(record.status for record in self.records)
        return {
            "root": str(self.root),
            "scanned_files": len(self.records),
            "parsed_files": sum(statuses[s] for s in ("ok", "partial")),
            "ocr_required": sum(record.ocr_required for record in self.records),
            "duplicates": sum(record.duplicate_of is not None for record in self.records),
            "exceptions": sum(bool(record.issues) for record in self.records),
            "statuses": dict(statuses),
            "archive_members": sum(bool(record.archive_path) for record in self.records),
            "copied_files": 0,
            "classifications": {
                code: sum(item.category_code == code for item in self.classifications.values())
                for code in "ABCDEFGHIJKLMNOPQR"
            },
            "needs_classification_review": sum(
                item.needs_review for item in self.classifications.values()
            ),
        }
