#!/usr/bin/env python3
"""
Determine Test Origin (Simplified)

Classifies origin of flaky test fixes based on changed files:
- Test: only test files changed
- SUT: only non-test (production) files changed
- manual: both test and production files changed
- unknown: no file information available

This version removes all previously added heuristics (dominance, neutral files, ratio-based classification).
"""

import pandas as pd
import re
import os
import time
from pathlib import Path
from typing import Optional, List
from github import Github, Auth


class FileClassifier:
    """Basic file classifier without heuristic overrides."""

    def __init__(self):
        self.test_dir_patterns = [
            r"(^|/)test/",
            r"(^|/)tests/",
            r"(^|/)testing/",
            r"(^|/)__tests__/",
            r"(^|/)spec/",
            r"(^|/)specs/",
        ]
        self.test_file_patterns = [
            r"[Tt]est\.",  # Test.java
            r"[Tt]ests\.",  # Tests.java
            r"_test\.",  # my_test.py
            r"_tests\.",  # my_tests.py
            r"^test_",  # test_my.py (starts with test_)
            r"^tests_",  # tests_my.py
            r"Test[A-Z]",  # TestMyClass
            r"Tests[A-Z]",  # TestsMyClass
            r"\.test\.",  # my.test.js
            r"\.tests\.",  # my.tests.js
            r"\.spec\.",  # my.spec.js
            r"Spec\.",  # MySpec.java
            r"Specs\.",  # MySpecs.java
        ]

    def is_test_file(self, file_path: str) -> bool:
        """
        Determine if a file path indicates a test file.

        Args:
            file_path: The file path to classify

        Returns:
            True if the file appears to be test-related, False otherwise
        """
        # Directory patterns
        for pattern in self.test_dir_patterns:
            if re.search(pattern, file_path, re.IGNORECASE):
                return True

        # Get just the filename for pattern matching
        filename = file_path.split("/")[-1]

        # Check file name patterns
        for pattern in self.test_file_patterns:
            if re.search(pattern, filename):
                return True

        return False

    def classify_files(self, file_infos: List[dict]) -> str:
        """
        Classify files as Test, SUT, manual, or unknown based on changed file paths.

        Args:
            file_infos: List of file information dictionaries with keys "filename", "additions", "deletions"

        Returns:
            "Test", "SUT", "manual", or "unknown"

        Classification Rules:
            - Test: if only test files are changed
            - SUT: if only non-test (production) files are changed
            - manual: if both test and production files are changed
            - unknown: if no file information is available
        """
        if not file_infos:
            return "unknown"

        test_files = 0
        sut_files = 0

        for info in file_infos:
            name = info.get("filename", "")
            if self.is_test_file(name):
                test_files += 1
            else:
                sut_files += 1

        if test_files > 0 and sut_files == 0:
            return "Test"
        if sut_files > 0 and test_files == 0:
            return "SUT"
        if test_files > 0 and sut_files > 0:
            return "manual"
        return "unknown"


