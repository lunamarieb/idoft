#!/usr/bin/env python3
"""
Extract Tests With Fix Evidence

Filters flaky tests from IDoFT to those with verified fixes and extractable
GitHub evidence (commits, PRs). For each test, identifies the best fix link
and fetches PR commit counts via the GitHub API.

Pipeline position: Step 1 (reads root CSVs, outputs *-with-fixes.csv)

Inputs:
  - pr-data.csv, gr-data.csv, py-data.csv (IDoFT root CSVs)
Outputs:
  - origin_of_flakiness/output/pr-data-with-fixes.csv
  - origin_of_flakiness/output/gr-data-with-fixes.csv
  - origin_of_flakiness/output/py-data-with-fixes.csv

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
from typing import List, Optional, Tuple

import pandas as pd
from github import Auth, Github, RateLimitExceededException, UnknownObjectException

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger(__name__)

FIX_STATUSES = ["DeveloperFixed", "Accepted", "InspiredAFix", "FixedOrder"]


class GitHubManager:
    """Helper class to interact with GitHub API using PyGithub."""

    def __init__(self):
        github_token = os.environ.get("GITHUB_TOKEN")
        if github_token:
            auth = Auth.Token(github_token)
            self.g = Github(auth=auth)
        else:
            self.g = Github()
        self.pr_commit_cache = {}

    def get_pr_commit_count(self, pr_url: str) -> Optional[int]:
        """Fetch the number of commits in a PR. Uses caching to avoid redundant calls."""
        if pr_url in self.pr_commit_cache:
            return self.pr_commit_cache[pr_url]

        match = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", pr_url)
        if not match:
            return None

        org, repo_name, pr_number = match.groups()
        try:
            repo = self.g.get_repo(f"{org}/{repo_name}")
            pr = repo.get_pull(int(pr_number))
            commit_count = pr.commits
            self.pr_commit_cache[pr_url] = commit_count
            return commit_count
        except UnknownObjectException:
            log.warning("PR or Repo not found (404): %s", pr_url)
            self.pr_commit_cache[pr_url] = None
            return None
        except RateLimitExceededException:
            rate_limit = self.g.get_rate_limit().core
            reset_time = time.strftime(
                "%H:%M:%S", time.gmtime(rate_limit.reset.timestamp)
            )
            log.warning("Rate limit exceeded. Resets at %s.", reset_time)
            return None
        except Exception as e:
            log.warning("Exception fetching PR commits for %s: %s", pr_url, e)
            self.pr_commit_cache[pr_url] = None
            return None


class LinkClassifier:
    COMMIT_URL_PATTERN = r"https://github\.com/([^/]+)/([^/]+)/commit/([a-f0-9]+)"
    PR_URL_PATTERN = r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)"
    ISSUE_URL_PATTERN = r"https://github\.com/([^/]+)/([^/]+)/issues/(\d+)"
    BRANCH_URL_PATTERN = r"https://github\.com/([^/]+)/([^/]+)/tree/([^\s;,]+)"
    BARE_SHA_PATTERN = r"\b([a-f0-9]{40})\b"

    @staticmethod
    def classify_link(link: str) -> str:
        if "/pull/" in link and "/commits/" in link:
            return "pr_commit"
        elif "/commit/" in link:
            return "commit"
        elif "/pull/" in link:
            return "pr"
        elif "/issues/" in link:
            return "issue"
        elif "/tree/" in link:
            return "branch"
        else:
            return "unknown"

    @staticmethod
    def normalize_pr_commit_to_commit(link: str) -> str:
        match = re.search(
            r"(https://github\.com/[^/]+/[^/]+)/pull/\d+/commits/([a-f0-9]+)", link
        )
        if match:
            return f"{match.group(1)}/commit/{match.group(2)}"
        return link

    @staticmethod
    def extract_all_links(pr_link: str, notes: str, project_url: str) -> List[dict]:
        links = []

        if (
            pr_link
            and "github.com/" in pr_link
            and "TestingResearchIllinois/idoft" not in pr_link
        ):
            link_type = LinkClassifier.classify_link(pr_link)
            normalized_url = (
                LinkClassifier.normalize_pr_commit_to_commit(pr_link)
                if link_type == "pr_commit"
                else pr_link
            )
            actual_type = "commit" if link_type == "pr_commit" else link_type
            links.append(
                {"url": normalized_url, "type": actual_type, "source": "pr_link_column"}
            )

        if notes and "github.com/" in notes:
            github_urls = re.findall(r"https://github\.com/[^\s;,]+", notes)
            for url in github_urls:
                if "TestingResearchIllinois/idoft" not in url:
                    link_type = LinkClassifier.classify_link(url)
                    normalized_url = (
                        LinkClassifier.normalize_pr_commit_to_commit(url)
                        if link_type == "pr_commit"
                        else url
                    )
                    actual_type = "commit" if link_type == "pr_commit" else link_type
                    links.append(
                        {"url": normalized_url, "type": actual_type, "source": "notes"}
                    )

        if notes:
            bare_shas = re.findall(LinkClassifier.BARE_SHA_PATTERN, notes)
            for sha in bare_shas:
                if not any(sha in link["url"] for link in links):
                    if project_url and "github.com" in project_url:
                        commit_url = f"{project_url}/commit/{sha}"
                        links.append(
                            {
                                "url": commit_url,
                                "type": "bare_sha",
                                "source": "notes_bare_sha",
                            }
                        )

        return links

    @staticmethod
    def prioritize_link(links: List[dict]) -> Tuple[Optional[str], str]:
        if not links:
            return None, "none"

        commit_links = [link for link in links if link["type"] == "commit"]
        if commit_links:
            notes_commits = [link for link in commit_links if link["source"] == "notes"]
            if notes_commits:
                return notes_commits[0]["url"], "commit"
            return commit_links[0]["url"], "commit"

        bare_sha_links = [link for link in links if link["type"] == "bare_sha"]
        if bare_sha_links:
            return bare_sha_links[0]["url"], "bare_sha"

        pr_links = [link for link in links if link["type"] == "pr"]
        if pr_links:
            column_prs = [
                link for link in pr_links if link["source"] == "pr_link_column"
            ]
            if column_prs:
                return column_prs[0]["url"], "pr"
            return pr_links[0]["url"], "pr"

        issue_links = [link for link in links if link["type"] == "issue"]
        if issue_links:
            return issue_links[0]["url"], "issue"

        branch_links = [link for link in links if link["type"] == "branch"]
        if branch_links:
            return branch_links[0]["url"], "branch"

        return links[0]["url"], "unknown"


def has_fix_evidence(row) -> bool:
    pr_link = str(row["PR Link"]).strip() if pd.notna(row["PR Link"]) else ""
    has_pr = pr_link != "" and "github.com/TestingResearchIllinois/idoft" not in pr_link

    notes = str(row["Notes"]) if pd.notna(row["Notes"]) else ""
    has_github_in_notes = (
        "github.com/" in notes
        and "github.com/TestingResearchIllinois/idoft" not in notes
    )
    has_bare_sha = bool(re.search(r"\b[a-f0-9]{40}\b", notes)) if notes else False

    return has_pr or has_github_in_notes or has_bare_sha


def analyze_fix_evidence(row, github_manager: GitHubManager) -> dict:
    """Analyze a row and extract fix evidence with classification."""
    pr_link = str(row["PR Link"]).strip() if pd.notna(row["PR Link"]) else ""
    notes = str(row["Notes"]) if pd.notna(row["Notes"]) else ""
    project_url = (
        str(row["Project URL"]).strip() if pd.notna(row["Project URL"]) else ""
    )

    all_links = LinkClassifier.extract_all_links(pr_link, notes, project_url)
    best_link, link_type = LinkClassifier.prioritize_link(all_links)

    num_commits = None
    if link_type in ["commit", "bare_sha"]:
        num_commits = 1
    elif link_type == "pr" and best_link:
        num_commits = github_manager.get_pr_commit_count(best_link)

    return {
        "Best_Fix_Link": best_link,
        "Fix_Link_Type": link_type,
        "Num_Commits": num_commits,
    }


def extract_tests_with_fixes(df, dataset_name, github_manager: GitHubManager):
    """Extract tests that have fix evidence we can analyze."""
    dataset_start = time.time()

    log.info("%s", dataset_name)

    fixed_tests = df[df["Status"].isin(FIX_STATUSES)].copy()
    log.info("  Tests with fix status: %d", len(fixed_tests))

    has_evidence_mask = fixed_tests.apply(has_fix_evidence, axis=1)
    tests_with_evidence = fixed_tests[has_evidence_mask].copy()

    log.info("  With fix evidence: %d", len(tests_with_evidence))
    log.info("  Without evidence: %d", len(fixed_tests) - len(tests_with_evidence))

    log.info("  Analyzing evidence and fetching commit counts...")

    results = []
    cache_size_before = len(github_manager.pr_commit_cache)

    for _, row in tests_with_evidence.iterrows():
        result = analyze_fix_evidence(row, github_manager)
        results.append(result)

        if result["Fix_Link_Type"] == "pr":
            cache_size_after = len(github_manager.pr_commit_cache)
            if cache_size_after > cache_size_before:
                cache_size_before = cache_size_after
                time.sleep(0.1)

    evidence_results = pd.DataFrame(results)
    tests_with_evidence = pd.concat(
        [tests_with_evidence.reset_index(drop=True), evidence_results], axis=1
    )

    link_type_counts = tests_with_evidence["Fix_Link_Type"].value_counts()
    log.info("  Evidence breakdown: %s", dict(link_type_counts))

    elapsed = time.time() - dataset_start
    log.info("  Time: %.2fs", elapsed)

    return tests_with_evidence


def main():
    parser = argparse.ArgumentParser(
        description="Extract flaky tests with fix evidence from IDoFT datasets."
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
        help="Output directory for *-with-fixes.csv files",
    )
    args = parser.parse_args()

    log.info("Extract Tests With Fix Evidence")

    if os.environ.get("GITHUB_TOKEN"):
        log.info("GitHub API token found")
    else:
        log.warning("No GITHUB_TOKEN — using unauthenticated access (lower rate limit)")

    github_manager = GitHubManager()

    if not (args.data_dir / "pr-data.csv").exists():
        log.error("Could not find pr-data.csv in %s", args.data_dir)
        sys.exit(1)

    pr_data = pd.read_csv(args.data_dir / "pr-data.csv")
    gr_data = pd.read_csv(args.data_dir / "gr-data.csv")
    py_data = pd.read_csv(args.data_dir / "py-data.csv")

    log.info("Loaded: pr=%d, gr=%d, py=%d", len(pr_data), len(gr_data), len(py_data))

    pr_fixable = extract_tests_with_fixes(pr_data, "Java Maven (pr-data)", github_manager)
    gr_fixable = extract_tests_with_fixes(gr_data, "Java Gradle (gr-data)", github_manager)
    py_fixable = extract_tests_with_fixes(py_data, "Python (py-data)", github_manager)

    total = len(pr_fixable) + len(gr_fixable) + len(py_fixable)
    log.info("Total tests with analyzable fixes: %d", total)

    args.output_dir.mkdir(parents=True, exist_ok=True)

    pr_fixable.to_csv(args.output_dir / "pr-data-with-fixes.csv", index=False)
    gr_fixable.to_csv(args.output_dir / "gr-data-with-fixes.csv", index=False)
    py_fixable.to_csv(args.output_dir / "py-data-with-fixes.csv", index=False)

    log.info("Saved to %s/", args.output_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
