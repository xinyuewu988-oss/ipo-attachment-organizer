import json
from pathlib import Path
import re
from string import Formatter

from .organizer import _validate_user_component


FIELDS = {"paper_number", "paper_name", "attachment_number", "attachment_name", "sequence", "extension"}


def load_naming_rules(path):
    rules = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(rules, dict) or set(rules) - {
            "filename_template", "folder_template", "assign_sequence", "start_sequence"}:
        raise ValueError("invalid_naming_rules")
    if not isinstance(rules.get("assign_sequence", False), bool):
        raise ValueError("invalid_naming_sequence")
    start = rules.get("start_sequence", 1)
    if type(start) is not int or start < 1:
        raise ValueError("invalid_naming_sequence")
    for key in ("filename_template", "folder_template"):
        template = rules.get(key, "")
        if not isinstance(template, str):
            raise ValueError("invalid_naming_template")
        for _, field, spec, conversion in Formatter().parse(template):
            if field is None:
                continue
            if (field not in FIELDS or conversion or
                    (spec and not (field == "sequence" and re.fullmatch(r"0[1-9][0-9]?d", spec)))):
                raise ValueError("invalid_naming_template")
    return rules


def naming_suggestions(rules, analyses, targets, matches):
    if not rules:
        return {}
    sequences = {}
    counts = {}
    for target in targets:
        count = counts.get(target.paper_file_id, rules.get("start_sequence", 1) - 1) + 1
        counts[target.paper_file_id] = count
        sequences[(target.paper_file_id, target.target_id)] = count
    target_map = {(target.paper_file_id, target.target_id): target for target in targets}
    result = {}
    for match in matches:
        key = (match.paper_file_id, match.target_id)
        paper, target = analyses[match.paper_file_id], target_map[key]
        values = {"paper_number": paper.paper_number, "paper_name": paper.paper_name,
                  "attachment_number": target.attachment_number,
                  "attachment_name": Path(match.file_name).stem,
                  "extension": Path(match.file_name).suffix,
                  "sequence": sequences[key] if rules.get("assign_sequence") else None}
        suggestions = {}
        for rule_key, column in (("filename_template", "output_name"), ("folder_template", "output_folder")):
            template = rules.get(rule_key, "")
            fields = [field for _, field, _, _ in Formatter().parse(template) if field]
            if not template or any(values[field] in (None, "") for field in fields):
                continue
            try:
                suggestions[column] = _validate_user_component(template.format(**values), column)
            except ValueError:
                continue
        result[(match.paper_file_id, match.target_id, match.candidate_file_id)] = suggestions
    return result
