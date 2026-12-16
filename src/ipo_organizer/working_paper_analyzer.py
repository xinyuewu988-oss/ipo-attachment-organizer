from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
import os
import re
import stat


PAPER_NUMBER = re.compile(r"^\s*(\d+(?:[-.]\d+)+)\s*(?:[、.．_\-:：)]\s*)?(.*)$")
EXCEL_CELL = re.compile(r"^sheet:(.+)!([A-Z]+)([1-9][0-9]*)$")
WORD_CELL = re.compile(r"^(table:\d+)/r(\d+)c(\d+)$")
ATTACHMENT_REF = re.compile(
    r"(?:附件|附表)\s*(?:编号|编号为|号|No\.?|#)?\s*[:：#]?\s*"
    r"[\[【(（]?([A-Z]{0,4}[-_]?\d+(?:[-.]\d+)*|[一二三四五六七八九十]+)"
)
REQUEST = re.compile(
    r"(?:请|须|应|需要|需|必须|待|要求)(?:提供|提交|补充|取得|收集|获取|核验|留存)"
    r"\s*[:：]?\s*([^。；;\n]{1,160})"
)
SUPPORT_REQUEST = re.compile(
    r"(?:支持性资料|支持资料|核查资料|证明材料|支持性证据)"
    r"\s*(?:包括|如下|为|[:：])\s*([^。；;\n]{1,160})"
)
ENTITY_LABEL = re.compile(
    r"^(?:客户|供应商|交易对手|合同甲方|合同乙方|销售方|采购方|被访谈单位)"
    r"(?:名称|单位|公司)?$",
    re.IGNORECASE,
)
INLINE_ENTITY = re.compile(
    r"(?:客户|供应商|交易对手|合同甲方|合同乙方|销售方|采购方|被访谈单位)"
    r"(?:名称|单位|公司)?\s*[:：]\s*([^,，;；|]{1,80})"
)
CONTRACT_ID = re.compile(
    r"合同(?:编号|号码|号|No\.?)[\s#:]?[:：]?\s*([A-Z0-9][A-Z0-9/_-]{2,})",
    re.IGNORECASE,
)
TRANSACTION_ID = re.compile(
    r"(?:交易|订单|业务)(?:编号|号码|流水号|单号)"
    r"[\s#:]?[:：]?\s*([A-Z0-9][A-Z0-9/_-]{2,})",
    re.IGNORECASE,
)
ITEM_TYPES = (
    "销售合同", "采购合同", "合同", "发票", "银行流水", "银行回单",
    "订单", "出库单", "物流单", "验收单", "验收报告", "客户资料",
    "供应商资料", "工商资料", "对账单", "付款凭证", "回款凭证",
)
PAPER_TYPES = (
    ("供应商核查", ("供应商",)),
    ("客户核查", ("客户",)),
    ("销售核查", ("销售", "收入", "回款")),
    ("采购核查", ("采购", "供应")),
    ("银行流水核查", ("银行流水", "资金流水")),
    ("访谈底稿", ("访谈",)),
    ("合同核查", ("合同",)),
)


def _field_kind(label):
    label = label.strip()
    if ENTITY_LABEL.fullmatch(label):
        return "counterparty"
    if re.fullmatch(r"(?:销售|采购)?合同(?:编号|号码|号|No\.?)", label, re.IGNORECASE):
        return "contract"
    if re.fullmatch(r"(?:交易|订单|业务)(?:编号|号码|流水号|单号)", label):
        return "transaction"
    if re.fullmatch(r"附件(?:编号|序号|号)", label):
        return "attachment_number"
    if re.fullmatch(r"附件(?:名称|标题)", label):
        return "attachment_name"
    return None


@dataclass
class AttachmentReference:
    number: str
    name: str | None
    evidence_location: str
    evidence_text: str


@dataclass
class AttachmentRequirement:
    requirement_id: int
    item_types: list[str]
    request_text: str
    evidence_location: str
    status: str = "explicit"


@dataclass
class WorkingPaperAnalysis:
    file_id: str
    file_path: str
    paper_number: str | None
    paper_number_candidates: list[str]
    paper_name: str
    paper_type: str
    counterparties: list[dict] = field(default_factory=list)
    contract_numbers: list[dict] = field(default_factory=list)
    transaction_numbers: list[dict] = field(default_factory=list)
    attachment_references: list[AttachmentReference] = field(default_factory=list)
    required_attachments: list[AttachmentRequirement] = field(default_factory=list)
    content_summary: str = ""
    extraction_status: str = "unknown"
    analysis_status: str = "needs_review"
    anomalies: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


