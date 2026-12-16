from dataclasses import dataclass, field
from pathlib import Path
import re

from .working_paper_analyzer import CONTRACT_ID, INLINE_ENTITY, TRANSACTION_ID
from .semantic import SemanticError, validate_assessment


TYPE_ALIASES = {
    "销售合同": ("销售合同", "销售协议", "购货合同", "客户合同"),
    "采购合同": ("采购合同", "采购协议", "供应商合同"),
    "合同": ("销售合同", "采购合同", "合同", "协议"),
    "发票": ("发票", "invoice"),
    "银行流水": ("银行流水", "银行对账单", "银行回单", "银行回执"),
    "银行回单": ("银行回单", "银行回执"),
    "订单": ("订单", "purchase order"),
    "出库单": ("出库单", "发货单"),
    "物流单": ("物流单", "物流记录", "运输单"),
    "验收单": ("验收单", "验收报告", "签收单"),
    "验收报告": ("验收报告", "验收单"),
    "客户资料": ("客户资料", "客户档案", "客户信息"),
    "供应商资料": ("供应商资料", "供应商档案", "供应商信息"),
    "工商资料": ("工商资料", "营业执照", "企业登记"),
    "对账单": ("对账单", "银行对账单"),
    "付款凭证": ("付款凭证", "银行回单", "付款记录"),
    "回款凭证": ("回款凭证", "银行回单", "收款记录"),
}
TYPE_CATEGORIES = {
    "销售合同": {"E"}, "采购合同": {"F"}, "合同": {"E", "F"},
    "发票": {"G"}, "银行流水": {"H"}, "银行回单": {"H"},
    "订单": {"K"}, "出库单": {"L"}, "物流单": {"L"},
    "验收单": {"M"}, "验收报告": {"M"}, "客户资料": {"C"},
    "供应商资料": {"D"}, "工商资料": {"A", "B"},
    "对账单": {"H"}, "付款凭证": {"H"}, "回款凭证": {"H"},
}
STRONG_METHODS = {"exact_filename", "attachment_number", "contract_number",
                  "transaction_number"}


@dataclass
class MatchTarget:
    paper_file_id: str
    target_id: str
    target_type: str
    target_label: str
    target_name: str | None
    item_type: str | None
    attachment_number: str | None
    source_location: str
    source_text: str
    identifiers: list[tuple[str, str]] = field(default_factory=list)
    counterparties: list[str] = field(default_factory=list)
    match_status: str = "unmatched"
    review_status: str = "pending_review"
    candidate_count: int = 0
    candidates_truncated: bool = False


@dataclass
class CandidateMatch:
    paper_file_id: str
    target_id: str
    candidate_file_id: str
    file_name: str
    file_path: str
    file_sha256: str | None
    duplicate_of: str | None
    extraction_status: str
    category_code: str
    category_name: str
    match_level: str
    rank_score: int
    match_method: str
    match_reasons: list[str]
    working_paper_location: str
    working_paper_evidence: str
    candidate_location: str
    candidate_evidence: str
    review_status: str = "pending_review"


@dataclass
class MatchingResult:
    status: str
    targets: list[MatchTarget] = field(default_factory=list)
    matches: list[CandidateMatch] = field(default_factory=list)
    semantic_status: str = "disabled"
    semantic_attempts: int = 0
    semantic_errors: list[str] = field(default_factory=list)

    @property
    def unmatched_targets(self):
        return [target for target in self.targets if target.candidate_count == 0]


def _normalize(value):
    return re.sub(r"[\W_]+", "", str(value or "").casefold(), flags=re.UNICODE)


def _unique(values):
    result = []
    seen = set()
    for value in values:
        value = str(value).strip()
        normalized = _normalize(value)
        if normalized and normalized not in seen:
            result.append(value)
            seen.add(normalized)
    return result


