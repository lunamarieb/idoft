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
        # Neutral files that don't affect classification (build configs, dependencies)
        self.neutral_file_patterns = [
            r"pom\.xml$",  # Maven (any depth)
            r"build\.gradle(\.kts)?$",  # Gradle
            r"settings\.gradle(\.kts)?$",  # Gradle settings
            r"gradle\.properties$",  # Gradle properties
            r"gradlew(\.bat)?$",  # Gradle wrapper
            r"gradle/wrapper/",  # Gradle wrapper directory
            r"package\.json$",  # npm
            r"package-lock\.json$",  # npm
            r"yarn\.lock$",  # Yarn
            r"requirements\.txt$",  # Python pip
            r"requirements-.*\.txt$",  # Python pip (dev, test, etc.)
            r"setup\.py$",  # Python setup
            r"setup\.cfg$",  # Python setup config
            r"Pipfile(\.lock)?$",  # Python Pipenv
            r"pyproject\.toml$",  # Python poetry/PEP 518
            r"poetry\.lock$",  # Python poetry
            r"Gemfile(\.lock)?$",  # Ruby
            r"\.gitignore$",  # Git ignore
            r"\.gitattributes$",  # Git attributes
            r"\.dockerignore$",  # Docker ignore
            r"Dockerfile(\.\w+)?$",  # Docker (including Dockerfile.dev, etc.)
            r"docker-compose\.ya?ml$",  # Docker compose
            r"\.travis\.yml$",  # Travis CI
            r"\.github/workflows/",  # GitHub Actions
            r"\.gitlab-ci\.yml$",  # GitLab CI
            r"circle\.yml$",  # Circle CI
            r"\.circleci/",  # Circle CI
            r"\.editorconfig$",  # Editor config
            r"\.prettierrc",  # Prettier config
            r"\.eslintrc",  # ESLint config
            r"\.pylintrc$",  # Pylint config
            r"\.flake8$",  # Flake8 config
            r"tox\.ini$",  # Tox config
            r"\.coveragerc$",  # Coverage config
            r"codecov\.ya?ml$",  # Codecov config
            r"\.codeclimate\.ya?ml$",  # Code Climate
            r"sonar-project\.properties$",  # SonarQube
            r"README(\.\w+)?$",  # README files (README.md, README.txt, etc.)
            r"LICENSE(\.\w+)?$",  # LICENSE files
            r"CHANGELOG(\.\w+)?$",  # CHANGELOG files
            r"CONTRIBUTING(\.\w+)?$",  # CONTRIBUTING files
            r"NOTICE(\.\w+)?$",  # NOTICE files
            r"AUTHORS(\.\w+)?$",  # AUTHORS files
        ]
        self.test_file_patterns = [
            r"[Tt]est\.",  # Test.java, MyTest.java
            r"[Tt]ests\.",  # Tests.java, MyTests.java
            r"_test\.",  # my_test.py
            r"_tests\.",  # my_tests.py
            r"^test_",  # test_my.py (starts with test_)
            r"^tests_",  # tests_my.py
            r"Test[A-Z]",  # TestMyClass (Test followed by uppercase)
            r"Tests[A-Z]",  # TestsMyClass
            r"[A-Z]\w*Test\.",  # SomethingTest.java (PascalCase ending with Test.)
            r"[A-Z]\w*Tests\.",  # SomethingTests.java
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

    def is_neutral_file(self, file_path: str) -> bool:
        """
        Determine if a file is a neutral file (build/config) that shouldn't affect classification.

        Args:
            file_path: The file path to classify

        Returns:
            True if the file is neutral (build/config), False otherwise
        """
        for pattern in self.neutral_file_patterns:
            if re.search(pattern, file_path, re.IGNORECASE):
                return True
        return False

    def classify_files(self, file_infos: List[dict], debug: bool = False) -> str:
        """
        Classify files as Test, SUT, manual, or unknown based on changed file paths.

        Args:
            file_infos: List of file information dictionaries with keys "filename", "additions", "deletions"
            debug: If True, print detailed classification information

        Returns:
            "Test", "SUT", "manual", or "unknown"

        Classification Rules:
            - Neutral files (build configs, dependencies) are ignored
            - Test: if only test files are changed (excluding neutral files)
            - SUT: if only non-test (production) files are changed (excluding neutral files)
            - manual: if both test and production files are changed
            - unknown: if no file information is available or only neutral files
        """
        if not file_infos:
            return "unknown"

        test_files = 0
        sut_files = 0
        neutral_files = 0

        if debug:
            print(f"\n{'=' * 80}")
            print(f"Classifying {len(file_infos)} file(s)")
            print(f"{'=' * 80}")

        for info in file_infos:
            name = info.get("filename", "")

            # Skip neutral files (build configs, etc.)
            if self.is_neutral_file(name):
                neutral_files += 1
                if debug:
                    print(f"[NEUTRAL] {name}")
                continue

            if self.is_test_file(name):
                test_files += 1
                if debug:
                    print(f"[TEST   ] {name}")
            else:
                sut_files += 1
                if debug:
                    print(f"[SUT    ] {name}")

        if debug:
            print("\nSummary:")
            print(f"  Test files: {test_files}")
            print(f"  SUT files: {sut_files}")
            print(f"  Neutral files: {neutral_files} (ignored)")

        if test_files > 0 and sut_files == 0:
            result = "Test"
        elif sut_files > 0 and test_files == 0:
            result = "SUT"
        elif test_files > 0 and sut_files > 0:
            result = "manual"
        else:
            result = "unknown"

        if debug:
            print(f"  Classification: {result}")
            print(f"{'=' * 80}\n")

        return result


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
        self.pr_files_cache = {}  # pr_url -> list of changed files (from PR directly)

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

    def get_pr_changed_files(self, pr_url: str) -> Optional[List[dict]]:
        """
        Fetch the list of changed files directly from the PR (Files changed tab).
        This is more accurate than aggregating commits because it shows the net result.

        Args:
            pr_url: GitHub PR URL

        Returns:
            List of changed file info dicts, or None if unable to fetch
        """
        # Check cache first
        if pr_url in self.pr_files_cache:
            return self.pr_files_cache[pr_url]

        # Parse PR URL: https://github.com/org/repo/pull/123
        match = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", pr_url)
        if not match:
            self.pr_files_cache[pr_url] = None
            return None

        org, repo_name, pr_number = match.groups()
        try:
            repo = self.g.get_repo(f"{org}/{repo_name}")
            pr = repo.get_pull(int(pr_number))

            # Get files directly from PR (this is the "Files changed" tab)
            files = [
                {
                    "filename": f.filename,
                    "additions": getattr(f, "additions", 0),
                    "deletions": getattr(f, "deletions", 0),
                    "status": getattr(f, "status", "modified"),
                }
                for f in pr.get_files()
            ]

            self.pr_files_cache[pr_url] = files
            return files
        except Exception as e:
            print(f"  Warning: Error fetching PR files {pr_url}: {e}")
            self.pr_files_cache[pr_url] = None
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
            # For PRs, use the direct PR files (Files changed tab) instead of aggregating commits
            # This is more accurate because it shows net changes (ignores reverted changes)
            files = self.get_pr_changed_files(best_fix_link)
            if files is None:
                return "unknown"
            return self.classifier.classify_files(files)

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
