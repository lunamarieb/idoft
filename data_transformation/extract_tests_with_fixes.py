#!/usr/bin/env python3
"""
Extract Tests With Fix Evidence (Enhanced with PyGithub)

... (Dokumentation bleibt unverändert) ...
"""

import pandas as pd
import re
import sys
import os
import time

# PyGithub import
from github import Github, Auth, UnknownObjectException, RateLimitExceededException
from pathlib import Path
from typing import Tuple, List, Optional

# Define fix statuses
FIX_STATUSES = ["DeveloperFixed", "Accepted", "InspiredAFix", "FixedOrder"]


class GitHubManager:
    """Helper class to interact with GitHub API using PyGithub"""

    def __init__(self):
        # PyGithub initializes with the token from the environment variable GITHUB_TOKEN
        # If no token is provided, PyGithub uses unauthenticated access (lower rate limit)
        github_token = os.environ.get("GITHUB_TOKEN")
        if github_token:
            auth = Auth.Token(github_token)
            self.g = Github(auth=auth)
        else:
            self.g = Github()
        # Cache for PR commit counts to avoid redundant API calls
        self.pr_commit_cache = {}

    def get_pr_commit_count(self, pr_url: str) -> Optional[int]:
        """
        Fetch the number of commits in a PR from GitHub API using PyGithub.
        Uses caching to avoid redundant API calls for the same PR.
        Returns None if API call fails or rate limit is exceeded.
        """
        # Check cache first
        if pr_url in self.pr_commit_cache:
            return self.pr_commit_cache[pr_url]

        # Parse PR URL: https://github.com/org/repo/pull/123
        match = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", pr_url)
        if not match:
            # print(f"  Debug: Could not parse PR URL: {pr_url}")
            return None

        org, repo_name, pr_number = match.groups()
        full_repo_name = f"{org}/{repo_name}"

        try:
            repo = self.g.get_repo(full_repo_name)
            pr = repo.get_pull(int(pr_number))

            # The 'commits' attribute of the PullRequest object holds the count
            commit_count = pr.commits

            # Cache the result
            self.pr_commit_cache[pr_url] = commit_count
            return commit_count

        except UnknownObjectException:
            print(f"  Warning: PR or Repo not found (404): {pr_url}")
            # Cache None to avoid retrying failed requests
            self.pr_commit_cache[pr_url] = None
            return None
        except RateLimitExceededException:
            # Note: PyGithub often handles simple rate limit resets internally,
            # but for safety, we log this and return None.
            rate_limit = self.g.get_rate_limit().core
            reset_time = time.strftime(
                "%H:%M:%S", time.gmtime(rate_limit.reset.timestamp)
            )
            print(f"  Warning: PyGithub Rate limit exceeded. Resets at {reset_time}.")
            # Don't cache rate limit errors as they may succeed later
            return None
        except Exception as e:
            print(f"  Warning: Exception fetching PR commits for {pr_url}: {e}")
            # Cache None to avoid retrying failed requests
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
        # Special case: /pull/{number}/commits/{sha} is a commit link, not a PR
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
        import re

        match = re.search(
            r"(https://github\.com/[^/]+/[^/]+)/pull/\d+/commits/([a-f0-9]+)", link
        )
        if match:
            base_url = match.group(1)
            commit_sha = match.group(2)
            return f"{base_url}/commit/{commit_sha}"
        return link

    @staticmethod
    def extract_all_links(pr_link: str, notes: str, project_url: str) -> List[dict]:
        links = []

        # From PR Link column
        if (
            pr_link
            and "github.com/" in pr_link
            and "TestingResearchIllinois/idoft" not in pr_link
        ):
            link_type = LinkClassifier.classify_link(pr_link)
            # Normalize PR commit URLs to direct commit URLs
            normalized_url = (
                LinkClassifier.normalize_pr_commit_to_commit(pr_link)
                if link_type == "pr_commit"
                else pr_link
            )
            actual_type = "commit" if link_type == "pr_commit" else link_type
            links.append(
                {"url": normalized_url, "type": actual_type, "source": "pr_link_column"}
            )

        # From Notes - full URLs
        if notes and "github.com/" in notes:
            github_urls = re.findall(r"https://github\.com/[^\s;,]+", notes)
            for url in github_urls:
                if "TestingResearchIllinois/idoft" not in url:
                    link_type = LinkClassifier.classify_link(url)
                    # Normalize PR commit URLs to direct commit URLs
                    normalized_url = (
                        LinkClassifier.normalize_pr_commit_to_commit(url)
                        if link_type == "pr_commit"
                        else url
                    )
                    actual_type = "commit" if link_type == "pr_commit" else link_type
                    links.append(
                        {"url": normalized_url, "type": actual_type, "source": "notes"}
                    )

        # From Notes - bare commit SHAs
        if notes:
            bare_shas = re.findall(LinkClassifier.BARE_SHA_PATTERN, notes)
            for sha in bare_shas:
                # Check if this SHA is already part of a URL we extracted
                if not any(sha in link["url"] for link in links):
                    # Construct full URL from project URL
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

        # Priority 1: Commit links from URLs
        commit_links = [link for link in links if link["type"] == "commit"]
        if commit_links:
            # Prefer commits from Notes over PR Link column (more specific)
            notes_commits = [link for link in commit_links if link["source"] == "notes"]
            if notes_commits:
                return notes_commits[0]["url"], "commit"
            return commit_links[0]["url"], "commit"

        # Priority 2: Bare SHAs
        bare_sha_links = [link for link in links if link["type"] == "bare_sha"]
        if bare_sha_links:
            return bare_sha_links[0]["url"], "bare_sha"

        # Priority 3: PR links
        pr_links = [link for link in links if link["type"] == "pr"]
        if pr_links:
            # Prefer PR from PR Link column (primary source)
            column_prs = [
                link for link in pr_links if link["source"] == "pr_link_column"
            ]
            if column_prs:
                return column_prs[0]["url"], "pr"
            return pr_links[0]["url"], "pr"

        # Priority 4: Issue links (need manual review or API)
        issue_links = [link for link in links if link["type"] == "issue"]
        if issue_links:
            return issue_links[0]["url"], "issue"

        # Priority 5: Branch links (unstable)
        branch_links = [link for link in links if link["type"] == "branch"]
        if branch_links:
            return branch_links[0]["url"], "branch"

        # Fallback: unknown type
        return links[0]["url"], "unknown"


