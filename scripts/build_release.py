"""Build a clean, standalone Codex skill directory from approved project files."""

import argparse
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ".gitignore", ".github/workflows/tests.yml", "LICENSE", "README.md", "pyproject.toml",
    "requirements.txt", "config/naming_rules.example.json", "docs/architecture.md",
    "docs/environment.md", "docs/user_guide.md", "docs/dependency-licenses.md",
    "scripts/main.py", "scripts/search.py", "scripts/apply_review.py",
    "scripts/dependency_licenses.py", "scripts/build_release.py",
    *[f"src/ipo_organizer/{name}" for name in (
        "__init__.py", "attachment_index.py", "attachment_matcher.py", "archives.py",
        "classifier.py", "cli.py", "database.py", "formats.py", "limits.py", "models.py",
        "naming.py", "ocr.py", "organizer.py", "parsers.py", "reporting.py", "scanner.py",
        "semantic.py", "working_paper_analyzer.py", "file_categories.json", "schema.sql")],
    *[f"tests/{name}" for name in (
        "test_attachment_matcher.py", "test_classifier.py", "test_cli.py", "test_database.py",
        "test_formats_and_archives.py", "test_organizer.py", "test_parsers.py", "test_safety.py",
        "test_scanner.py", "test_semantic.py", "test_working_paper_analyzer.py", "test_naming.py")],
]


def build(output):
    skill = ROOT / ".agents/skills/ipo-attachment-organizer/SKILL.md"
    if not skill.is_file():
        skill = ROOT / "SKILL.md"
    sources = [(ROOT / name, name) for name in FILES] + [(skill, "SKILL.md")]
    missing = [name for source, name in sources if not source.is_file()]
    if missing:
        raise ValueError(f"Missing release files: {', '.join(missing)}")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    for source, name in sources:
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/ipo-attachment-organizer")
    args = parser.parse_args()
    print(build(args.output))


if __name__ == "__main__":
    main()
