"""List installed dependency license metadata for review."""

import argparse
from importlib import metadata
from pathlib import Path
import re
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def render_report():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = project["project"]["dependencies"] + project["project"]["optional-dependencies"]["test"]
    requirements += (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    names = {}
    for line in requirements:
        if line.strip() and not line.startswith("#"):
            name = re.split(r"[<>=!~;\[\s]", line.strip(), maxsplit=1)[0]
            names.setdefault(name.casefold(), name)
    lines = ["# Dependency license metadata", "",
             "Generated from the installed distributions. Review each distribution's license files and bundled components before redistribution.",
             "The project is licensed under MIT. See [LICENSE](../LICENSE).", "",
             "| Package | Installed version | License metadata |", "| --- | --- | --- |"]
    for name in sorted(names.values(), key=str.casefold):
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            lines.append(f"| {name} | not installed | unknown |")
            continue
        info = dist.metadata
        license_name = info.get("License-Expression")
        if not license_name:
            classifiers = [value.removeprefix("License :: ") for value in
                           info.get_all("Classifier", []) if value.startswith("License :: ")]
            license_name = "; ".join(classifiers) or (info.get("License") or "unknown").splitlines()[0]
        license_name = license_name[:160].replace("|", "/")
        lines.append(f"| {name} | {dist.version} | {license_name} |")
    lines.extend(["", "## Optional external tools", "",
                  "These tools and model weights are installed separately.",
                  "- [Tesseract](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE) uses Apache 2.0.",
                  "- [Ollama](https://github.com/ollama/ollama/blob/main/LICENSE) uses MIT. Check each model's own license."])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = render_report()
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