def has_fix_evidence(row) -> bool:
    pr_link = str(row["PR Link"]).strip() if pd.notna(row["PR Link"]) else ""
    has_pr = pr_link != "" and "github.com/TestingResearchIllinois/idoft" not in pr_link

    notes = str(row["Notes"]) if pd.notna(row["Notes"]) else ""
    has_github_in_notes = (
        "github.com/" in notes
        and "github.com/TestingResearchIllinois/idoft" not in notes
    )

    # Also check for bare SHAs
    has_bare_sha = bool(re.search(r"\b[a-f0-9]{40}\b", notes)) if notes else False

    return has_pr or has_github_in_notes or has_bare_sha


def analyze_fix_evidence(row, github_manager: GitHubManager) -> dict:
    """
    Analyze a row and extract all fix evidence with classification.
    Returns dict with: Best_Fix_Link, Fix_Link_Type, All_Fix_Links, Num_Commits
    """
    pr_link = str(row["PR Link"]).strip() if pd.notna(row["PR Link"]) else ""
    notes = str(row["Notes"]) if pd.notna(row["Notes"]) else ""
    project_url = (
        str(row["Project URL"]).strip() if pd.notna(row["Project URL"]) else ""
    )

    # Extract and classify all links
    all_links = LinkClassifier.extract_all_links(pr_link, notes, project_url)

    # Get all URLs as semicolon-separated list
    all_urls = "; ".join([link["url"] for link in all_links]) if all_links else None

    # Prioritize and get best link
    best_link, link_type = LinkClassifier.prioritize_link(all_links)

    # Determine number of commits
    num_commits = None
    if link_type in ["commit", "bare_sha"]:
        # Direct commit link = 1 commit
        num_commits = 1
    elif link_type == "pr" and best_link:
        # Fetch number of commits from GitHub API using PyGithub
        num_commits = github_manager.get_pr_commit_count(best_link)

    return {
        "Best_Fix_Link": best_link,
        "Fix_Link_Type": link_type,
        "All_Fix_Links": all_urls,
        "Num_Commits": num_commits,
    }


