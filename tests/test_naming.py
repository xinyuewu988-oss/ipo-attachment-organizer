import json
from types import SimpleNamespace

import pytest

from ipo_organizer.naming import load_naming_rules, naming_suggestions


def test_naming_rules_only_suggest_explicitly_enabled_numbers(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps({"filename_template": "{paper_number}-{sequence:02d} {attachment_name}{extension}",
                                "assign_sequence": True}), encoding="utf-8")
    rules = load_naming_rules(path)
    paper = SimpleNamespace(paper_number="4-3", paper_name="销售核查")
    target = SimpleNamespace(paper_file_id="p", target_id="t", attachment_number=None)
    match = SimpleNamespace(paper_file_id="p", target_id="t", candidate_file_id="f", file_name="合同.pdf")
    suggestions = naming_suggestions(rules, {"p": paper}, [target], [match])
    assert suggestions[("p", "t", "f")]["output_name"] == "4-3-01 合同.pdf"
    rules["assign_sequence"] = False
    assert "output_name" not in naming_suggestions(rules, {"p": paper}, [target], [match])[("p", "t", "f")]


def test_naming_rules_reject_paths_and_attribute_access(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps({"filename_template": "{paper_name.__class__}"}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_naming_template"):
        load_naming_rules(path)
    path.write_text(json.dumps({"filename_template": "../{paper_name}"}), encoding="utf-8")
    rules = load_naming_rules(path)
    paper = SimpleNamespace(paper_number="1", paper_name="资料")
    target = SimpleNamespace(paper_file_id="p", target_id="t", attachment_number=None)
    match = SimpleNamespace(paper_file_id="p", target_id="t", candidate_file_id="f", file_name="a.pdf")
    assert not naming_suggestions(rules, {"p": paper}, [target], [match])[("p", "t", "f")]
