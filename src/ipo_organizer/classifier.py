from dataclasses import asdict, dataclass
from functools import cached_property
import json
from pathlib import Path


@dataclass
class Classification:
    category_code: str
    category_name: str
    reason: str
    confidence: str
    needs_review: bool
    candidates: list[str]

    def to_dict(self):
        return asdict(self)


class RuleClassifier:
    def __init__(self, config_path: Path | None = None):
        self.config_path = config_path or Path(__file__).with_name("file_categories.json")

    @cached_property
    def config(self):
        return json.loads(self.config_path.read_text(encoding="utf-8"))

    def classify(self, name: str, path: str, text: str = "", file_type: str = "unknown"):
        categories = {item["code"]: item for item in self.config["categories"]}
        source_values = {
            "path": path.casefold(),
            "name": name.casefold(),
            "content": text.casefold(),
        }
        weights = {"path": 2, "name": 4, "content": 2}
        matches: dict[str, dict[str, set[str]]] = {}

        def add(code, source, keyword):
            if code in categories:
                matches.setdefault(code, {}).setdefault(source, set()).add(keyword)

        for category in self.config["categories"]:
            for keyword in category["keywords"]:
                normalized = keyword.casefold()
                for source, value in source_values.items():
                    if normalized in value:
                        add(category["code"], source, keyword)

        for rule in self.config.get("ambiguous_rules", []):
            keyword = rule["keyword"].casefold()
            for source, value in source_values.items():
                if keyword in value:
                    if keyword == "合同" and any(
                            matched_keyword.casefold() in value
                            for code in ("E", "F")
                            for matched_keyword in categories[code]["keywords"]
                            if matched_keyword != "合同"):
                        continue
                    for code in rule["candidates"]:
                        add(code, source, rule["keyword"])

        name_codes = {code for code, sources in matches.items() if "name" in sources}
        content_codes = {code for code, sources in matches.items() if "content" in sources}
        if name_codes and content_codes and name_codes.isdisjoint(content_codes):
            candidates = sorted(name_codes | content_codes)
            reason = (f"文件名指向{'、'.join(candidates)}，内容指向不同类别")
            return Classification("R", "无法识别资料", reason, "LOW", True, candidates)

        scores = {
            code: sum(weights[source] * len(keywords) for source, keywords in sources.items())
            for code, sources in matches.items()
        }
        if not scores:
            label = "格式不支持" if file_type in {
                "legacy_office", "unsupported_archive", "corrupt_or_mislabeled", "unknown"
            } else "未命中分类关键词"
            return Classification("R", categories["R"]["name"], label, "LOW", True, [])

        ranked = sorted(scores, key=lambda code: (-scores[code], code))
        top = ranked[0]
        tied = [code for code in ranked if scores[code] == scores[top]]
        if len(tied) > 1:
            candidates = sorted(ranked, key=lambda code: code)
            phrases = sorted({keyword for code in tied
                              for keywords in matches[code].values() for keyword in keywords})
            reason = f"匹配到歧义关键词“{'、'.join(phrases)}”，候选类别相同"
            return Classification("R", categories["R"]["name"], reason, "LOW", True, candidates)

        other_scores = [score for code, score in scores.items() if code != top]
        margin = scores[top] - max(other_scores, default=0)
        sources = matches[top]
        if {"name", "content"} <= sources.keys() and margin >= 2:
            confidence = "HIGH"
        elif "name" in sources and margin >= 2:
            confidence = "MEDIUM"
        else:
            confidence = "LOW"
        reasons = []
        for source in ("path", "name", "content"):
            keywords = sorted(matches[top].get(source, ()))
            if keywords:
                label = {"path": "路径", "name": "文件名", "content": "内容"}[source]
                reasons.append(f"{label}命中“{'、'.join(keywords[:5])}”")
        if len(ranked) > 1:
            reasons.append("同时命中其他类别关键词")
        return Classification(top, categories[top]["name"], "；".join(reasons),
                              confidence, confidence != "HIGH", ranked)