def extract_tests_with_fixes(df, dataset_name, github_manager: GitHubManager):
    """Extract tests that have fix evidence we can analyze"""
    import time

    dataset_start_time = time.time()

    print(f"\n{'=' * 60}")
    print(f"{dataset_name}")
    print(f"{'=' * 60}")

    # Filter by fix status
    fixed_tests = df[df["Status"].isin(FIX_STATUSES)].copy()
    print(f"Tests with fix status: {len(fixed_tests)}")

    # Apply unified evidence criteria
    has_evidence_mask = fixed_tests.apply(has_fix_evidence, axis=1)

    # Filter to only tests with evidence
    tests_with_evidence = fixed_tests[has_evidence_mask].copy()

    print(f"  With fix evidence: {len(tests_with_evidence)}")
    print(f"  Without evidence: {len(fixed_tests) - len(tests_with_evidence)}")

    # Analyze and classify evidence for each test
    print("  Analyzing evidence and fetching commit counts...")

    results = []
    actual_api_calls = 0
    pr_links_processed = 0
    cache_size_before = len(github_manager.pr_commit_cache)

    for _, row in tests_with_evidence.iterrows():
        result = analyze_fix_evidence(row, github_manager)
        results.append(result)

        # Track PR links that need commit counts
        if result["Fix_Link_Type"] == "pr":
            pr_links_processed += 1
            # Check if this was a new API call (cache grew)
            cache_size_after = len(github_manager.pr_commit_cache)
            if cache_size_after > cache_size_before:
                actual_api_calls += 1
                cache_size_before = cache_size_after
                # Delay only after actual API calls
                time.sleep(0.1)

    # convert the results to a DataFrame and link them
    evidence_results = pd.DataFrame(results)
    tests_with_evidence = pd.concat(
        [tests_with_evidence.reset_index(drop=True), evidence_results], axis=1
    )

    # Cache performance statistics
    if pr_links_processed > 0:
        cache_hits = pr_links_processed - actual_api_calls
        cache_hit_rate = (cache_hits / pr_links_processed) * 100
        print("\n  Cache Performance:")
        print(f"    PR links processed: {pr_links_processed}")
        print(f"    Actual API calls: {actual_api_calls}")
        print(f"    Cache hits: {cache_hits}")
        print(f"    Cache hit rate: {cache_hit_rate:.1f}%")

    # Statistics by link type
    print("\nEvidence breakdown by type:")
    link_type_counts = tests_with_evidence["Fix_Link_Type"].value_counts()
    for link_type, count in link_type_counts.items():
        print(f"  {link_type}: {count}")

    # Statistics by commit count
    print("\nCommit count statistics:")
    print(f"  Mean commits per fix: {tests_with_evidence['Num_Commits'].mean():.2f}")
    print(
        f"  Median commits per fix: {tests_with_evidence['Num_Commits'].median():.0f}"
    )
    print(f"  Max commits in a fix: {tests_with_evidence['Num_Commits'].max():.0f}")
    print(
        f"  Tests with commit count data: {tests_with_evidence['Num_Commits'].notna().sum()}"
    )

    dataset_elapsed = time.time() - dataset_start_time
    print(
        f"\n⏱️  Time taken: {dataset_elapsed:.2f} seconds ({dataset_elapsed / 60:.2f} minutes)"
    )

    return tests_with_evidence