class GitHubOriginAnalyzer:
    """Analyzes commits and PRs to determine test origins using GitHub API"""

    def __init__(self):
        """
        Initialize the analyzer.
        """
        github_token = os.environ.get("GITHUB_TOKEN")
        if github_token:
            auth = Auth.Token(github_token)
            self.g = Github(auth=auth)
        else:
            self.g = Github()

        self.classifier = FileClassifier()

        # Caches to avoid redundant API calls
        self.commit_files_cache = {}  # commit_url -> list of changed files
        self.pr_commits_cache = {}  # pr_url -> list of commit SHAs

    def get_commit_changed_files(self, commit_url: str) -> Optional[List[dict]]:
        """
        Fetch the list of changed files for a commit.

        Args:
            commit_url: GitHub commit URL

        Returns:
            List of changed file paths, or None if unable to fetch
        """
        # Check cache first
        if commit_url in self.commit_files_cache:
            return self.commit_files_cache[commit_url]

        # Parse commit URL: https://github.com/org/repo/commit/sha
        match = re.match(
            r"https://github\.com/([^/]+)/([^/]+)/commit/([a-f0-9]+)", commit_url
        )
        if not match:
            self.commit_files_cache[commit_url] = None
            return None
        org, repo_name, sha = match.groups()
        try:
            repo = self.g.get_repo(f"{org}/{repo_name}")
            commit = repo.get_commit(sha)
            files = [
                {
                    "filename": f.filename,
                    "additions": getattr(f, "additions", 0),
                    "deletions": getattr(f, "deletions", 0),
                }
                for f in commit.files
            ]
            self.commit_files_cache[commit_url] = files
            return files
        except Exception as e:
            print(f"  Warning: Error fetching commit {commit_url}: {e}")
            self.commit_files_cache[commit_url] = None
            return None

    def get_pr_commit_shas(self, pr_url: str) -> Optional[List[str]]:
        """
        Fetch the list of commit SHAs in a PR.

        Args:
            pr_url: GitHub PR URL

        Returns:
            List of commit SHAs, or None if unable to fetch
        """
        # Check cache first
        if pr_url in self.pr_commits_cache:
            return self.pr_commits_cache[pr_url]

        # Parse PR URL: https://github.com/org/repo/pull/123
        match = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", pr_url)
        if not match:
            self.pr_commits_cache[pr_url] = None
            return None
        org, repo_name, pr_number = match.groups()
        try:
            repo = self.g.get_repo(f"{org}/{repo_name}")
            pr = repo.get_pull(int(pr_number))
            shas = [c.sha for c in pr.get_commits()]
            self.pr_commits_cache[pr_url] = shas
            return shas
        except Exception as e:
            print(f"  Warning: Error fetching PR {pr_url}: {e}")
            self.pr_commits_cache[pr_url] = None
            return None

    def get_pr_all_changed_files(
        self, pr_url: str, org: str, repo_name: str, commit_shas: List[str]
    ) -> Optional[List[dict]]:
        """
        Fetch all changed files across all commits in a PR.

        Args:
            pr_url: GitHub PR URL
            org: Organization name
            repo_name: Repository name
            commit_shas: List of commit SHAs in the PR

        Returns:
            List of all changed file paths across all commits, or None if unable to fetch
        """
        all_files = {}
        try:
            repo = self.g.get_repo(f"{org}/{repo_name}")
            for sha in commit_shas:
                commit_url = f"https://github.com/{org}/{repo_name}/commit/{sha}"
                if (
                    commit_url in self.commit_files_cache
                    and self.commit_files_cache[commit_url]
                ):
                    for fi in self.commit_files_cache[commit_url]:
                        all_files[fi["filename"]] = fi
                    continue
                try:
                    commit = repo.get_commit(sha)
                    files_here = [
                        {
                            "filename": f.filename,
                            "additions": getattr(f, "additions", 0),
                            "deletions": getattr(f, "deletions", 0),
                        }
                        for f in commit.files
                    ]
                    self.commit_files_cache[commit_url] = files_here
                    for fi in files_here:
                        all_files[fi["filename"]] = fi
                except Exception as e:
                    print(f"  Warning: Error fetching commit {sha} in PR {pr_url}: {e}")
                    continue
            return list(all_files.values()) if all_files else None
        except Exception as e:
            print(f"  Warning: Error aggregating PR {pr_url}: {e}")
            return None

    def determine_origin(
        self, best_fix_link: str, fix_link_type: str, num_commits: float
    ) -> str:
        """
        Determine the origin of a flaky test fix.

        Args:
            best_fix_link: The best evidence link (commit or PR URL)
            fix_link_type: Type of link ("commit", "pr", etc.)
            num_commits: Number of commits (for PRs)

        Returns:
            "Test", "SUT", "manual", or "unknown"
        """
        # Handle invalid or unknown link types
        if pd.isna(best_fix_link) or fix_link_type not in ["commit", "pr"]:
            return "unknown"

        # Handle commits
        if fix_link_type == "commit":
            files = self.get_commit_changed_files(best_fix_link)
            return self.classifier.classify_files(files or [])

        # Handle PRs
        elif fix_link_type == "pr":
            # Check if num_commits is valid
            if pd.isna(num_commits):
                return "unknown"

            shas = self.get_pr_commit_shas(best_fix_link)
            if not shas:
                return "unknown"

            match = re.match(
                r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", best_fix_link
            )
            if not match:
                return "unknown"
            org, repo_name, _ = match.groups()

            # Single commit PR - treat as a commit
            if int(num_commits) == 1 and len(shas) == 1:
                commit_url = f"https://github.com/{org}/{repo_name}/commit/{shas[0]}"
                files = self.get_commit_changed_files(commit_url)
                return self.classifier.classify_files(files or [])

            # Multiple commits PR - analyze all commits
            files = self.get_pr_all_changed_files(best_fix_link, org, repo_name, shas)
            return self.classifier.classify_files(files or [])

        return "unknown"


