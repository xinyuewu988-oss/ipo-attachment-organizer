from datetime import datetime
import argparse
from pathlib import Path
import uuid

from .attachment_matcher import match_attachments
from .reporting import write_reports
from .scanner import ProjectScanner
from .semantic import OllamaProvider, SemanticError, classify_uncertain_files
from .naming import load_naming_rules
from .working_paper_analyzer import (
    analyze_selected_directory,
    select_working_paper_directory,
)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Create a read-only inventory of project files.")
    parser.add_argument("project_root", type=Path)
    parser.add_argument("--output", type=Path,
                        help="Output base directory (default: <project_root>/IPO_Organizer_Output)")
    parser.add_argument("--ocr-backend", choices=("auto", "none", "tesseract", "windows"),
                        default="auto")
    parser.add_argument("--category-config", type=Path,
                        help="Path to a JSON file with classification keyword rules")
    parser.add_argument("--working-papers-dir", type=Path,
                        help="Select a working-papers directory inside the project root")
    parser.add_argument("--semantic-model", help="Opt in to a locally installed Ollama model")
    parser.add_argument("--semantic-classification", action="store_true",
                        help="Use the local model to suggest categories for uncertain files")
    parser.add_argument("--naming-rules", type=Path,
                        help="JSON naming rules for suggestions in the review template")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.semantic_classification and not args.semantic_model:
        parser.error("--semantic-classification requires --semantic-model")
    root = args.project_root.expanduser().resolve()
    output = (args.output or root / "IPO_Organizer_Output").expanduser().resolve()
    run_name = datetime.now().strftime("Run_%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:8]
    run_dir = output / run_name
    try:
        naming_rules = load_naming_rules(args.naming_rules) if args.naming_rules else None
        scanner = ProjectScanner(root, output, ocr_backend=args.ocr_backend,
                                 category_config=args.category_config)
        scanner.scan()
        directory_selection = select_working_paper_directory(
            root, output, args.working_papers_dir)
        working_paper_analyses = analyze_selected_directory(scanner, directory_selection)
        provider = None
        semantic_error = None
        if args.semantic_model:
            try:
                provider = OllamaProvider(args.semantic_model)
            except SemanticError as exc:
                semantic_error = str(exc)
        if args.semantic_classification:
            scanner.semantic_classification = (
                classify_uncertain_files(scanner, provider) if provider else
                {"status": "unavailable", "requests": 0, "suggestions": 0,
                 "errors": [semantic_error or "local_provider_unavailable"]})
        matching_result = match_attachments(scanner, directory_selection,
                                            working_paper_analyses,
                                            semantic_provider=provider,
                                            semantic_error=semantic_error)
        summary = write_reports(scanner, run_dir, run_name, directory_selection,
                                working_paper_analyses, matching_result, naming_rules)
    except (OSError, ValueError) as exc:
        print(f"Run failed: {type(exc).__name__}")
        return 2
    print(f"Run directory: {run_dir}")
    for key in ("scanned_files", "parsed_files", "ocr_required",
                "duplicates", "exceptions", "archive_members",
                "needs_classification_review", "copied_files"):
        print(f"{key}: {summary[key]}")
    print(f"SQLite index: {run_dir / 'Database' / 'project_index.sqlite'}")
    print(f"Working-papers directory status: {directory_selection.status}")
    print(f"Working papers analyzed: {len(working_paper_analyses)}")
    print(f"Working papers requiring review: {sum(item.analysis_status == 'needs_review' for item in working_paper_analyses.values())}")
    print(f"Attachment matching status: {matching_result.status}")
    print(f"Matching targets: {len(matching_result.targets)}")
    print(f"Candidate matches: {len(matching_result.matches)}")
    print(f"Unmatched targets: {len(matching_result.unmatched_targets)}")
    print(f"Semantic matching: {matching_result.semantic_status}")
    if args.semantic_classification:
        print(f"Semantic classification: {scanner.semantic_classification['status']}")
    if directory_selection.status == "needs_confirmation":
        print("Candidate directories:")
        for candidate in directory_selection.candidates:
            print(f"  {candidate}")
    print("Suggested categories:")
    for code, count in summary["classifications"].items():
        if count:
            print(f"  {code}: {count}")
    return 0
