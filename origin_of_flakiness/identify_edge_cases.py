#!/usr/bin/env python3
"""
Identify Edge Cases in Fix Evidence

Analyzes the IDoFT dataset to identify and categorize edge cases in the fix
evidence (PR Link and Notes columns) for fixed tests.

Pipeline position: Independent (can run in parallel with extract_tests_with_fixes.py)

Inputs:
  - pr-data.csv, gr-data.csv, py-data.csv (IDoFT root CSVs)
Outputs:
  - origin_of_flakiness/output/edge_cases_report.csv
  - origin_of_flakiness/output/edge_cases/edge_case_*_samples.csv
"""

import argparse
import logging
import re
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger(__name__)

FIX_STATUSES = ["DeveloperFixed", "Accepted", "InspiredAFix", "FixedOrder"]

EDGE_CASE_DESCRIPTIONS = {
    "multiple_links_in_notes": "Multiple GitHub links in Notes (semicolon-separated)",
    "bare_commit_sha": "Bare commit SHA (40 hex chars without URL)",
    "fork_link": "Fix in fork/different repository",
    "idoft_repo_link": "Link to idoft dataset repo (should exclude)",
    "old_dataset_repo_link": "Link to old dataset repo (flaky-test-dataset)",
    "branch_tree_link": "Branch/tree link (unstable reference)",
    "pr_link_and_notes": "Both PR Link column AND commit/PR in Notes",
    "issue_only": "Issue link only (no commit/PR reference)",
    "no_evidence": "No GitHub evidence found",
    "multiple_commits": "Multiple commit links in Notes",
    "pr_commit_url": "PR commit URL — should normalize to /commit/{sha}",
    "short_sha_reference": "Short SHA reference (7-9 chars)",
}


