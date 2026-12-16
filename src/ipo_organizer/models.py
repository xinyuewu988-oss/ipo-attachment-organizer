from dataclasses import asdict, dataclass, field


@dataclass
class Block:
    location: str
    text: str
    details: dict = field(default_factory=dict)


@dataclass
class Parsed:
    status: str = "unsupported"
    ocr_required: bool = False
    blocks: list[Block] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


@dataclass
class FileRecord:
    file_id: str
    name: str
    path: str
    extension: str
    size: int | None
    created: str | None
    modified: str | None
    sha256: str | None = None
    file_type: str = "unknown"
    status: str = "pending"
    ocr_required: bool = False
    duplicate_of: str | None = None
    archive_path: str | None = None
    issues: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)