@dataclass
class DirectorySelection:
    status: str
    selected_path: str | None
    candidates: list[str]
    reason: str


def _number_from_heading(text):
    match = PAPER_NUMBER.match(text.strip())
    if not match:
        return None
    number, _ = match.groups()
    return number.replace(".", "-")


def _strip_number(name):
    stem = Path(name).stem.strip()
    match = PAPER_NUMBER.match(stem)
    return (match.group(2).strip(" .-_：:、") or stem) if match else stem


def _group_blocks(blocks):
    groups = {}
    for block in blocks:
        location = block.get("location", "")
        excel = EXCEL_CELL.match(location)
        word = WORD_CELL.match(location)
        if excel:
            key = ("excel", excel.group(1), int(excel.group(3)))
        elif word:
            key = ("word_table", word.group(1), int(word.group(2)))
        elif location.startswith("page:"):
            key = ("page", location)
        else:
            key = ("block", location)
        group = groups.setdefault(key, {"items": [], "text": []})
        group["items"].append(block)
        if block.get("text", "").strip():
            group["text"].append(block["text"].strip())
    return list(groups.values())


def _items_in(text):
    lowered = text.casefold()
    return [item for item in ITEM_TYPES if item.casefold() in lowered]


def _dedupe(items, limit=50):
    return list(dict.fromkeys(item.strip(" \t,，;；:：") for item in items if item.strip()))[:limit]


