import json
import pytest

from ipo_organizer.classifier import RuleClassifier


@pytest.mark.parametrize(("name", "expected"), [
    ("营业执照.pdf", "A"),
    ("股东名册.xlsx", "B"),
    ("客户资料.pdf", "C"),
    ("供应商档案.docx", "D"),
    ("销售合同.pdf", "E"),
    ("采购合同.pdf", "F"),
    ("增值税专用发票.pdf", "G"),
    ("银行流水.xlsx", "H"),
    ("销售台账.xlsx", "I"),
    ("资产负债表.xlsx", "J"),
    ("采购订单.xlsx", "K"),
    ("出库单.pdf", "L"),
    ("验收报告.pdf", "M"),
    ("访谈纪要.docx", "N"),
    ("会议记录.docx", "O"),
    ("行业研究报告.pdf", "P"),
    ("补充资料.pdf", "Q"),
])
def test_all_defined_categories(name, expected):
    result = RuleClassifier().classify(name, "", file_type="pdf")
    assert result.category_code == expected
    assert result.confidence == "MEDIUM"
    assert result.needs_review


def test_content_and_name_agreement_can_reach_high():
    result = RuleClassifier().classify(
        "销售合同.pdf", "", "销售合同 客户 HT2025-001", "pdf")
    assert result.category_code == "E"
    assert result.confidence == "HIGH"
    assert not result.needs_review


def test_generic_contract_is_left_for_review():
    result = RuleClassifier().classify("合同.pdf", "", "", "pdf")
    assert result.category_code == "R"
    assert result.candidates == ["E", "F"]
    assert result.confidence == "LOW"
    assert result.needs_review


def test_unrecognized_content_is_not_forced_into_other_category():
    result = RuleClassifier().classify("random.bin", "incoming", "", "unknown")
    assert result.category_code == "R"
    assert result.category_name == "无法识别资料"
    assert result.needs_review


def test_filename_and_content_conflict_requires_review():
    result = RuleClassifier().classify(
        "销售合同.pdf", "", "采购合同", "pdf")
    assert result.category_code == "R"
    assert set(result.candidates) == {"E", "F"}
    assert result.needs_review


def test_path_evidence_is_recorded():
    result = RuleClassifier().classify("资料.pdf", "客户资料", "", "pdf")
    assert result.category_code == "C"
    assert "路径命中" in result.reason
    assert result.confidence == "LOW"


def test_category_rules_can_be_overridden_by_json(tmp_path):
    config = tmp_path / "categories.json"
    config.write_text(json.dumps({
        "categories": [
            {"code": "A", "name": "Internal", "keywords": ["internal form"]},
            {"code": "R", "name": "Review", "keywords": []},
        ],
        "ambiguous_rules": [],
    }), encoding="utf-8")
    result = RuleClassifier(config).classify("internal form.pdf", "", "internal form", "pdf")
    assert result.category_code == "A"
    assert result.category_name == "Internal"
