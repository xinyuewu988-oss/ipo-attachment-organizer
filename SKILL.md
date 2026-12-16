---
name: ipo-attachment-organizer
description: Inventory IPO project files, identify working-paper fields and explicit attachment requests, rank local attachment candidates, and organize only human-approved copies. Use when preparing IPO evidence for review.
---

# IPO Working Paper Attachment Organizer

## Inventory and classification

1. Ask for the project root if the user has not provided it. Do not guess the project root. Locate the runtime root containing scripts/main.py and pyproject.toml. In a standalone installation this is the skill directory. In the source repository it is the ancestor containing those files.
2. Run the local workflow from the runtime root with its virtual environment. Use scripts/main.py with the project path. Set --ocr-backend none to disable OCR or choose tesseract or windows explicitly. If the environment is missing, follow docs/user_guide.md for setup.
3. Use --category-config with a JSON rule file when the user supplies project-specific category rules.
4. Phase 3 detects a single named working-papers directory. When multiple candidates are reported, do not analyze one arbitrarily; ask the user to select one with --working-papers-dir.
5. Show the run directory, file and parse counts, category totals, review count, OCR count, working-papers directory status, working-paper review count and attachment-match counts.
6. Surface unreadable, unsupported, oversized, malformed, unrecognized, conflicting and OCR-pending files. Treat confidence labels as heuristics.
7. Phase 3 extracts fields from XLSX, XLSM and DOCX files; other supported formats remain inventoried but are not analyzed as working papers.
8. Phase 4 creates heuristic attachment candidates from local metadata and extracted text. Keep match reasons, source locations, conflicts and HIGH/MEDIUM/LOW tiers visible. All candidates require human review. If the user requests local semantic review and has installed a local Ollama model, pass --semantic-model with its name. Add --semantic-classification only when requested.
9. Phase 5 uses Attachment_Review_Template.csv. Preview first with scripts/apply_review.py. Copy only rows explicitly marked approved and only after the user confirms execution with --apply. Report the attachment index, exceptions and copied count. Use --naming-rules with a user-provided JSON file for naming suggestions when available.

## Search

Use scripts/search.py with the run's Database/project_index.sqlite and a quoted query. Report the file path and source page, sheet, cell, slide or paragraph for each result.

## Safety and interpretation

- Keep processing local. Use a trusted local Ollama service with a locally installed model. Do not send project contents to an external model or service.
- Phases 1 through 4 read source files and write reports and indexes. They do not modify source files. Phase 5 copies approved files into the run output and never moves or renames originals.
- Exclude the output directory from scanning. Do not follow symlinks or reparse points.
- ZIP contents are read in memory only. Never execute archive members. Surface unsafe paths and resource-limit violations.
- Extracted text and the SQLite index may contain confidential information. Keep them local and out of Git.
- Category rules live in src/ipo_organizer/file_categories.json. Keep the evidence and alternative candidates visible for review.
- OCR may misread identifiers and amounts. Preserve the source location and mark OCR issues.
- Phase 3 extracts working-paper fields and explicit attachment references or support-document requests. Keep source locations visible and require human review; do not infer attachment relationships or diligence sufficiency.
- Phase 4 suggests candidate matches only. Do not present a candidate as confirmed or copy files during matching.
- Copy only decisions marked approved; preserve original names by default, do not invent numbering rules, and refuse overwrites or files whose source hash changed.
- The tool does not assess diligence sufficiency. Do not claim that copied files fully support a working-paper conclusion.
- Read docs/architecture.md when explaining supported formats or known limitations.