def _paper_targets(analyses):
    targets = []
    for paper in analyses.values():
        identifiers = [
            ("contract_number", item["number"])
            for item in paper.contract_numbers if item.get("number")
        ] + [
            ("transaction_number", item["number"])
            for item in paper.transaction_numbers if item.get("number")
        ]
        counterparties = _unique(item["name"] for item in paper.counterparties
                                 if item.get("name"))
        for index, reference in enumerate(paper.attachment_references, 1):
            targets.append(MatchTarget(
                paper.file_id, f"reference:{index}", "attachment_reference",
                reference.name or f"附件 {reference.number}", reference.name, None,
                reference.number, reference.evidence_location, reference.evidence_text,
                identifiers.copy(), counterparties.copy(),
            ))
        for requirement in paper.required_attachments:
            item_types = _unique(requirement.item_types)
            target_types = item_types or [None]
            for index, item_type in enumerate(target_types, 1):
                target_id = f"requirement:{requirement.requirement_id}:{index}"
                targets.append(MatchTarget(
                    paper.file_id, target_id, "required_document",
                    item_type or requirement.request_text,
                    requirement.request_text if item_type is None else None,
                    item_type, None,
                    requirement.evidence_location, requirement.request_text,
                    identifiers.copy() if item_type else [],
                    counterparties.copy() if item_type else [],
                ))
        if not any(target.paper_file_id == paper.file_id for target in targets):
            for index, (kind, value) in enumerate(_unique_identifiers(identifiers), 1):
                label = "合同编号" if kind == "contract_number" else "交易编号"
                targets.append(MatchTarget(
                    paper.file_id, f"context:{kind}:{index}", "paper_identifier",
                    f"{label} {value}", None, None, None,
                    _identifier_location(paper, kind, value), value,
                    [(kind, value)], counterparties.copy(),
                ))
            if not any(target.paper_file_id == paper.file_id for target in targets):
                for index, party in enumerate(counterparties, 1):
                    evidence = next((item for item in paper.counterparties
                                     if item.get("name") == party), {})
                    targets.append(MatchTarget(
                        paper.file_id, f"context:counterparty:{index}",
                        "paper_counterparty", f"相关主体 {party}", None, None, None,
                        evidence.get("evidence_location", ""), party, [], [party],
                    ))
    return targets


def _unique_identifiers(identifiers):
    result = []
    seen = set()
    for kind, value in identifiers:
        key = (kind, _normalize(value))
        if value and key not in seen:
            result.append((kind, value))
            seen.add(key)
    return result


def _identifier_location(paper, kind, value):
    field_name = "contract_numbers" if kind == "contract_number" else "transaction_numbers"
    item = next((item for item in getattr(paper, field_name)
                 if item.get("number") == value), {})
    return item.get("evidence_location", "")


def _inside(directory, record):
    if not directory:
        return False
    source = record.archive_path or record.path
    if "!/" in source:
        source = source.split("!/", 1)[0]
    try:
        path = Path(source).resolve()
        return path == directory or directory in path.parents
    except OSError:
        return False


def _candidate_index(scanner, selection, analyses):
    selected_dir = Path(selection.selected_path).resolve() if selection.selected_path else None
    blocks_by_file = {}
    for block in scanner.blocks:
        blocks_by_file.setdefault(block["file_id"], []).append(block)
    candidates = []
    for record in scanner.records:
        if record.file_id in analyses or _inside(selected_dir, record):
            continue
        if record.file_type in {"zip", "unsupported_archive"}:
            continue
        blocks = blocks_by_file.get(record.file_id, [])
        combined_text = "\n".join(block.get("text", "") for block in blocks)
        classification = scanner.classifications[record.file_id]
        parties = []
        for block in blocks:
            parties.extend(match.group(1).strip() for match in
                           INLINE_ENTITY.finditer(block.get("text", "")))
        contract_ids = [match.group(1) for match in
                        CONTRACT_ID.finditer(record.name + "\n" + combined_text)]
        transaction_ids = [match.group(1) for match in
                           TRANSACTION_ID.finditer(record.name + "\n" + combined_text)]
        candidates.append({
            "record": record,
            "classification": classification,
            "blocks": blocks,
            "text": combined_text,
            "text_norm": _normalize(combined_text),
            "name_norm": _normalize(Path(record.name).stem),
            "party_names": _unique(parties),
            "contract_ids": _unique(contract_ids),
            "transaction_ids": _unique(transaction_ids),
        })
    return candidates


