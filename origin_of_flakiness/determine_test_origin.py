#!/usr/bin/env python3
"""
Determine Test Origin

Classifies the origin of flaky test fixes based on changed files:
  - Test:    only test files changed
  - SUT:     only non-test (production) files changed
  - manual:  both test and production files changed (needs manual review)
  - unknown: no file information available

Neutral files (build configs, CI files, documentation) are ignored during
classification.

Pipeline position: Step 2 (reads *-with-fixes.csv, outputs *-origin.csv)

Inputs:
  - origin_of_flakiness/output/pr-data-with-fixes.csv
  - origin_of_flakiness/output/gr-data-with-fixes.csv
  - origin_of_flakiness/output/py-data-with-fixes.csv
Outputs:
  - origin_of_flakiness/output/pr-data-origin.csv
  - origin_of_flakiness/output/gr-data-origin.csv
  - origin_of_flakiness/output/py-data-origin.csv

Requires:
  - GITHUB_TOKEN environment variable (optional, but recommended for API rate limits)
"""

import argparse
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import List, Optional

import pandas as pd
from github import Auth, Github

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger(__name__)


class FileClassifier:
    """Classifies file paths as test, SUT, or neutral."""

    def __init__(self):
        self.test_dir_patterns = [
            r"(^|/)test/",
            r"(^|/)tests/",
            r"(^|/)testing/",
            r"(^|/)__tests__/",
            r"(^|/)spec/",
            r"(^|/)specs/",
        ]
        self.neutral_file_patterns = [
            r"pom\.xml$",
            r"build\.gradle(\.kts)?$",
            r"settings\.gradle(\.kts)?$",
            r"gradle\.properties$",
            r"gradlew(\.bat)?$",
            r"gradle/wrapper/",
            r"package\.json$",
            r"package-lock\.json$",
            r"yarn\.lock$",
            r"requirements\.txt$",
            r"requirements-.*\.txt$",
            r"setup\.py$",
            r"setup\.cfg$",
            r"Pipfile(\.lock)?$",
            r"pyproject\.toml$",
            r"poetry\.lock$",
            r"Gemfile(\.lock)?$",
            r"\.gitignore$",
            r"\.gitattributes$",
            r"\.dockerignore$",
            r"Dockerfile(\.\w+)?$",
            r"docker-compose\.ya?ml$",
            r"\.travis\.yml$",
            r"\.github/workflows/",
            r"\.gitlab-ci\.yml$",
            r"circle\.yml$",
            r"\.circleci/",
            r"\.editorconfig$",
            r"\.prettierrc",
            r"\.eslintrc",
            r"\.pylintrc$",
            r"\.flake8$",
            r"tox\.ini$",
            r"\.coveragerc$",
            r"codecov\.ya?ml$",
            r"\.codeclimate\.ya?ml$",
            r"sonar-project\.properties$",
            r"README(\.\w+)?$",
            r"LICENSE(\.\w+)?$",
            r"CHANGELOG(\.\w+)?$",
            r"CONTRIBUTING(\.\w+)?$",
            r"NOTICE(\.\w+)?$",
            r"AUTHORS(\.\w+)?$",
        ]
        self.test_file_patterns = [
            r"[Tt]est\.",
            r"[Tt]ests\.",
            r"_test\.",
            r"_tests\.",
            r"^test_",
            r"^tests_",
            r"Test[A-Z]",
            r"Tests[A-Z]",
            r"[A-Z]\w*Test\.",
            r"[A-Z]\w*Tests\.",
            r"\.test\.",
            r"\.tests\.",
            r"\.spec\.",
            r"Spec\.",
            r"Specs\.",
        ]

    def is_test_file(self, file_path: str) -> bool:
        for pattern in self.test_dir_patterns:
            if re.search(pattern, file_path, re.IGNORECASE):
                return True
        filename = file_path.split("/")[-1]
        for pattern in self.test_file_patterns:
            if re.search(pattern, filename):
                return True
        return False

    def is_neutral_file(self, file_path: str) -> bool:
        for pattern in self.neutral_file_patterns:
            if re.search(pattern, file_path, re.IGNORECASE):
                return True
        return False

    def classify_files(self, file_infos: List[dict]) -> str:
        """
        Classify a set of changed files as Test, SUT, manual, or unknown.

        Neutral files (build configs, CI, docs) are ignored. If only test files
        remain, returns 'Test'; only production files returns 'SUT'; both returns
        'manual'; none returns 'unknown'.
        """
        if not file_infos:
            return "unknown"

        test_files = 0
        sut_files = 0

        for info in file_infos:
            name = info.get("filename", "")
            if self.is_neutral_file(name):
                continue
            if self.is_test_file(name):
                test_files += 1
            else:
                sut_files += 1

        if test_files > 0 and sut_files == 0:
            return "Test"
        elif sut_files > 0 and test_files == 0:
            return "SUT"
        elif test_files > 0 and sut_files > 0:
            return "manual"
        else:
            return "unknown"