class EdgeCaseAnalyzer:
    """Analyzer for identifying edge cases in fix evidence."""

    def __init__(self):
        self.edge_cases = defaultdict(list)
        self.stats = defaultdict(int)

    def analyze_row(self, idx, row):
        """Analyze a single row and identify all applicable edge cases."""
        pr_link = str(row["PR Link"]).strip() if pd.notna(row["PR Link"]) else ""
        notes = str(row["Notes"]) if pd.notna(row["Notes"]) else ""
        project_url = str(row["Project URL"]) if pd.notna(row["Project URL"]) else ""
        dataset = str(row["Dataset"]) if pd.notna(row["Dataset"]) else "Unknown"

        row_edge_cases = []

        if notes:
            github_urls = re.findall(r"https://github\.com/[^\s;,]+", notes)
            if len(github_urls) > 1:
                row_edge_cases.append("multiple_links_in_notes")
                self.edge_cases["multiple_links_in_notes"].append(
                    {
                        "dataset": dataset,
                        "index": idx,
                        "project": project_url,
                        "status": row["Status"],
                        "pr_link": pr_link,
                        "notes": notes[:200],
                        "count": len(github_urls),
                    }
                )

        bare_sha_pattern = r"\b([a-f0-9]{40})\b"
        bare_shas_notes = [
            sha for sha in re.findall(bare_sha_pattern, notes)
            if f"commit/{sha}" not in notes
        ]
        bare_shas_pr = [
            sha for sha in re.findall(bare_sha_pattern, pr_link)
            if f"commit/{sha}" not in pr_link
        ]
        bare_shas_standalone = list(set(bare_shas_notes + bare_shas_pr))

        if bare_shas_standalone:
            row_edge_cases.append("bare_commit_sha")
            sources = []
            if bare_shas_notes:
                sources.append("Notes")
            if bare_shas_pr:
                sources.append("PR Link")
            self.edge_cases["bare_commit_sha"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:200],
                    "shas": ", ".join(bare_shas_standalone[:3]),
                    "source": " and ".join(sources),
                }
            )

        if "github.com" in notes and "github.com" in project_url:
            project_match = re.search(r"github\.com/([^/]+)/([^/]+)", project_url)
            if project_match:
                project_org = project_match.group(1).lower()
                notes_matches = re.findall(r"github\.com/([^/]+)/([^/]+)", notes)
                for note_org, _note_repo in notes_matches:
                    if (
                        note_org.lower() != project_org
                        and "testingresearchillinois" not in note_org.lower()
                    ):
                        row_edge_cases.append("fork_link")
                        self.edge_cases["fork_link"].append(
                            {
                                "dataset": dataset,
                                "index": idx,
                                "project": project_url,
                                "status": row["Status"],
                                "original_org": project_org,
                                "fork_org": note_org,
                                "pr_link": pr_link,
                                "notes": notes[:200],
                            }
                        )
                        break

        if (
            "TestingResearchIllinois/idoft" in notes
            or "TestingResearchIllinois/idoft" in pr_link
        ):
            row_edge_cases.append("idoft_repo_link")
            self.edge_cases["idoft_repo_link"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:200],
                }
            )

        if re.search(r"https://github\.com/[^/]+/[^/]+/tree/", notes):
            row_edge_cases.append("branch_tree_link")
            self.edge_cases["branch_tree_link"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "notes": notes[:200],
                }
            )

        has_pr_link = pr_link != "" and "github.com" in pr_link
        has_commit_in_notes = bool(re.search(r"github\.com/[^/]+/[^/]+/commit/", notes))
        has_pr_in_notes = bool(re.search(r"github\.com/[^/]+/[^/]+/pull/", notes))

        if has_pr_link and (has_commit_in_notes or has_pr_in_notes):
            row_edge_cases.append("pr_link_and_notes")
            self.edge_cases["pr_link_and_notes"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:200],
                    "has_commit": has_commit_in_notes,
                    "has_pr": has_pr_in_notes,
                }
            )

        if (
            "TestingResearchIllinois/flaky-test-dataset" in notes
            or "TestingResearchIllinois/flaky-test-dataset" in pr_link
        ):
            row_edge_cases.append("old_dataset_repo_link")
            self.edge_cases["old_dataset_repo_link"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:200],
                }
            )

        has_valid_pr_link = (
            "github.com" in pr_link and "TestingResearchIllinois/idoft" not in pr_link
        )
        has_valid_notes = (
            "github.com" in notes and "TestingResearchIllinois/idoft" not in notes
        )
        has_bare_sha_evidence = (
            bool(re.search(r"\b[a-f0-9]{40}\b", notes)) if notes else False
        )

        if not has_valid_pr_link and not has_valid_notes and not has_bare_sha_evidence:
            row_edge_cases.append("no_evidence")
            self.edge_cases["no_evidence"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:100],
                }
            )

        commit_links = re.findall(r"github\.com/[^/]+/[^/]+/commit/([a-f0-9]+)", notes)
        if len(commit_links) > 1:
            row_edge_cases.append("multiple_commits")
            self.edge_cases["multiple_commits"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "notes": notes[:200],
                    "commit_count": len(commit_links),
                    "commits": ", ".join(commit_links[:3]),
                }
            )

        pr_commit_pattern = r"github\.com/[^/]+/[^/]+/pull/\d+/commits/[a-f0-9]+"
        if re.search(pr_commit_pattern, notes) or re.search(pr_commit_pattern, pr_link):
            row_edge_cases.append("pr_commit_url")
            self.edge_cases["pr_commit_url"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:200],
                    "issue": "Contains /pull/{num}/commits/{sha} — should normalize to /commit/{sha}",
                }
            )

        short_sha_pattern = r"\b([a-f0-9]{7,9})\b"
        short_shas = re.findall(short_sha_pattern, notes)
        short_shas_standalone = [
            sha
            for sha in short_shas
            if sha in notes.replace(f"/{sha}", "").replace(f"={sha}", "")
        ]

        if short_shas_standalone and not bare_shas_standalone:
            row_edge_cases.append("short_sha_reference")
            self.edge_cases["short_sha_reference"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "notes": notes[:200],
                    "short_shas": ", ".join(short_shas_standalone[:3]),
                }
            )

        for case in set(row_edge_cases):
            self.stats[case] += 1

        return row_edge_cases

    def print_report(self):
        """Print a summary report of all edge cases."""
        log.info("Edge Case Summary:")
        sorted_cases = sorted(self.stats.items(), key=lambda x: x[1], reverse=True)
        for case, count in sorted_cases:
            desc = EDGE_CASE_DESCRIPTIONS.get(case, case)
            log.info("  %-55s : %5d cases", desc, count)

        unique_rows = len(
            set(
                case["index"]
                for cases in self.edge_cases.values()
                for case in cases
            )
        )
        log.info("Total unique rows with edge cases: %d", unique_rows)

    def save_report(self, output_dir):
        """Save detailed reports to CSV files."""
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        edge_cases_dir = output_dir / "edge_cases"
        edge_cases_dir.mkdir(parents=True, exist_ok=True)

        summary_data = []
        for case, count in self.stats.items():
            sample_file = f"edge_cases/edge_case_{case}_samples.csv"
            description = EDGE_CASE_DESCRIPTIONS.get(case, case)
            summary_data.append(
                {
                    "Edge_Case": case,
                    "Description": description,
                    "Count": count,
                    "Sample_Count": len(self.edge_cases[case]),
                    "Detailed_CSV": sample_file,
                }
            )

        summary_df = pd.DataFrame(summary_data)
        summary_df = summary_df.sort_values("Count", ascending=False)
        summary_file = output_dir / "edge_cases_report.csv"
        summary_df.to_csv(summary_file, index=False)
        log.info("Saved summary report: %s", summary_file)

        for case_name, cases in self.edge_cases.items():
            if cases:
                df = pd.DataFrame(cases)
                if "dataset" in df.columns:
                    cols = ["dataset"] + [col for col in df.columns if col != "dataset"]
                    df = df[cols]
                sample_file = edge_cases_dir / f"edge_case_{case_name}_samples.csv"
                df.to_csv(sample_file, index=False)
                log.info("Saved %d samples for %s", len(cases), case_name)


def main():
    parser = argparse.ArgumentParser(
        description="Identify edge cases in fix evidence for IDoFT datasets."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("."),
        help="Directory containing pr-data.csv, gr-data.csv, py-data.csv (default: cwd)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("origin_of_flakiness/output"),
        help="Output directory for edge case reports",
    )
    args = parser.parse_args()

    log.info("Edge Case Identification for Fix Evidence")

    if not (args.data_dir / "pr-data.csv").exists():
        log.error("Could not find pr-data.csv in %s", args.data_dir)
        sys.exit(1)

    pr_data = pd.read_csv(args.data_dir / "pr-data.csv")
    gr_data = pd.read_csv(args.data_dir / "gr-data.csv")
    py_data = pd.read_csv(args.data_dir / "py-data.csv")

    pr_data["Dataset"] = "Java-Maven"
    gr_data["Dataset"] = "Java-Gradle"
    py_data["Dataset"] = "Python"

    log.info("Loaded: pr=%d, gr=%d, py=%d", len(pr_data), len(gr_data), len(py_data))

    all_data = pd.concat([pr_data, gr_data, py_data], ignore_index=True)
    fixed_tests = all_data[all_data["Status"].isin(FIX_STATUSES)].copy()
    log.info("Fixed tests: %d", len(fixed_tests))

    analyzer = EdgeCaseAnalyzer()
    for idx, row in fixed_tests.iterrows():
        analyzer.analyze_row(idx, row)

    analyzer.print_report()
    analyzer.save_report(args.output_dir)

    log.info("Analysis complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
