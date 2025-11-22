#!/usr/bin/env python3
"""
Identify Edge Cases in Fix Evidence

This script analyzes the dataset to identify and categorize all edge cases
in the fix evidence (PR Link and Notes columns) for fixed tests.

Output:
  - Console report with statistics for each edge case type
  - origin_of_flakiness/output/edge_cases_report.csv - Detailed breakdown
  - origin_of_flakiness/output/edge_cases_samples.csv - Sample rows for each edge case
"""

import pandas as pd
import re
import sys
from pathlib import Path
from collections import defaultdict


# Define fix statuses
FIX_STATUSES = ["DeveloperFixed", "Accepted", "InspiredAFix", "FixedOrder"]


class EdgeCaseAnalyzer:
    """Analyzer for identifying edge cases in fix evidence"""

    def __init__(self):
        self.edge_cases = defaultdict(list)
        self.stats = defaultdict(int)

    def analyze_row(self, idx, row):
        """Analyze a single row and identify all applicable edge cases"""
        pr_link = str(row["PR Link"]).strip() if pd.notna(row["PR Link"]) else ""
        notes = str(row["Notes"]) if pd.notna(row["Notes"]) else ""
        project_url = str(row["Project URL"]) if pd.notna(row["Project URL"]) else ""
        dataset = str(row["Dataset"]) if pd.notna(row["Dataset"]) else "Unknown"

        row_edge_cases = []

        # Edge Case 1: Multiple links in Notes (semicolon or multiple github.com)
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

        # Edge Case 2: Bare commit SHA (40 hex chars, no URL)
        bare_sha_pattern = r"\b([a-f0-9]{40})\b"

        # Check in Notes
        bare_shas_notes = re.findall(bare_sha_pattern, notes)
        # Filter out those that are part of a URL
        bare_shas_standalone_notes = []
        for sha in bare_shas_notes:
            if f"commit/{sha}" not in notes:
                bare_shas_standalone_notes.append(sha)

        # Check in PR Link column
        bare_shas_pr = re.findall(bare_sha_pattern, pr_link)
        # Filter out those that are part of a URL
        bare_shas_standalone_pr = []
        for sha in bare_shas_pr:
            if f"commit/{sha}" not in pr_link:
                bare_shas_standalone_pr.append(sha)

        # Combine both sources
        bare_shas_standalone = list(
            set(bare_shas_standalone_notes + bare_shas_standalone_pr)
        )

        if bare_shas_standalone:
            row_edge_cases.append("bare_commit_sha")
            # Determine source(s)
            sources = []
            if bare_shas_standalone_notes:
                sources.append("Notes")
            if bare_shas_standalone_pr:
                sources.append("PR Link")
            source_str = " and ".join(sources)

            self.edge_cases["bare_commit_sha"].append(
                {
                    "dataset": dataset,
                    "index": idx,
                    "project": project_url,
                    "status": row["Status"],
                    "pr_link": pr_link,
                    "notes": notes[:200],
                    "shas": ", ".join(bare_shas_standalone[:3]),
                    "source": source_str,
                }
            )

        # Edge Case 3: Fork links (different org than project)
        if "github.com" in notes and "github.com" in project_url:
            project_match = re.search(r"github\.com/([^/]+)/([^/]+)", project_url)
            if project_match:
                project_org = project_match.group(1).lower()
                notes_matches = re.findall(r"github\.com/([^/]+)/([^/]+)", notes)

                for note_org, note_repo in notes_matches:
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

        # Edge Case 4: idoft repository links (should be excluded)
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

        # Edge Case 5: Branch/tree links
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

        # Edge Case 6: Both PR Link and commit/PR in Notes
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

        # Edge Case 7: Old dataset repository links (flaky-test-dataset - old name of idoft)
        # This is the old name of the dataset repository before it was renamed to "idoft"
        has_old_repo_link = (
            "TestingResearchIllinois/flaky-test-dataset" in notes
            or "TestingResearchIllinois/flaky-test-dataset" in pr_link
        )
        if has_old_repo_link:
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

        # Edge Case 8: No evidence at all
        # Check PR Link and Notes separately for non-idoft GitHub links
        has_valid_pr_link = (
            "github.com" in pr_link and "TestingResearchIllinois/idoft" not in pr_link
        )
        has_valid_notes = (
            "github.com" in notes and "TestingResearchIllinois/idoft" not in notes
        )

        # Also check for bare SHAs (valid evidence)
        has_bare_sha_evidence = (
            bool(re.search(r"\b[a-f0-9]{40}\b", notes)) if notes else False
        )

        # No evidence if neither PR Link nor Notes have valid GitHub links (and no bare SHA)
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

        # Edge Case 9: Multiple commits in Notes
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

        # Edge Case 10: PR commit URLs (pull/{number}/commits/{sha})
        # These should be normalized to direct commit URLs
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
                    "issue": "Contains /pull/{number}/commits/{sha} which should be normalized to /commit/{sha}",
                }
            )

        # Edge Case 11: Short SHA reference (7-9 chars) without full URL
        # Check for patterns like "Fixed in abc123" without full URL
        short_sha_pattern = r"\b([a-f0-9]{7,9})\b"
        short_shas = re.findall(short_sha_pattern, notes)
        # Filter those already in URLs
        short_shas_standalone = [
            sha
            for sha in short_shas
            if sha not in notes.replace(f"/{sha}", "").replace(f"={sha}", "")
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

        # Update statistics
        for case in set(row_edge_cases):
            self.stats[case] += 1

        return row_edge_cases

    def print_report(self):
        """Print a summary report of all edge cases"""
        print("\n" + "=" * 80)
        print("EDGE CASE IDENTIFICATION REPORT")
        print("=" * 80)

        print("\nEDGE CASE SUMMARY:")
        print("-" * 80)

        edge_case_descriptions = {
            "multiple_links_in_notes": "Multiple GitHub links in Notes (semicolon-separated)",
            "bare_commit_sha": "Bare commit SHA (40 hex chars without URL)",
            "fork_link": "Fix in fork/different repository",
            "idoft_repo_link": "Link to idoft dataset repo (current name - should exclude)",
            "old_dataset_repo_link": "Link to old dataset repo (flaky-test-dataset - old name of idoft)",
            "branch_tree_link": "Branch/tree link (unstable reference)",
            "pr_link_and_notes": "Both PR Link column AND commit/PR in Notes",
            "issue_only": "Issue link only (no commit/PR reference)",
            "no_evidence": "No GitHub evidence found",
            "multiple_commits": "Multiple commit links in Notes",
            "pr_commit_url": "PR commit URL (/pull/{num}/commits/{sha}) - should normalize to /commit/{sha}",
            "short_sha_reference": "Short SHA reference (7-9 chars)",
        }

        # Sort by count descending
        sorted_cases = sorted(self.stats.items(), key=lambda x: x[1], reverse=True)

        for case, count in sorted_cases:
            desc = edge_case_descriptions.get(case, case)
            print(f"  {desc:55} : {count:5} cases")

        print("\n" + "=" * 80)
        print(
            f"Total unique rows with edge cases: {len(set(idx for cases in self.edge_cases.values() for case in cases for idx in [case['index']]))}"
        )
        print("=" * 80)

    def save_report(self, output_dir):
        """Save detailed reports to CSV files"""
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Create edge_cases subdirectory
        edge_cases_dir = output_dir / "edge_cases"
        edge_cases_dir.mkdir(parents=True, exist_ok=True)

        # Edge case descriptions for the report
        edge_case_descriptions = {
            "multiple_links_in_notes": "Multiple GitHub links in Notes (semicolon-separated)",
            "bare_commit_sha": "Bare commit SHA (40 hex chars without URL)",
            "fork_link": "Fix in fork/different repository",
            "idoft_repo_link": "Link to idoft dataset repo (current name - should exclude)",
            "old_dataset_repo_link": "Link to old dataset repo (flaky-test-dataset - old name of idoft)",
            "branch_tree_link": "Branch/tree link (unstable reference)",
            "pr_link_and_notes": "Both PR Link column AND commit/PR in Notes",
            "issue_only": "Issue link only (no commit/PR reference)",
            "no_evidence": "No GitHub evidence found",
            "multiple_commits": "Multiple commit links in Notes",
            "pr_commit_url": "PR commit URL (/pull/{num}/commits/{sha}) - should normalize to /commit/{sha}",
            "short_sha_reference": "Short SHA reference (7-9 chars)",
        }

        # Summary report with descriptions and links to detailed files
        summary_data = []
        for case, count in self.stats.items():
            sample_file = f"edge_cases/edge_case_{case}_samples.csv"
            description = edge_case_descriptions.get(case, case)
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
        print(f"\nSaved summary report: {summary_file}")

        # Detailed samples for each edge case (saved in edge_cases subdirectory)
        # Save ALL cases, not just first 10
        for case_name, cases in self.edge_cases.items():
            if cases:
                # Save all samples
                df = pd.DataFrame(cases)

                # Ensure 'dataset' is the first column
                if "dataset" in df.columns:
                    cols = ["dataset"] + [col for col in df.columns if col != "dataset"]
                    df = df[cols]

                sample_file = edge_cases_dir / f"edge_case_{case_name}_samples.csv"
                df.to_csv(sample_file, index=False)
                print(f"Saved {len(cases)} samples for {case_name}: {sample_file}")


def main():
    print("=" * 80)
    print("Edge Case Identification for Fix Evidence")
    print("=" * 80)

    # Check if we're in the right directory
    data_dir = Path(".")
    if not (data_dir / "pr-data.csv").exists():
        print("\nError: Could not find pr-data.csv")
        print(
            "Please run this script from the idoft directory containing the CSV files."
        )
        sys.exit(1)

    # Load datasets
    print("\nLoading datasets...")
    try:
        pr_data = pd.read_csv("pr-data.csv")
        gr_data = pd.read_csv("gr-data.csv")
        py_data = pd.read_csv("py-data.csv")
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)

    # Add dataset identifier
    pr_data["Dataset"] = "Java-Maven"
    gr_data["Dataset"] = "Java-Gradle"
    py_data["Dataset"] = "Python"

    print(f"  Java Maven (pr-data.csv): {len(pr_data)} tests")
    print(f"  Java Gradle (gr-data.csv): {len(gr_data)} tests")
    print(f"  Python (py-data.csv): {len(py_data)} tests")

    # Combine datasets
    all_data = pd.concat([pr_data, gr_data, py_data], ignore_index=True)
    print(f"\nTotal tests: {len(all_data)}")

    # Filter to fixed tests only
    fixed_tests = all_data[all_data["Status"].isin(FIX_STATUSES)].copy()
    print(f"Fixed tests (any fix status): {len(fixed_tests)}")

    # Analyze edge cases
    print("\nAnalyzing edge cases...")
    analyzer = EdgeCaseAnalyzer()

    for idx, row in fixed_tests.iterrows():
        analyzer.analyze_row(idx, row)

    # Print report
    analyzer.print_report()

    # Save detailed reports
    output_dir = Path("origin_of_flakiness/output")
    analyzer.save_report(output_dir)

    print("\n" + "=" * 80)
    print("Analysis complete!")
    print("=" * 80)

    return 0


if __name__ == "__main__":
    sys.exit(main())
