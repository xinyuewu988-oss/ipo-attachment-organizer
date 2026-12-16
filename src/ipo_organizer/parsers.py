from io import BytesIO
import warnings

from .archives import checked_members
from .limits import Limits
from .models import Block, Parsed
from .ocr import OcrUnavailable, recognize


def _ocr(image, location, result, backend):
    result.ocr_required = True
    try:
        text = recognize(image, backend)
    except OcrUnavailable as exc:
        result.issues.append(str(exc))
        return
    if text:
        result.blocks.append(Block(location, text, {"method": "ocr"}))
    else:
        result.issues.append("ocr_empty")


def _pdf(data, result, limits, backend):
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    if reader.metadata and reader.metadata.title:
        result.blocks.append(Block("metadata:title", str(reader.metadata.title)))
    if reader.is_encrypted:
        result.issues.append("encrypted_pdf")
        return
    if len(reader.pages) > limits.max_pdf_pages:
        result.issues.append("pdf_page_limit")
        return
    for index, page in enumerate(reader.pages):
        location = f"page:{index + 1}"
        try:
            text = page.extract_text() or ""
            has_images = bool(page.images)
            if text.strip():
                result.blocks.append(Block(location, text, {"method": "text"}))
            if has_images or not text.strip():
                result.ocr_required = True
                if backend == "none":
                    result.issues.append("ocr_disabled" if not has_images else "mixed_pdf_ocr_disabled")
                    continue
                import pypdfium2 as pdfium
                with pdfium.PdfDocument(data) as document:
                    rendered_page = document[index]
                    try:
                        width, height = rendered_page.get_size()
                        if width * height * 4 > limits.max_image_pixels:
                            result.issues.append("image_pixel_limit")
                            continue
                        bitmap = rendered_page.render(scale=2)
                        try:
                            _ocr(bitmap.to_pil(), location, result, backend)
                        finally:
                            bitmap.close()
                    finally:
                        rendered_page.close()
        except Exception as exc:
            result.issues.append(f"page_error:{index + 1}:{type(exc).__name__}")


def _excel(data, result, limits):
    from openpyxl import load_workbook

    formulas = load_workbook(BytesIO(data), data_only=False, keep_links=False)
    cached = None
    try:
        cached = load_workbook(BytesIO(data), data_only=True, keep_links=False)
        count = 0
        for sheet in formulas.worksheets:
            result.blocks.append(Block(f"sheet:{sheet.title}", "", {
                "state": sheet.sheet_state, "range": sheet.calculate_dimension(),
                "merged": [str(r) for r in sheet.merged_cells.ranges],
            }))
            # Bound iteration even for sheets with a single distant cell.
            if sheet.max_row * sheet.max_column + count > limits.max_cells:
                result.issues.append("excel_cell_limit")
                continue
            count += sheet.max_row * sheet.max_column
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.value is None:
                        continue
                    details = {"number_format": cell.number_format}
                    if cell.data_type == "f":
                        details["formula"] = str(cell.value)
                        value = cached[sheet.title][cell.coordinate].value
                        details["cached_value"] = None if value is None else str(value)
                    result.blocks.append(Block(f"sheet:{sheet.title}!{cell.coordinate}",
                                               str(cell.value), details))
    finally:
        formulas.close()
        if cached is not None:
            cached.close()


def _word(data, result):
    from docx import Document

    document = Document(BytesIO(data))
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    for index, item in enumerate(document.iter_inner_content(), 1):
        if isinstance(item, Paragraph):
            if item.text:
                result.blocks.append(Block(f"paragraph:{index}", item.text,
                                           {"style": item.style.name}))
        elif isinstance(item, Table):
            for row_number, row in enumerate(item.rows, 1):
                for col_number, cell in enumerate(row.cells, 1):
                    if cell.text:
                        result.blocks.append(Block(f"table:{index}/r{row_number}c{col_number}", cell.text))


def _slides(data, result):
    from pptx import Presentation

    presentation = Presentation(BytesIO(data))
    def visit(shape, location):
        if shape.shape_type == 6:  # group
            for index, child in enumerate(shape.shapes, 1):
                visit(child, f"{location}/shape:{index}")
        if shape.has_text_frame and shape.text_frame.text:
            result.blocks.append(Block(location, shape.text_frame.text))
        if shape.has_table:
            for r, row in enumerate(shape.table.rows, 1):
                for c, cell in enumerate(row.cells, 1):
                    if cell.text:
                        result.blocks.append(Block(f"{location}/r{r}c{c}", cell.text))
        if shape.has_chart:
            chart = shape.chart
            if chart.has_title and chart.chart_title.has_text_frame:
                result.blocks.append(Block(f"{location}/chart-title", chart.chart_title.text_frame.text))
            for i, series in enumerate(chart.series, 1):
                result.blocks.append(Block(f"{location}/series:{i}", str(series.name),
                                           {"values": [str(value) for value in series.values]}))
    for number, slide in enumerate(presentation.slides, 1):
        if slide.shapes.title and slide.shapes.title.text:
            result.blocks.append(Block(f"slide:{number}/title", slide.shapes.title.text))
        for index, shape in enumerate(slide.shapes, 1):
            visit(shape, f"slide:{number}/shape:{index}")


def _image(data, result, limits, backend):
    from PIL import Image

    result.ocr_required = True
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(data)) as image:
            for index in range(getattr(image, "n_frames", 1)):
                image.seek(index)
                if image.width * image.height > limits.max_image_pixels:
                    result.issues.append("image_pixel_limit")
                    continue
                if backend == "none":
                    result.issues.append("ocr_disabled")
                    break
                _ocr(image, f"image:{index + 1}", result, backend)


def parse(data: bytes, kind: str, limits: Limits, backend: str = "auto") -> Parsed:
    result = Parsed()
    try:
        if kind in {"xlsx", "docx", "pptx"}:
            members = checked_members(data, limits)
            names = {m.filename for m in members}
            required = {"xlsx": "xl/workbook.xml", "docx": "word/document.xml",
                        "pptx": "ppt/presentation.xml"}[kind]
            if required not in names or "[Content_Types].xml" not in names:
                result.issues.append("invalid_office_package")
                result.status = "error"
                return result
        if kind == "pdf":
            _pdf(data, result, limits, backend)
        elif kind == "xlsx":
            _excel(data, result, limits)
        elif kind == "docx":
            _word(data, result)
        elif kind == "pptx":
            _slides(data, result)
        elif kind in {"png", "jpeg", "tiff"}:
            _image(data, result, limits, backend)
        elif kind == "text":
            if b"\x00" in data[:4096]:
                result.status = "error"
                result.issues.append("binary_content_in_text_file")
                return result
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("utf-8", errors="replace")
                result.issues.append("text_decode_replaced")
            if len(text) > limits.max_extracted_chars:
                text = text[:limits.max_extracted_chars]
                result.issues.append("text_size_limit")
            result.blocks.append(Block("text:1", text))
        else:
            result.issues.append("format_unsupported")
            return result
        result.status = ("partial" if result.blocks else "needs_ocr") if result.issues else "ok"
        if result.issues and not result.blocks and not result.ocr_required:
            result.status = "error"
    except Exception as exc:
        result.status = "error"
        result.issues.append(f"parse_error:{type(exc).__name__}")
        # Validation errors have controlled messages; avoid logging document text.
        from .archives import UnsafeArchive
        if isinstance(exc, UnsafeArchive):
            result.issues.append(str(exc))
    return result
