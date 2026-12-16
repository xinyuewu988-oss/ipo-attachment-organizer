from docx import Document
import pytest

from ipo_organizer.attachment_matcher import match_attachments
from ipo_organizer.scanner import ProjectScanner
from ipo_organizer.semantic import (
    OllamaProvider, SemanticError, classify_uncertain_files, validate_assessment,
)
from ipo_organizer.working_paper_analyzer import (
    analyze_selected_directory,
    select_working_paper_directory,
)


class StubProvider:
    def __init__(self, quote):
        self.quote = quote
        self.calls = 0

    def assess(self, context, excerpts):
        self.calls += 1
        return {"relation": "supported", "reason": "协议约定设备交付和付款",
                "evidence": [{"location": excerpts[0]["location"], "quote": self.quote}],
                "conflicts": []}


def _match(tmp_path, provider):
    root = tmp_path / "project"
    papers = root / "Working_Papers"
    papers.mkdir(parents=True)
    document = Document()
    document.add_paragraph("4-3-2 设备销售核查")
    document.add_paragraph("附件1：销售合同")
    document.save(papers / "4-3-2 设备销售核查.docx")
    (root / "设备交付协议.txt").write_text("甲方委托乙方交付机器，双方约定付款义务。", encoding="utf-8")
    scanner = ProjectScanner(root, tmp_path / "output", ocr_backend="none")
    scanner.scan()
    selection = select_working_paper_directory(root, scanner.output)
    analyses = analyze_selected_directory(scanner, selection)
    return match_attachments(scanner, selection, analyses, semantic_provider=provider)


def test_semantic_suggestion_requires_verifiable_content(tmp_path):
    provider = StubProvider("双方约定付款义务")
    result = _match(tmp_path, provider)
    assert provider.calls > 0
    assert result.semantic_status == "completed"
    assert any("semantic" in item.match_method and item.match_level != "HIGH"
               and "双方约定付款义务" in item.candidate_evidence for item in result.matches)


def test_invented_evidence_is_rejected(tmp_path):
    result = _match(tmp_path, StubProvider("不存在的证据"))
    assert "invalid_provider_evidence" in result.semantic_errors
    assert all("semantic" not in item.match_method for item in result.matches)


def test_provider_refuses_cloud_models_and_uses_structured_local_requests(monkeypatch):
    requests = []

    def post(self, endpoint, payload):
        requests.append((endpoint, payload))
        if endpoint == "/api/show":
            return {}
        return {"response": '{"relation":"unrelated","reason":"无关","evidence":[],"conflicts":[]}'}

    monkeypatch.setattr(OllamaProvider, "_post", post)
    with pytest.raises(SemanticError, match="invalid_local_model"):
        OllamaProvider("example:cloud")
    provider = OllamaProvider("local-model")
    result = provider.assess({"target": "合同"}, [{"location": "page:1", "text": "资料"}])
    assert validate_assessment(result, [])['relation'] == 'unrelated'
    assert requests[0][0] == "/api/show"
    assert requests[1][0] == "/api/generate"
    assert requests[1][1]["stream"] is False
    assert requests[1][1]["format"]["type"] == "object"


def test_provider_refuses_remote_model(monkeypatch):
    monkeypatch.setattr(OllamaProvider, "_post", lambda *args: {"remote_model": "remote"})
    with pytest.raises(SemanticError, match="remote_model_refused"):
        OllamaProvider("local-alias")


def test_semantic_classification_keeps_review_and_requires_source_quote(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "misc.txt").write_text("双方约定购买设备并交付。", encoding="utf-8")
    scanner = ProjectScanner(root, tmp_path / "output", ocr_backend="none")
    scanner.scan()
    file_id = scanner.records[0].file_id
    original = scanner.classifications[file_id]
    assert original.needs_review

    class Classifier:
        def classify(self, categories, excerpts):
            return {"category": "F", "reason": "约定购买设备",
                    "evidence": [{"location": excerpts[0]["location"], "quote": "购买设备"}]}

    summary = classify_uncertain_files(scanner, Classifier())
    assert summary["suggestions"] == 1
    assert scanner.classifications[file_id].category_code == "F"
    assert scanner.classifications[file_id].needs_review
    assert "购买设备" in scanner.classifications[file_id].reason
