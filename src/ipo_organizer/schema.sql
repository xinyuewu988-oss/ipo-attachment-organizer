PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    project_root TEXT NOT NULL,
    created_at TEXT NOT NULL,
    file_count INTEGER NOT NULL,
    parsed_count INTEGER NOT NULL,
    ocr_required_count INTEGER NOT NULL,
    duplicate_count INTEGER NOT NULL,
    exception_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    run_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_extension TEXT NOT NULL,
    file_size INTEGER,
    creation_time TEXT,
    modification_time TEXT,
    sha256 TEXT,
    file_type TEXT NOT NULL,
    extraction_status TEXT NOT NULL,
    ocr_required INTEGER NOT NULL,
    duplicate_of TEXT,
    archive_path TEXT,
    PRIMARY KEY (run_id, file_id),
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_files_sha256 ON files(run_id, sha256);
CREATE INDEX IF NOT EXISTS idx_files_path ON files(run_id, file_path);

CREATE TABLE IF NOT EXISTS extracted_blocks (
    run_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    block_number INTEGER NOT NULL,
    location TEXT NOT NULL,
    content TEXT NOT NULL,
    details_json TEXT NOT NULL,
    PRIMARY KEY (run_id, file_id, block_number),
    FOREIGN KEY (run_id, file_id) REFERENCES files(run_id, file_id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS document_search USING fts5(
    run_id UNINDEXED,
    file_id UNINDEXED,
    location UNINDEXED,
    content,
    tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS classifications (
    run_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    category_code TEXT NOT NULL,
    category_name TEXT NOT NULL,
    confidence TEXT NOT NULL,
    reason TEXT NOT NULL,
    candidate_codes_json TEXT NOT NULL,
    needs_review INTEGER NOT NULL,
    PRIMARY KEY (run_id, file_id),
    FOREIGN KEY (run_id, file_id) REFERENCES files(run_id, file_id)
);

CREATE TABLE IF NOT EXISTS working_paper_directory_selection (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    selected_path TEXT,
    candidates_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE TABLE IF NOT EXISTS working_papers (
    run_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    paper_number TEXT,
    paper_number_candidates_json TEXT NOT NULL,
    paper_name TEXT NOT NULL,
    paper_type TEXT NOT NULL,
    counterparties_json TEXT NOT NULL,
    contract_numbers_json TEXT NOT NULL,
    transaction_numbers_json TEXT NOT NULL,
    content_summary TEXT NOT NULL,
    extraction_status TEXT NOT NULL,
    analysis_status TEXT NOT NULL,
    anomalies_json TEXT NOT NULL,
    PRIMARY KEY (run_id, file_id),
    FOREIGN KEY (run_id, file_id) REFERENCES files(run_id, file_id)
);

CREATE TABLE IF NOT EXISTS attachment_references (
    run_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    reference_number INTEGER NOT NULL,
    attachment_number TEXT NOT NULL,
    attachment_name TEXT,
    evidence_location TEXT NOT NULL,
    evidence_text TEXT NOT NULL,
    PRIMARY KEY (run_id, file_id, reference_number),
    FOREIGN KEY (run_id, file_id) REFERENCES working_papers(run_id, file_id)
);

CREATE TABLE IF NOT EXISTS attachment_requirements (
    run_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    requirement_id INTEGER NOT NULL,
    item_types_json TEXT NOT NULL,
    request_text TEXT NOT NULL,
    evidence_location TEXT NOT NULL,
    requirement_status TEXT NOT NULL,
    PRIMARY KEY (run_id, file_id, requirement_id),
    FOREIGN KEY (run_id, file_id) REFERENCES working_papers(run_id, file_id)
);

CREATE TABLE IF NOT EXISTS matching_targets (
    run_id TEXT NOT NULL,
    paper_file_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_label TEXT NOT NULL,
    item_type TEXT,
    attachment_number TEXT,
    source_location TEXT NOT NULL,
    source_text TEXT NOT NULL,
    match_status TEXT NOT NULL,
    review_status TEXT NOT NULL,
    candidate_count INTEGER NOT NULL,
    candidates_truncated INTEGER NOT NULL,
    PRIMARY KEY (run_id, paper_file_id, target_id),
    FOREIGN KEY (run_id, paper_file_id) REFERENCES working_papers(run_id, file_id)
);

CREATE TABLE IF NOT EXISTS attachment_matches (
    run_id TEXT NOT NULL,
    paper_file_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    candidate_file_id TEXT NOT NULL,
    match_level TEXT NOT NULL,
    rank_score INTEGER NOT NULL,
    match_method TEXT NOT NULL,
    match_reasons_json TEXT NOT NULL,
    working_paper_location TEXT NOT NULL,
    working_paper_evidence TEXT NOT NULL,
    candidate_location TEXT NOT NULL,
    candidate_evidence TEXT NOT NULL,
    review_status TEXT NOT NULL,
    PRIMARY KEY (run_id, paper_file_id, target_id, candidate_file_id),
    FOREIGN KEY (run_id, paper_file_id, target_id)
        REFERENCES matching_targets(run_id, paper_file_id, target_id),
    FOREIGN KEY (run_id, candidate_file_id) REFERENCES files(run_id, file_id)
);

CREATE INDEX IF NOT EXISTS idx_attachment_matches_candidate
    ON attachment_matches(run_id, candidate_file_id);

CREATE TABLE IF NOT EXISTS organization_operations (
    operation_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    paper_file_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    candidate_file_id TEXT NOT NULL,
    source_path TEXT NOT NULL,
    output_path TEXT,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id, paper_file_id, target_id, candidate_file_id)
        REFERENCES attachment_matches(run_id, paper_file_id, target_id, candidate_file_id)
);

CREATE INDEX IF NOT EXISTS idx_organization_operations_run
    ON organization_operations(run_id, created_at);