def _phrase_location(candidate, phrase):
    normalized = _normalize(phrase)
    if not normalized:
        return None
    if normalized in candidate["name_norm"]:
        return "file_name", candidate["record"].name
    for block in candidate["blocks"]:
        if normalized in _normalize(block.get("text", "")):
            return block.get("location", "unknown"), block.get("text", "")[:300]
    return None


def _identifier_location_in_candidate(candidate, identifier):
    value = str(identifier).strip()
    if not value:
        return None
    pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])",
                         re.IGNORECASE)
    if pattern.search(candidate["record"].name):
        return "file_name", candidate["record"].name
    for block in candidate["blocks"]:
        if pattern.search(block.get("text", "")):
            return block.get("location", "unknown"), block.get("text", "")[:300]
    return None


def _attachment_number_location(candidate, number):
    number = str(number).strip()
    if not number:
        return None
    stem = Path(candidate["record"].name).stem
    escaped = re.escape(number)
    patterns = (
        re.compile(r"^(?:附件|附表)[\s._-]*" + escaped + r"(?![A-Za-z0-9])", re.I),
        re.compile(r"^" + escaped + r"(?:[\s._-]|$)", re.I),
    )
    if any(pattern.search(stem) for pattern in patterns):
        return "file_name", candidate["record"].name
    return None


def _type_terms(item_type):
    if not item_type:
        return []
    return TYPE_ALIASES.get(item_type, (item_type,))