def main():
    import time

    start_time = time.time()

    print("=" * 80)
    print("Extract Tests With Fix Evidence (Using PyGithub)")
    print("=" * 80)

    # Check for GitHub token
    github_token = os.environ.get("GITHUB_TOKEN")
    if github_token:
        print("\n✓ GitHub API token found - using PyGithub for robust PR commit counts")
    else:
        print(
            "\n⚠ No GITHUB_TOKEN found - PyGithub will use unauthenticated access (lower rate limit)"
        )
        print("  Set GITHUB_TOKEN environment variable for better API access")

    # Initialize GitHub Manager (using PyGithub)
    github_manager = GitHubManager()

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

    print(f"  Java Maven (pr-data.csv): {len(pr_data)} tests")
    print(f"  Java Gradle (gr-data.csv): {len(gr_data)} tests")
    print(f"  Python (py-data.csv): {len(py_data)} tests")

    # Extract tests with fixes from each dataset
    pr_fixable = extract_tests_with_fixes(
        pr_data, "Java Maven (pr-data.csv)", github_manager
    )
    gr_fixable = extract_tests_with_fixes(
        gr_data, "Java Gradle (gr-data.csv)", github_manager
    )
    py_fixable = extract_tests_with_fixes(
        py_data, "Python (py-data.csv)", github_manager
    )

    total_with_fixes = len(pr_fixable) + len(gr_fixable) + len(py_fixable)
    print(f"\n{'=' * 80}")
    print(f"Total tests with analyzable fixes: {total_with_fixes}")
    print(f"{'=' * 80}")

    # Overall cache statistics
    total_unique_prs = len(github_manager.pr_commit_cache)
    print("\nOverall GitHub API Cache Statistics:")
    print(f"  Total unique PR URLs cached: {total_unique_prs}")
    if total_unique_prs > 0:
        successful_fetches = sum(
            1 for v in github_manager.pr_commit_cache.values() if v is not None
        )
        failed_fetches = total_unique_prs - successful_fetches
        print(f"  Successful fetches: {successful_fetches}")
        print(f"  Failed/404 fetches: {failed_fetches}")
        print(
            "  This cache reduced API calls by reusing results for duplicate PR links!"
        )

    # Save the filtered datasets
    output_dir = Path("data_transformation/output")
    output_dir.mkdir(parents=True, exist_ok=True)

    pr_output = output_dir / "pr-data-with-fixes.csv"
    gr_output = output_dir / "gr-data-with-fixes.csv"
    py_output = output_dir / "py-data-with-fixes.csv"

    pr_fixable.to_csv(pr_output, index=False)
    gr_fixable.to_csv(gr_output, index=False)
    py_fixable.to_csv(py_output, index=False)

    print("\nSaved filtered data to data_transformation/output/:")
    print(f"  - pr-data-with-fixes.csv ({len(pr_fixable)} tests)")
    print(f"  - gr-data-with-fixes.csv ({len(gr_fixable)} tests)")
    print(f"  - py-data-with-fixes.csv ({len(py_fixable)} tests)")

    # Show some examples
    print(f"\n{'=' * 80}")
    print("Example tests with fix evidence (first 5 from Java Maven):")
    print(f"{'=' * 80}")

    if len(pr_fixable) > 0:
        for idx, row in pr_fixable.head(5).iterrows():
            print(f"\nProject: {row['Project URL']}")
            print(f"Status: {row['Status']}")
            print(f"Best Fix Link: {row['Best_Fix_Link']}")
            print(f"Link Type: {row['Fix_Link_Type']}")
            print(f"Num Commits: {row['Num_Commits']}")
            if row["All_Fix_Links"] != row["Best_Fix_Link"]:
                print(
                    f"All Links: {row['All_Fix_Links'][:150]}{'...' if len(str(row['All_Fix_Links'])) > 150 else ''}"
                )

    # Print total execution time
    total_elapsed = time.time() - start_time
    print(f"\n{'=' * 80}")
    print(
        f"⏱️  TOTAL EXECUTION TIME: {total_elapsed:.2f} seconds ({total_elapsed / 60:.2f} minutes)"
    )
    print(f"{'=' * 80}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