class GitHubOriginAnalyzer:
    """Analyzes commits and PRs to determine test origins using GitHub API."""

    def __init__(self):
        github_token = os.environ.get("GITHUB_TOKEN")
        if github_token:
            auth = Auth.Token(github_token)
            self.g = Github(auth=auth)
        else:
            self.g = Github()

        self.classifier = FileClassifier()
        self.commit_files_cache = {}
        self.pr_files_cache = {}

    def get_commit_changed_files(self, commit_url: str) -> Optional[List[dict]]:
        """Fetch changed files for a commit."""
        if commit_url in self.commit_files_cache:
            return self.commit_files_cache[commit_url]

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
            log.warning("Error fetching commit %s: %s", commit_url, e)
            self.commit_files_cache[commit_url] = None
            return None

    def get_pr_changed_files(self, pr_url: str) -> Optional[List[dict]]:
        """Fetch changed files from the PR's 'Files changed' tab."""
        if pr_url in self.pr_files_cache:
            return self.pr_files_cache[pr_url]

        match = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", pr_url)
        if not match:
            self.pr_files_cache[pr_url] = None
            return None

        org, repo_name, pr_number = match.groups()
        try:
            repo = self.g.get_repo(f"{org}/{repo_name}")
            pr = repo.get_pull(int(pr_number))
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
            log.warning("Error fetching PR files %s: %s", pr_url, e)
            self.pr_files_cache[pr_url] = None
            return None

    def determine_origin(
        self, best_fix_link: str, fix_link_type: str, num_commits: float
    ) -> str:
        """
        Determine the origin of a flaky test fix.

        Returns 'Test', 'SUT', 'manual', or 'unknown'.
        """
        if pd.isna(best_fix_link) or fix_link_type not in ["commit", "pr"]:
            return "unknown"

        if fix_link_type == "commit":
            files = self.get_commit_changed_files(best_fix_link)
            return self.classifier.classify_files(files or [])

        elif fix_link_type == "pr":
            files = self.get_pr_changed_files(best_fix_link)
            if files is None:
                return "unknown"
            return self.classifier.classify_files(files)

        return "unknown"


def process_dataset(input_file: str, output_file: str, analyzer: GitHubOriginAnalyzer):
    """Process a dataset and add the Origin column."""
    start = time.time()
    log.info("Processing %s...", Path(input_file).name)

    df = pd.read_csv(input_file)
    log.info("  Loaded %d rows", len(df))

    required = ["Best_Fix_Link", "Fix_Link_Type", "Num_Commits"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        log.error("  Missing columns %s", missing)
        return None

    origins = []
    api_calls_before = len(analyzer.commit_files_cache) + len(analyzer.pr_files_cache)

    for i, row in df.iterrows():
        origin = analyzer.determine_origin(
            row["Best_Fix_Link"], row["Fix_Link_Type"], row["Num_Commits"]
        )
        origins.append(origin)

        if (i + 1) % 100 == 0:
            log.info("    Processed %d/%d rows", i + 1, len(df))

        api_calls_after = len(analyzer.commit_files_cache) + len(
            analyzer.pr_files_cache
        )
        if api_calls_after > api_calls_before:
            time.sleep(0.1)
            api_calls_before = api_calls_after

    df["Origin"] = origins

    counts = df["Origin"].value_counts()
    log.info("  Origin distribution:")
    for k, v in counts.items():
        log.info("    %s: %d (%.1f%%)", k, v, v / len(df) * 100)

    df.to_csv(output_file, index=False)
    elapsed = time.time() - start
    log.info("  Saved to %s (%.2fs)", Path(output_file).name, elapsed)
    return {
        "file": input_file,
        "rows": len(df),
        "elapsed": elapsed,
        "origin_counts": counts.to_dict(),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Classify flaky test fix origins based on changed files."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path(__file__).parent / "output",
        help="Directory containing *-with-fixes.csv files (default: origin_of_flakiness/output/)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).parent / "output",
        help="Directory for *-origin.csv output (default: same as input)",
    )
    args = parser.parse_args()

    log.info("Determine Test Origin")

    if os.environ.get("GITHUB_TOKEN"):
        log.info("GitHub API token found")
    else:
        log.warning("No GITHUB_TOKEN — limited rate")

    analyzer = GitHubOriginAnalyzer()

    datasets = [
        ("pr-data-with-fixes.csv", "pr-data-origin.csv"),
        ("gr-data-with-fixes.csv", "gr-data-origin.csv"),
        ("py-data-with-fixes.csv", "py-data-origin.csv"),
    ]

    for src, dest in datasets:
        src_path = args.input_dir / src
        if not src_path.exists():
            log.warning("Skipping %s (not found)", src)
            continue
        process_dataset(str(src_path), str(args.output_dir / dest), analyzer)

    log.info("Complete. Cached: %d commits, %d PRs",
             len(analyzer.commit_files_cache), len(analyzer.pr_files_cache))


if __name__ == "__main__":
    main()