def _score_candidate(target, candidate):
    signals = {}
    reasons = []
    evidence_items = []

    def remember(match):
        if match and match not in evidence_items:
            evidence_items.append(match)

    stem = Path(candidate["record"].name).stem
    if target.target_name:
        target_name = _normalize(target.target_name)
        if target_name and target_name == candidate["name_norm"]:
            signals["exact_filename"] = 100
            reasons.append(f"文件名与附件名称“{target.target_name}”完全一致")
            remember(("file_name", candidate["record"].name))
        elif len(target_name) >= 4 and target_name in candidate["name_norm"]:
            signals["filename_keyword"] = 50
            reasons.append(f"文件名包含附件名称“{target.target_name}”")
            remember(("file_name", candidate["record"].name))
        else:
            match = _phrase_location(candidate, target.target_name)
            if match:
                signals["content_keyword"] = 28
                reasons.append(f"文件内容出现附件名称“{target.target_name}”")
                remember(match)

    if target.attachment_number:
        match = _attachment_number_location(candidate, target.attachment_number)
        if match:
            signals["attachment_number"] = 80
            reasons.append(f"文件名附件编号与底稿引用编号“{target.attachment_number}”一致")
            remember(match)

    for kind, identifier in target.identifiers:
        match = _identifier_location_in_candidate(candidate, identifier)
        if not match:
            continue
        signal = "contract_number" if kind == "contract_number" else "transaction_number"
        signals[signal] = max(signals.get(signal, 0), 90)
        label = "合同编号" if kind == "contract_number" else "交易编号"
        reasons.append(f"{label}“{identifier}”在文件名或内容中一致")
        remember(match)

    for party in target.counterparties:
        normalized = _normalize(party)
        if len(normalized) < 2:
            continue
        match = _phrase_location(candidate, party)
        if not match:
            continue
        location, _ = match
        signal = "counterparty_filename" if location == "file_name" else "counterparty_content"
        signals[signal] = max(signals.get(signal, 0), 35 if location == "file_name" else 28)
        reasons.append(f"相关主体“{party}”出现在候选文件")
        remember(match)

    type_match = False
    for term in _type_terms(target.item_type):
        match = _phrase_location(candidate, term)
        if match:
            type_match = True
            location, _ = match
            signal = "type_filename" if location == "file_name" else "type_content"
            signals[signal] = max(signals.get(signal, 0), 22 if location == "file_name" else 14)
            reasons.append(f"候选文件名称或内容符合资料类型“{target.item_type}”")
            remember(match)
            break
    expected_categories = TYPE_CATEGORIES.get(target.item_type, set())
    classification = candidate["classification"]
    category_match = bool(expected_categories & {classification.category_code})
    if not type_match and category_match:
        signals["suggested_category"] = 12
        reasons.append(f"现有分类建议为“{classification.category_name}”")
        remember(("classification", classification.category_name))

    conflicts = []
    expected_contracts = {value.casefold() for kind, value in target.identifiers
                          if kind == "contract_number"}
    if (expected_contracts and candidate["contract_ids"]
            and not expected_contracts.intersection(value.casefold()
                                                     for value in candidate["contract_ids"])):
        conflicts.append("候选内容出现不同合同编号")
    expected_transactions = {value.casefold() for kind, value in target.identifiers
                             if kind == "transaction_number"}
    if (expected_transactions and candidate["transaction_ids"]
            and not expected_transactions.intersection(value.casefold()
                                                       for value in candidate["transaction_ids"])):
        conflicts.append("候选内容出现不同交易编号")
    expected_parties = {_normalize(value) for value in target.counterparties}
    observed_parties = {_normalize(value) for value in candidate["party_names"]}
    if expected_parties and observed_parties and not expected_parties.intersection(observed_parties):
        conflicts.append("候选内容中识别到不同交易对手")
    if expected_categories and classification.category_code not in expected_categories | {"R"}:
        conflicts.append(f"候选分类“{classification.category_name}”与所需资料类型不一致")
    reasons.extend(conflicts)

    score = min(sum(signals.values()), 150)
    if score < 12:
        return None
    strong = bool(STRONG_METHODS.intersection(signals))
    if conflicts:
        level = "MEDIUM" if strong else "LOW"
    elif strong:
        level = "HIGH"
    elif score >= 40:
        level = "MEDIUM"
    else:
        level = "LOW"
    if not evidence_items:
        evidence_items.append(("file_metadata", stem))
    evidence_location = "; ".join(dict.fromkeys(location for location, _ in evidence_items))
    evidence_text = "\n".join(f"{location}: {text}" for location, text in evidence_items)[:500]
    return score, level, list(signals), reasons, (evidence_location, evidence_text)


def _bigrams(text):
    text = _normalize(text)
    return {text[index:index + 2] for index in range(max(0, len(text) - 1))}


def _semantic_context(target, paper):
    return {"target": target.target_label, "request": target.source_text[:1500],
            "location": target.source_location, "paper_type": paper.paper_type,
            "paper_summary": paper.content_summary[:1200],
            "identifiers": target.identifiers, "counterparties": target.counterparties}


def _semantic_excerpts(candidate, terms):
    blocks = [block for block in candidate["blocks"] if block.get("text", "").strip()]
    blocks.sort(key=lambda block: -len(_bigrams(block["text"]) & terms))
    return [{"location": block.get("location", "unknown"), "text": block["text"][:1200]}
            for block in blocks[:4]]