def analyze_working_paper(record, blocks):
    if record.extension not in {".xlsx", ".xlsm", ".docx"}:
        return None

    anomalies = []
    filename_number = _number_from_heading(record.name)
    headings = []
    heading_titles = []
    for block in blocks:
        match = PAPER_NUMBER.match(block.get("text", "").strip())
        if match:
            headings.append(match.group(1).replace(".", "-"))
            if match.group(2).strip():
                heading_titles.append(match.group(2).strip())
    numbers = _dedupe(([filename_number] if filename_number else []) + headings)
    paper_number = numbers[0] if len(numbers) == 1 else None
    if not numbers:
        anomalies.append("paper_number_not_found")
    elif len(numbers) > 1:
        anomalies.append("paper_number_conflict")

    paper_name = _strip_number(record.name)
    if paper_name == Path(record.name).stem:
        if heading_titles:
            paper_name = heading_titles[0][:120]
        else:
            for block in blocks:
                candidate = block.get("text", "").strip()
                if (candidate and len(candidate) <= 120 and not _number_from_heading(candidate)
                        and not re.fullmatch(r"(?:底稿编号|附件编号|客户名称|供应商名称)", candidate)):
                    paper_name = candidate
                    break

    combined_text = "\n".join(
        block.get("text", "") for block in blocks if block.get("text", "").strip()
    )
    if len(combined_text) > 500:
        content_summary = combined_text[:497].rstrip() + "..."
    else:
        content_summary = combined_text

    lowered_name = record.name.casefold()
    lowered_text = combined_text.casefold()
    title_text = " ".join([lowered_name, *(title.casefold() for title in heading_titles)])
    paper_type = next((label for label, terms in PAPER_TYPES
                       if any(term in title_text for term in terms)), None)
    if paper_type is None:
        paper_type = next((label for label, terms in PAPER_TYPES
                           if any(term in lowered_text for term in terms)), "未识别底稿类型")
    if paper_type == "未识别底稿类型":
        anomalies.append("paper_type_not_determined")

    counterparties = []
    contract_numbers = []
    transaction_numbers = []
    references = []
    requirements = []
    groups = _group_blocks(blocks)
    excel_header_rows = {}
    for group in groups:
        cells = []
        for item in group["items"]:
            cell = EXCEL_CELL.match(item.get("location", ""))
            if cell:
                cells.append((cell.group(1), int(cell.group(3)), _column_number(cell.group(2)),
                              item.get("text", "").strip()))
        field_cells = [cell for cell in cells if _field_kind(cell[3])]
        has_adjacent_values = False
        for cell in field_cells:
            next_cell = next((candidate for candidate in cells
                              if candidate[0] == cell[0] and candidate[1] == cell[1]
                              and candidate[2] == cell[2] + 1), None)
            if next_cell and not _field_kind(next_cell[3]):
                has_adjacent_values = True
                break
        if len(field_cells) >= 2 and not has_adjacent_values:
            sheet_name, row_number = field_cells[0][0], field_cells[0][1]
            excel_header_rows[(sheet_name, row_number)] = [
                (column, _field_kind(label))
                for _, _, column, label in field_cells
            ]

    for group in groups:
        text = " | ".join(group["text"])
        locations = [item["location"] for item in group["items"] if item.get("location")]
        evidence_location = "; ".join(dict.fromkeys(locations))
        counterparties.extend(
            {"name": match.group(1).strip(), "evidence_location": evidence_location}
            for match in INLINE_ENTITY.finditer(text)
        )
        contract_numbers.extend(
            {"number": match.group(1), "evidence_location": evidence_location}
            for match in CONTRACT_ID.finditer(text)
        )
        transaction_numbers.extend(
            {"number": match.group(1), "evidence_location": evidence_location}
            for match in TRANSACTION_ID.finditer(text)
        )

        cells = []
        excel_sheet = None
        excel_row = None
        for item in group["items"]:
            cell = EXCEL_CELL.match(item.get("location", ""))
            if cell:
                excel_sheet = cell.group(1)
                excel_row = int(cell.group(3))
                cells.append((_column_number(cell.group(2)), item.get("text", "").strip(),
                              item.get("location", "")))
                continue
            cell = WORD_CELL.match(item.get("location", ""))
            if cell:
                cells.append((int(cell.group(3)), item.get("text", "").strip(),
                              item.get("location", "")))
        row_fields = []
        cell_values = {column: (value, location) for column, value, location in cells}
        for index, (column, label, label_location) in enumerate(cells):
            kind = _field_kind(label)
            if not kind or index + 1 >= len(cells):
                continue
            next_column, value, value_location = cells[index + 1]
            if next_column != column + 1 or _field_kind(value):
                continue
            value = value.strip()
            if value:
                row_fields.append((kind, value, f"{label_location}; {value_location}"))

        header_kinds = (excel_header_rows.get((excel_sheet, excel_row), [])
                        if excel_sheet is not None and excel_row is not None else [])
        if not header_kinds:
            for kind, value, location in row_fields:
                if kind == "counterparty":
                    counterparties.append({"name": value, "evidence_location": location})
                elif kind == "contract":
                    contract_numbers.append({"number": value, "evidence_location": location})
                elif kind == "transaction":
                    transaction_numbers.append({"number": value, "evidence_location": location})
                elif kind == "attachment_number":
                    name = next((item_value for item_kind, item_value, _ in row_fields
                                 if item_kind == "attachment_name"), None)
                    references.append(AttachmentReference(value, name, location, text[:300]))

        if excel_sheet is not None and excel_row is not None:
            cell_values = {column: (value, location) for column, value, location in cells}
            populated_cells = sum(bool(value.strip()) for value, _ in cell_values.values())
            previous_headers = [(header_row, headers)
                                for (header_sheet, header_row), headers in excel_header_rows.items()
                                if header_sheet == excel_sheet and header_row < excel_row]
            if previous_headers and populated_cells >= 2:
                header_row, headers = max(previous_headers, key=lambda item: item[0])
                for column, kind in headers:
                    value, value_location = cell_values.get(column, ("", ""))
                    value = value.strip()
                    if not value:
                        continue
                    location = (f"sheet:{excel_sheet}!{_column_name(column)}{header_row}; "
                                f"{value_location}")
                    if kind == "counterparty":
                        counterparties.append({"name": value, "evidence_location": location})
                    elif kind == "contract":
                        contract_numbers.append({"number": value, "evidence_location": location})
                    elif kind == "transaction":
                        transaction_numbers.append({"number": value, "evidence_location": location})
                    elif kind == "attachment_number":
                        name_column = next((header_column for header_column, header_kind in headers
                                            if header_kind == "attachment_name"), None)
                        name = cell_values.get(name_column, ("", ""))[0].strip()
                        references.append(AttachmentReference(
                            value, name or None, location, text[:300]))

        for match in ATTACHMENT_REF.finditer(text):
            number = match.group(1).rstrip("]）)】.，,;；:")
            if number and not any(ref.number == number and ref.evidence_location == evidence_location
                                  for ref in references):
                name = text[match.end():].strip(" \t|:：-、，,;；")
                name = re.split(r"[|;；\n]", name, maxsplit=1)[0].strip() or None
                references.append(AttachmentReference(
                    number, name[:120] if name else None, evidence_location, text[:300]))

        request_matches = list(REQUEST.finditer(text)) + list(SUPPORT_REQUEST.finditer(text))
        for match in request_matches:
            request_text = match.group(1).strip()
            requirements.append(AttachmentRequirement(
                len(requirements) + 1, _items_in(request_text), request_text[:300],
                evidence_location))

    counterparties = _dedupe_evidence(counterparties, "name")
    contract_numbers = _dedupe_evidence(contract_numbers, "number")
    transaction_numbers = _dedupe_evidence(transaction_numbers, "number")
    if not references:
        anomalies.append("no_explicit_attachment_references_detected")
    if not combined_text.strip():
        anomalies.append("no_extractable_working_paper_text")
    if record.status not in {"ok", "partial"}:
        anomalies.append(f"extraction_status_{record.status}")

    return WorkingPaperAnalysis(
        file_id=record.file_id,
        file_path=record.path,
        paper_number=paper_number,
        paper_number_candidates=numbers,
        paper_name=paper_name,
        paper_type=paper_type,
        counterparties=counterparties,
        contract_numbers=contract_numbers,
        transaction_numbers=transaction_numbers,
        attachment_references=references[:200],
        required_attachments=requirements[:200],
        content_summary=content_summary,
        extraction_status=record.status,
        analysis_status="needs_review",
        anomalies=anomalies,
    )


