# IPO Working Paper Attachment Organizer

A local-first Agent Skill and Python tool for indexing IPO working papers and due-diligence source files.

## Current scope

The local deterministic Phase 4 matcher is implemented on top of Phases 1–3. The tool scans files, computes SHA-256 hashes, detects duplicates, extracts supported document text, suggests an IPO category, stores a local SQLite index, and searches file metadata and extracted text. When a working-papers directory is identified, it also extracts working-paper fields and generates attachment candidates using local filename, identifier, counterparty, document-type and content evidence.

Phase 3 extracts working-paper fields from XLSX, XLSM and DOCX files. Phase 4 uses local rules and can optionally review uncertain candidates with a locally installed Ollama model. Every candidate requires human review. Phase 5 previews and copies only explicitly approved files. The tool does not assess diligence sufficiency.

See the [Chinese installation and usage guide](docs/user_guide.md) for Codex setup, optional local models and naming rules. Dependency license metadata is in [the dependency report](docs/dependency-licenses.md).

## Review and organize approved attachments

Each run writes `Attachment_Review_Template.csv`. Enter `approved` or `rejected` for each candidate row; leave undecided rows blank. The default command only previews approved copies:

    .\.venv\Scripts\python.exe scripts\apply_review.py "D:\IPO_Project\IPO_Organizer_Output\Run_ID" "D:\IPO_Project\IPO_Organizer_Output\Run_ID\Attachment_Review_Template.csv"

Inspect `Copy_Preview.csv`, `Completeness_Report.csv` and `Organization_Exceptions.csv`. To execute the copies after reviewing the preview, pass `--apply`:

    .\.venv\Scripts\python.exe scripts\apply_review.py "D:\IPO_Project\IPO_Organizer_Output\Run_ID" "D:\IPO_Project\IPO_Organizer_Output\Run_ID\Attachment_Review_Template.csv" --apply

Approved files are copied under `Organized_Attachments/`; originals are never moved or renamed. The default keeps original file names and does not invent attachment numbers. An existing destination gets a hash suffix when using the default name. Explicit conflicting names, changed sources and archive members are reported. Re-running verifies previously copied files and reuses them when their hashes match.

## Requirements

- Python 3.12 or newer
- Windows, macOS, or Linux
- Optional OCR backend. Tesseract is the portable option. Windows OCR can be selected on supported Windows hosts.

The Windows OCR bridge is experimental. Windows documents package-identity restrictions for desktop integrations, so it should not be assumed to work in every deployment. Without an OCR backend, scanned pages are reported for follow-up while the rest of the scan continues.

## Install

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[test]"

On macOS or Linux, use the Python executable under .venv/bin/python.

Install the native Tesseract application separately when OCR is required. Install the desired language data, such as Simplified Chinese and English. The Python package does not bundle the OCR engine or its trained data.

## Create an inventory and index

    .\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project"

Choose an OCR backend when needed:

    .\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project" --ocr-backend none
    .\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project" --ocr-backend tesseract
    .\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project" --ocr-backend windows

Each run creates a unique directory under IPO_Organizer_Output in the project root. Pass --output to choose another location. The output directory is excluded from subsequent scans.

The tool selects a single named working-papers directory automatically. If it finds multiple candidates, it reports them and does not analyze any candidate. Select the correct directory explicitly to proceed:

    .\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project" --working-papers-dir "D:\IPO_Project\工作底稿"

The generated files include:

- File_Inventory.xlsx with source metadata, extraction status, duplicate links and a Classification sheet.
- Extracted_Text.jsonl with extracted text and page, sheet, cell or paragraph locations.
- Exceptions.csv with parse, archive and OCR issues.
- Summary_Report.md with actual scan and category counts.
- Working_Paper_Analysis.xlsx with the selected directory, extracted working-paper fields, attachment references and explicit attachment requests. Source page, sheet/cell or table/row locations are retained.
- Attachment_Matching_Plan.xlsx with candidate links, match reasons, evidence locations, heuristic confidence tiers and unmatched targets. Candidate links are pending review.
- Attachment_Index.csv and Matching_Exceptions.csv with candidate mappings, missing candidates, ambiguous matches, duplicate files and potential version conflicts. After review the index also records copied paths.
- Database/project_index.sqlite with file metadata, extracted text, classifications and FTS5 search indexes.
- operation_log.jsonl with scan and report events.

Extracted text and file paths may be sensitive. Keep output local, review it before sharing, and never commit real project data.

## Search

    .\.venv\Scripts\python.exe scripts\search.py "D:\IPO_Project\IPO_Organizer_Output\Run_ID\Database\project_index.sqlite" "HT2025-001"

Search checks filenames, paths and extracted text. FTS5 trigram indexing supports substring searches. Queries shorter than three characters use a literal substring search. Results include the page, sheet, cell, slide or paragraph location when available.

## Classification

Rules are stored in src/ipo_organizer/file_categories.json. Set --category-config to use a separate JSON rules file. Filename, relative folder path and extracted text contribute evidence.

The result suggests one category and records its evidence, confidence label, candidate categories and whether a person should review it. Ambiguous contracts and unrecognized documents go to review. HIGH, MEDIUM and LOW are heuristic labels, not calibrated probabilities. Classification never triggers file operations.

## Supported parsing

PDF text and page-level OCR, XLSX and XLSM workbooks with all sheets and formula/cache values, DOCX paragraphs and tables, PPTX slide text and tables, TXT, CSV, TSV, Markdown, JSON and XML text, PNG, JPEG and TIFF OCR, plus ZIP member inventory and recursive parsing within safety limits.

Legacy DOC/XLS/PPT, RAR and 7z are reported as unsupported. PDF tables are not yet emitted as structured tables. OCR accuracy is not guaranteed.

## Tests

    .\.venv\Scripts\python.exe -m pytest -q

Tests use generated documents and synthetic files. They do not require confidential project materials.

## Security defaults

Scanning and matching never modify source files. Phase 5 copies only explicitly approved files into the run output. It never moves or renames originals and refuses overwrites. Model calls are disabled by default and the optional provider connects directly to the local Ollama service. ZIP traversal, encrypted members, excessive expansion, large documents, nested archives and unsupported formats are limited or reported. Extracted text is written locally because it may contain confidential information.

## Development stage

Phases 1–6 cover scanning, classification, working-paper analysis, candidate matching, reviewed copying and Codex integration. Semantic suggestions require a locally installed model and remain subject to review. The tool does not assess diligence sufficiency.

## License

This project is distributed under the [MIT License](LICENSE).
