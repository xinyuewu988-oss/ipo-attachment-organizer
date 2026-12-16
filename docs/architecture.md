# Architecture

## Modules

- scanner.py traverses source directories, hashes files, finds duplicate content and scans ZIP members.
- formats.py identifies supported formats from file signatures.
- archives.py checks ZIP paths and resource limits before reading members.
- parsers.py extracts PDF, Office, text and image content with source locations.
- ocr.py calls Tesseract or the experimental Windows OCR bridge locally.
- classifier.py applies configurable keyword rules and records category evidence and review state.
- working_paper_analyzer.py conservatively selects a named working-papers directory and extracts working-paper fields and explicit attachment references with source locations.
- attachment_matcher.py ranks candidate source files using filename, attachment/contract/transaction identifiers, counterparties, document type and extracted text. Every candidate remains pending human review.
- semantic.py defines a replaceable provider and a local Ollama implementation for optional classification and matching. It validates citations against the supplied excerpts.
- naming.py produces optional filename and folder suggestions from user-provided rules. Sequence numbers are generated only when enabled in those rules.
- attachment_index.py records original and organized file mappings.
- organizer.py reads the human-edited review CSV, previews approved copy operations by default, and verifies source hashes before an explicitly requested copy.
- database.py writes file metadata, extracted text, classifications, working-paper analysis, matching targets and candidate matches alongside FTS5 search indexes.
- reporting.py writes the inventory, extracted text, exceptions, working-paper analysis, matching plan, review template, summary, SQLite index and operation log.
- cli.py coordinates a run. models.py contains inventory and extraction records.

## Resource limits

Defaults cap individual input documents at 64 MiB, individual ZIP members at 32 MiB, expanded archive content at 128 MiB, archive depth at 3, members per archive at 5000, compression ratio at 200, PDF pages at 1000, worksheet cells at 200000, image pixels at 25 million, and project extracted text at 10 million characters.

No archive content is extracted to disk. Nested members share per-root archive budgets. ZIP files are never executed.

## Classification and search

Default IPO keyword rules live in src/ipo_organizer/file_categories.json. A separate JSON rule file can be passed with --category-config. Filename, relative folder path and extracted text are considered. Unmatched or conflicting evidence is sent to manual review.

Confidence labels are heuristics and do not represent calibrated probabilities. Search uses SQLite FTS5 with trigram tokens for substring searches. Queries shorter than three characters use a literal substring scan.

SQLite stores extracted text for each run. It can contain confidential data, so keep run output local and out of version control.

## Traceability

SHA-256 identifies content. Inventory IDs are deterministic hashes of source paths. PDF page, spreadsheet sheet and cell, Word paragraph/table, and slide locations are retained with extracted text. Excel formula text and cached values are recorded separately.

## Known limitations

- Hashing reads the complete file, including files too large to parse.
- pypdf extracts page text but does not produce structured PDF tables.
- Excel formula caches can be absent or stale. The tool does not calculate formulas.
- Legacy binary Office formats and RAR/7z archives are not parsed.
- Tesseract must be installed separately with language data. The Windows OCR bridge depends on local OS support and is experimental.
- OCR may misread dates, amounts, contract numbers and names.
- Rule-based classification may miss synonyms or match incidental mentions. Low-confidence and conflicting cases require human review.
- Working-paper identification, type detection and field extraction use document text and filename patterns. Review every extracted value against its cited page, sheet/cell or table row before relying on it.
- Phase 3 currently analyzes XLSX, XLSM and DOCX working papers. Other supported formats remain inventoried and searchable but are not analyzed as working papers.
- Phase 4 uses local deterministic rules and optionally a replaceable semantic provider. The bundled provider connects to local Ollama. Model citations must occur in the supplied excerpts. Match tiers are heuristic labels, and rank scores only order candidates.
- Phase 5 copies only explicitly approved files into the run output. It preserves source names by default, supports reviewed naming suggestions, checks hashes before and after copying, and refuses overwrites. Previously recorded copies are verified before reuse.
- File-level parsing does not establish authenticity, diligence sufficiency, or attachment relationships.
- ZIP protections reduce resource and path risks but do not certify an archive or document as safe.

## Next phase

Phase 3 extracts working-paper identifiers, names, types, counterparties, contract and transaction numbers, attachment references and explicit support-document requests. Phase 4 creates candidate links with reasons and evidence locations. Optional semantic review considers up to five candidates per uncertain target. Phase 5 applies human-reviewed copies and reports incomplete targets and copy exceptions. Diligence assessment remains outside the tool's scope.