def process_dataset(input_file: str, output_file: str, analyzer: GitHubOriginAnalyzer):
    """
    Process a dataset and add the Origin column.

    Args:
        input_file: Path to input CSV file
        output_file: Path to output CSV file
        analyzer: GitHubOriginAnalyzer instance (with classification mode configured)
    """

    start = time.time()

    print(f"\nProcessing {input_file}...")

    # Load dataset
    df = pd.read_csv(input_file)
    print(f"  Loaded {len(df)} rows")

    # Check required columns
    required = ["Best_Fix_Link", "Fix_Link_Type", "Num_Commits"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        print(f"  Error: Missing columns {missing}")
        return

    # Process each row to determine origin
    origins = []
    api_calls_before = len(analyzer.commit_files_cache) + len(analyzer.pr_commits_cache)

    for i, row in df.iterrows():
        origin = analyzer.determine_origin(
            row["Best_Fix_Link"], row["Fix_Link_Type"], row["Num_Commits"]
        )
        origins.append(origin)

        # Progress indicator every 100 rows
        if (i + 1) % 100 == 0:
            print(f"    Processed {i + 1}/{len(df)} rows")

        # Small delay to be nice to GitHub API (only after actual API calls)
        api_calls_after = len(analyzer.commit_files_cache) + len(
            analyzer.pr_commits_cache
        )
        if api_calls_after > api_calls_before:
            time.sleep(0.1)
            api_calls_before = api_calls_after

    # Add Origin column
    df["Origin"] = origins

    # Report statistics
    counts = df["Origin"].value_counts()
    print("\n  Origin distribution:")
    for k, v in counts.items():
        print(f"    {k}: {v} ({v / len(df) * 100:.1f}%)")

    # Save to output
    df.to_csv(output_file, index=False)
    print(f"  Saved to {output_file}")
    elapsed = time.time() - start
    print(f"  Time: {elapsed:.2f}s")
    return {
        "file": input_file,
        "rows": len(df),
        "elapsed": elapsed,
        "origin_counts": counts.to_dict(),
    }


def main():
    """Main function to process all datasets"""

    start_all = time.time()

    print("=" * 80)
    print("Determine Test Origin (Simplified)")
    print("=" * 80)

    # Check for GitHub token
    if os.environ.get("GITHUB_TOKEN"):
        print("✓ GitHub API token found")
    else:
        print("⚠ No GITHUB_TOKEN - limited rate")

    analyzer = GitHubOriginAnalyzer()

    # Define input/output paths
    base = Path(__file__).parent / "output"

    datasets = [
        ("pr-data-with-fixes.csv", "pr-data-origin.csv"),
        ("gr-data-with-fixes.csv", "gr-data-origin.csv"),
        ("py-data-with-fixes.csv", "py-data-origin.csv"),
    ]

    # Process each dataset
    dataset_stats = []
    for src, dest in datasets:
        src_path = base / src
        if not src_path.exists():
            print(f"\n⚠ Skipping {src} (not found)")
            continue
        stats = process_dataset(str(src_path), str(base / dest), analyzer)
        dataset_stats.append(stats)

    print("\n" + "=" * 80)
    print("Complete")
    print("=" * 80)
    print(f"Total execution time: {time.time() - start_all:.2f}s")
    print(f"Unique commits: {len(analyzer.commit_files_cache)}")
    print(f"Unique PRs: {len(analyzer.pr_commits_cache)}")

    if dataset_stats:
        print("\nExecution Time Summary:")
        print("-" * 80)
        total_time = sum(s["elapsed"] for s in dataset_stats)
        for s in dataset_stats:
            print(
                f"{Path(s['file']).name:<25} {s['rows']:>6} rows  {s['elapsed']:>7.2f}s"
            )
        print("-" * 80)
        print(
            f"TOTAL{'':<20} {sum(s['rows'] for s in dataset_stats):>6} rows  {total_time:>7.2f}s"
        )


if __name__ == "__main__":
    main()
