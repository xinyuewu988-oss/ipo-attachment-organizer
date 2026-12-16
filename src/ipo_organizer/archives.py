from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
import stat
from zipfile import ZipFile

from .limits import Limits


class UnsafeArchive(ValueError):
    pass


def checked_members(data: bytes, limits: Limits):
    """Validate the entire directory before reading any member."""
    with ZipFile(BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) > limits.max_members:
            raise UnsafeArchive("member_count_limit")
        total = 0
        seen = set()
        for item in infos:
            name = item.filename.replace("\\", "/")
            path = PurePosixPath(name)
            if (not name or "\x00" in name or path.is_absolute()
                    or PureWindowsPath(name).drive or ".." in path.parts
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise UnsafeArchive("unsafe_member_path")
            normalized = str(path).casefold()
            if normalized in seen:
                raise UnsafeArchive("duplicate_member_path")
            seen.add(normalized)
            if item.flag_bits & 1:
                raise UnsafeArchive("encrypted_archive")
            if item.file_size > limits.max_member_bytes:
                raise UnsafeArchive("member_size_limit")
            total += item.file_size
            if total > limits.max_archive_bytes:
                raise UnsafeArchive("archive_size_limit")
            if item.file_size > max(item.compress_size, 1) * limits.max_ratio:
                raise UnsafeArchive("compression_ratio_limit")
        return infos


def read_member(archive: ZipFile, info, limits: Limits) -> bytes:
    with archive.open(info) as stream:
        data = stream.read(limits.max_member_bytes + 1)
    if len(data) > limits.max_member_bytes or len(data) != info.file_size:
        raise UnsafeArchive("member_size_mismatch")
    return data
