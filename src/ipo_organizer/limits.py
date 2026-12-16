from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    max_document_bytes: int = 64 * 1024 * 1024
    max_member_bytes: int = 32 * 1024 * 1024
    max_archive_bytes: int = 128 * 1024 * 1024
    max_members: int = 5000
    max_ratio: int = 200
    max_depth: int = 3
    max_pdf_pages: int = 1000
    max_cells: int = 200000
    max_image_pixels: int = 25000000
    max_extracted_blocks: int = 100000
    max_extracted_chars: int = 10000000