def _semantic_review(target, paper, candidates, ranked, provider, result):
    context = _semantic_context(target, paper)
    terms = _bigrams(" ".join((target.target_label, target.source_text,
                               *target.counterparties, *(value for _, value in target.identifiers))))
    by_id = {item.candidate_file_id: item for item in ranked}
    shortlist = sorted(candidates, key=lambda candidate: (
        -(by_id[candidate["record"].file_id].rank_score
          if candidate["record"].file_id in by_id else 0),
        -len(_bigrams(candidate["text"]) & terms), candidate["record"].path.casefold(),
    ))
    attempted = 0
    for candidate in shortlist:
        excerpts = _semantic_excerpts(candidate, terms)
        if not excerpts:
            continue
        if attempted >= 5:
            break
        attempted += 1
        result.semantic_attempts += 1
        try:
            assessment = validate_assessment(provider.assess(context, excerpts), excerpts)
        except SemanticError as exc:
            result.semantic_errors.append(str(exc))
            if str(exc).startswith("local_provider_"):
                return False
            continue
        record = candidate["record"]
        existing = by_id.get(record.file_id)
        relation = assessment["relation"]
        if relation == "unrelated":
            if existing:
                existing.match_reasons.append("语义复核提示可能无关，请人工核对：" + assessment["reason"])
                if existing.match_level != "HIGH":
                    existing.match_level = "LOW"
            continue
        if not assessment["evidence"]:
            continue
        reason = "语义复核：" + assessment["reason"]
        conflicts = ["语义冲突：" + value for value in assessment["conflicts"]]
        location, quote = assessment["evidence"][0]
        if existing:
            existing.match_method += "+semantic"
            existing.match_reasons.extend([reason, *conflicts])
            existing.candidate_location += "; " + location
            existing.candidate_evidence += "\n" + location + ": " + quote
            if conflicts:
                existing.match_level = "LOW"
            elif relation == "uncertain" and existing.match_level == "HIGH":
                existing.match_level = "MEDIUM"
        else:
            classification = candidate["classification"]
            ranked.append(CandidateMatch(
                target.paper_file_id, target.target_id, record.file_id, record.name,
                record.path, record.sha256, record.duplicate_of, record.status,
                classification.category_code, classification.category_name,
                "MEDIUM" if relation == "supported" and not conflicts else "LOW",
                40 if relation == "supported" and not conflicts else 12, "semantic",
                [reason, *conflicts], target.source_location, target.source_text,
                location, quote,
            ))
    return True


def match_attachments(scanner, selection, working_paper_analyses, max_candidates=10,
                      semantic_provider=None, semantic_error=None):
    if not selection or selection.status != "selected":
        return MatchingResult(selection.status if selection else "not_requested")
    analyses = working_paper_analyses or {}
    result = MatchingResult("ready", _paper_targets(analyses), [])
    if semantic_error:
        result.semantic_status = "unavailable"
        result.semantic_errors.append(semantic_error)
    elif semantic_provider:
        result.semantic_status = "completed"
    candidates = _candidate_index(scanner, selection, analyses)
    for target in result.targets:
        ranked = []
        for candidate in candidates:
            score_data = _score_candidate(target, candidate)
            if score_data is None:
                continue
            score, level, methods, reasons, evidence = score_data
            record = candidate["record"]
            classification = candidate["classification"]
            ranked.append(CandidateMatch(
                target.paper_file_id, target.target_id, record.file_id, record.name,
                record.path, record.sha256, record.duplicate_of, record.status,
                classification.category_code, classification.category_name, level, score,
                "+".join(methods), reasons, target.source_location, target.source_text,
                evidence[0], evidence[1],
            ))
        if semantic_provider and sum(item.match_level == "HIGH" for item in ranked) != 1:
            if not _semantic_review(target, analyses[target.paper_file_id], candidates,
                                    ranked, semantic_provider, result):
                semantic_provider = None
        ranked.sort(key=lambda item: (-item.rank_score, item.file_path.casefold()))
        strong_matches = [item for item in ranked if item.match_level == "HIGH"]
        if len(strong_matches) > 1:
            for item in strong_matches:
                item.match_level = "MEDIUM"
                item.match_reasons.append("存在多个强匹配候选，需人工区分")
        target.candidate_count = len(ranked)
        target.candidates_truncated = len(ranked) > max_candidates
        if ranked:
            target.match_status = "candidates_found"
            result.matches.extend(ranked[:max_candidates])
    if result.semantic_errors and result.semantic_status != "unavailable":
        result.semantic_status = ("partial_failure" if result.semantic_attempts > len(result.semantic_errors)
                                  else "failed")
    return result