def _column_name(number):
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _column_number(name):
    result = 0
    for character in name:
        result = result * 26 + ord(character) - ord("A") + 1
    return result


def _dedupe_evidence(items, field_name, limit=50):
    seen = set()
    result = []
    for item in items:
        value = item[field_name].strip()
        if value and value.casefold() not in seen:
            seen.add(value.casefold())
            item[field_name] = value
            result.append(item)
        if len(result) >= limit:
            break
    return result


def analyze_selected_directory(scanner, selection):
    if not selection.selected_path:
        return {}
    directory = Path(selection.selected_path).resolve()
    blocks_by_file = {}
    for block in scanner.blocks:
        blocks_by_file.setdefault(block["file_id"], []).append(block)
    analyses = {}
    for record in scanner.records:
        if record.extension not in {".xlsx", ".xlsm", ".docx"}:
            continue
        if record.archive_path:
            continue
        source_path = Path(record.path).resolve()
        if not source_path.is_relative_to(directory):
            continue
        analysis = analyze_working_paper(
            record, blocks_by_file.get(record.file_id, []))
        if analysis is not None:
            analyses[record.file_id] = analysis
    return analyses


def discover_working_paper_directories(root: Path, output: Path | None = None):
    root = Path(root).resolve()
    output = Path(output).resolve() if output else None
    keywords = re.compile(r"(?:工作底稿|底稿|working[ _-]?papers?|work[ _-]?papers?)", re.I)
    direct_file_presence = {}
    for current, directories, files in os.walk(root, followlinks=False, onerror=lambda _: None):
        current_path = Path(current)
        kept = []
        for name in directories:
            child = current_path / name
            try:
                info = child.stat(follow_symlinks=False)
            except OSError:
                continue
            if (stat.S_ISDIR(info.st_mode)
                    and not getattr(info, "st_file_attributes", 0) & 0x400
                    and not (output and (child.resolve() == output or output in child.resolve().parents))):
                kept.append(name)
        directories[:] = kept
        direct_file_presence[current_path] = False
        for name in files:
            try:
                info = os.stat(current_path / name, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
                direct_file_presence[current_path] = True
                break

    has_files = direct_file_presence.copy()
    for directory in sorted(has_files, key=lambda item: len(item.parts), reverse=True):
        if has_files[directory] and directory.parent in has_files:
            has_files[directory.parent] = True
    matches = [directory for directory, contains_files in has_files.items()
               if directory != root and keywords.search(directory.name) and contains_files]

    selected = []
    for candidate in sorted(matches, key=lambda item: (len(item.parts), str(item).casefold())):
        if not any(parent == candidate or parent in candidate.parents for parent in selected):
            selected.append(candidate)
    return selected


def select_working_paper_directory(root: Path, output: Path,
                                   explicit: Path | None = None):
    root, output = Path(root).resolve(), Path(output).resolve()
    if explicit is not None:
        selected = Path(explicit).expanduser()
        if not selected.is_absolute():
            selected = root / selected
        selected = selected.resolve(strict=True)
        if (not selected.is_dir() or not selected.is_relative_to(root)
                or selected == output or output in selected.parents):
            raise ValueError("working_papers_directory_must_be_within_project_root")
        return DirectorySelection("selected", str(selected), [str(selected)],
                                  "directory_selected_by_user")

    candidates = discover_working_paper_directories(root, output)
    paths = [str(path) for path in candidates]
    if len(candidates) == 1:
        return DirectorySelection("selected", paths[0], paths, "single_named_candidate")
    if candidates:
        return DirectorySelection("needs_confirmation", None, paths,
                                  "multiple_candidate_directories")
    return DirectorySelection("not_found", None, [], "no_named_candidate_directory")
