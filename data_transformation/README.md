# Data Transformation Scripts

This directory contains scripts for data transformation, enrichment, and quality checks of the IDoFT flaky test dataset.

## Directory Structure

```
data_transformation/
├── __init__.py                           # Package init
├── extract_tests_with_fixes.py           # Extract tests with fix evidence and classify links
├── identify_edge_cases.py                # Find and export evidence edge-cases (for curation)
├── output/                               # Generated CSV files
│   ├── pr-data-with-fixes.csv
│   ├── gr-data-with-fixes.csv
│   ├── py-data-with-fixes.csv
│   ├── edge_cases_report.csv             # Summary with descriptions and links
│   └── edge_cases/                       # One CSV per edge case (ALL rows; first column is dataset)
│       ├── edge_case_*.csv
│       └── ...
└── README.md                             # This file
```

## Requirements
- Python 3.9+
- pandas

Install:
```bash
pip install pandas
```

## Scripts

### 1) `extract_tests_with_fixes.py`
**Purpose**: Extract all flaky tests that have a fix status AND verifiable evidence, and classify the evidence for downstream automation.

**What it does**:
- Filters statuses: `DeveloperFixed`, `Accepted`, `InspiredAFix`, `FixedOrder`.
- Parses evidence from both columns:
  - `PR Link`
  - `Notes`
- Excludes self-referential links to the dataset (current: `TestingResearchIllinois/idoft`).
- Detects and normalizes special patterns:
  - PR commit URLs `/pull/{num}/commits/{sha}` → normalized to `/commit/{sha}`.
  - Bare commit SHAs (40 hex chars) found in Notes or PR Link → converted to full commit URLs using the `Project URL`.
- Prioritizes evidence for automated origin analysis:
  - Priority: `commit` (high) > `bare_sha` (high) > `pr` (medium) > `issue` (low) > `branch` (low).

**New columns added to outputs**:
- `Best_Fix_Link` — the highest-priority link to use.
- `Fix_Link_Type` — one of `commit | pr | bare_sha | issue | branch | unknown`.
- `All_Fix_Links` — semicolon-separated list of all links found across PR Link and Notes.
- `Evidence_Quality` — `high | medium | low` based on link type.

**Usage**:
```bash
# from repository root
python data_transformation/extract_tests_with_fixes.py
```

**Outputs** (saved to `data_transformation/output/`):
- `pr-data-with-fixes.csv`
- `gr-data-with-fixes.csv`
- `py-data-with-fixes.csv`

---

### 2) `identify_edge_cases.py`
**Purpose**: Identify and export evidence-related edge cases to improve data consistency and aid manual curation.

**Key behaviors**:
- Processes only fixed tests.
- Saves a summary CSV and per-edge-case CSVs.
- Each per-edge-case CSV contains **ALL** matching rows (not just samples) and has `dataset` as the first column.
- Outputs for per-edge-case files live under `output/edge_cases/`.

**Current edge-case taxonomy**:
- `pr_link_and_notes` — Both PR Link column AND commit/PR in Notes.
- `idoft_repo_link` — Link to the current dataset repo; excluded as evidence.
- `old_dataset_repo_link` — Link to the old dataset repo name (`flaky-test-dataset`); excluded as evidence.
- `no_evidence` — No valid GitHub evidence after exclusions (and after considering bare SHAs).
- `bare_commit_sha` — Bare 40-char SHA found in Notes or PR Link (not part of a URL).
- `pr_commit_url` — URLs like `/pull/{num}/commits/{sha}` (should be normalized to `/commit/{sha}`).
- `multiple_links_in_notes` — Multiple GitHub links in Notes.
- `multiple_commits` — More than one distinct commit link in Notes.
- `fork_link` — Evidence points to a different org than the project (potential fork fix).
- `branch_tree_link` — Branch/tree link (unstable reference).
- `short_sha_reference` — Short 7–9 char SHAs in Notes without a full URL.

**Usage**:
```bash
# from repository root
python data_transformation/identify_edge_cases.py
```

**Outputs**:
- `data_transformation/output/edge_cases_report.csv`
  - Columns: `Edge_Case, Description, Count, Sample_Count, Detailed_CSV`.
- `data_transformation/output/edge_cases/edge_case_<name>_samples.csv`
  - Contains ALL rows for that edge case.
  - First column is `dataset` for quick filtering (Java-Maven, Java-Gradle, Python).

---

## Typical Workflow
```
pr-data.csv / gr-data.csv / py-data.csv
    ↓
python data_transformation/extract_tests_with_fixes.py
    ↓
*-with-fixes.csv (adds Best_Fix_Link / Fix_Link_Type / Evidence_Quality)
    ↓
python data_transformation/identify_edge_cases.py
    ↓
edge_cases_report.csv + edge_cases/*.csv (curation targets)
```

## Notes
- Run scripts from the repository root.
- Edge-case CSVs include complete sets (not capped at 10) to support thorough review.
- Evidence from PR commit pages is normalized to commit URLs; bare SHAs get full URLs.
- Links to the dataset repository (current and old name) are tracked for cleanup and excluded as evidence.

---

## Deprecated / Removed
- `extract_fixed_without_evidence.py` — removed; its functionality is superseded by `identify_edge_cases.py` (see `no_evidence` and detailed per-edge-case CSVs).
