from io import BytesIO
from zipfile import ZipFile

from docx import Document
from openpyxl import Workbook, load_workbook
from pptx import Presentation
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from ipo_organizer.limits import Limits
from ipo_organizer.parsers import parse


def test_excel_reads_every_sheet_formula_location_and_visibility():
    stream = BytesIO()
    book = Workbook()
    book.active.title = "Visible"
    book["Visible"]["B3"] = "=1+2"
    book.create_sheet("Hidden")["A1"] = "Customer A"
    book["Hidden"].sheet_state = "hidden"
    book.save(stream)
    result = parse(stream.getvalue(), "xlsx", Limits(), "none")
    assert result.status == "ok"
    assert any(block.location == "sheet:Visible!B3"
               and block.details["formula"] == "=1+2"
               and block.details["cached_value"] is None for block in result.blocks)
    assert any(block.location == "sheet:Hidden"
               and block.details["state"] == "hidden" for block in result.blocks)


def test_excel_does_not_modify_source_bytes():
    stream = BytesIO()
    Workbook().save(stream)
    original = stream.getvalue()
    parse(original, "xlsx", Limits(), "none")
    assert stream.getvalue() == original


def test_word_body_and_tables():
    stream = BytesIO()
    doc = Document()
    doc.add_paragraph("Interview record")
    table = doc.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Customer A"
    doc.save(stream)
    result = parse(stream.getvalue(), "docx", Limits(), "none")
    assert result.status == "ok"
    assert any(block.text == "Interview record" for block in result.blocks)
    assert any(block.text == "Customer A" and "table:" in block.location
               for block in result.blocks)


def test_powerpoint_extracts_slide_text():
    stream = BytesIO()
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    shape = slide.shapes.add_textbox(0, 0, 100000, 100000)
    shape.text = "Revenue verification"
    deck.save(stream)
    result = parse(stream.getvalue(), "pptx", Limits(), "none")
    assert result.status == "ok"
    assert any(block.text == "Revenue verification" for block in result.blocks)


def test_scanned_pdf_marks_ocr_needed():
    stream = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(stream)
    result = parse(stream.getvalue(), "pdf", Limits(), "none")
    assert result.status == "needs_ocr"
    assert result.ocr_required


def test_pdf_with_text_and_embedded_image_is_hybrid():
    stream = BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(width=72, height=72)
    image = DecodedStreamObject()
    image.set_data(bytes((255, 255, 255)) * 4)
    image.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(2),
        NameObject("/Height"): NumberObject(2),
        NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
        NameObject("/BitsPerComponent"): NumberObject(8),
    })
    image_ref = writer._add_object(image)
    resources = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): image_ref})
    })
    page[NameObject("/Resources")] = resources
    writer.add_metadata({"/Title": "Hybrid"})
    writer.write(stream)
    result = parse(stream.getvalue(), "pdf", Limits(), "none")
    assert result.ocr_required
    assert "mixed_pdf_ocr_disabled" in result.issues


def test_text_file_is_extracted_and_encoding_error_is_reported():
    result = parse("合同编号 HT-01".encode(), "text", Limits(), "none")
    assert result.status == "ok"
    assert result.blocks[0].text == "合同编号 HT-01"
    broken = parse(b"invalid: \xff", "text", Limits(), "none")
    assert broken.status == "partial"
    assert "text_decode_replaced" in broken.issues


def test_office_extensions_require_matching_package_structure():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("unrelated.xml", "<xml/>")
    result = parse(stream.getvalue(), "docx", Limits(), "none")
    assert result.status == "error"
    assert "invalid_office_package" in result.issues
