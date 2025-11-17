#!/usr/bin/env python3
"""
Extract Tests With Fix Evidence (Enhanced)

This script extracts all flaky tests that have a fix status and verifiable evidence,
preparing them for further origin analysis.

Enhanced features:
- Parses and categorizes link types (commit, PR, issue, bare SHA, branch)
- Extracts bare commit SHAs (40-char hex strings)
- Prioritizes best evidence for origin analysis
- Adds quality ratings

Output:
  - pr-data-with-fixes.csv
  - gr-data-with-fixes.csv  
  - py-data-with-fixes.csv

These files contain only tests that:
1. Have a fix status (DeveloperFixed, Accepted, InspiredAFix, FixedOrder)
2. Have evidence (GitHub link in PR Link or Notes, excluding idoft repo)
"""

import pandas as pd
import re
import sys
from pathlib import Path
from typing import Tuple, List, Optional

# Define fix statuses
FIX_STATUSES = ['DeveloperFixed', 'Accepted', 'InspiredAFix', 'FixedOrder']


class LinkClassifier:
    """Classify and prioritize GitHub links for fix evidence"""

    # Regex patterns for different link types
    COMMIT_URL_PATTERN = r'https://github\.com/([^/]+)/([^/]+)/commit/([a-f0-9]+)'
    PR_URL_PATTERN = r'https://github\.com/([^/]+)/([^/]+)/pull/(\d+)'
    ISSUE_URL_PATTERN = r'https://github\.com/([^/]+)/([^/]+)/issues/(\d+)'
    BRANCH_URL_PATTERN = r'https://github\.com/([^/]+)/([^/]+)/tree/([^\s;,]+)'
    BARE_SHA_PATTERN = r'\b([a-f0-9]{40})\b'

    @staticmethod
    def classify_link(link: str) -> str:
        """Classify a GitHub link into its type"""
        # Special case: /pull/{number}/commits/{sha} is a commit link, not a PR
        if '/pull/' in link and '/commits/' in link:
            return 'pr_commit'
        elif '/commit/' in link:
            return 'commit'
        elif '/pull/' in link:
            return 'pr'
        elif '/issues/' in link:
            return 'issue'
        elif '/tree/' in link:
            return 'branch'
        else:
            return 'unknown'

    @staticmethod
    def normalize_pr_commit_to_commit(link: str) -> str:
        """
        Convert /pull/{number}/commits/{sha} URLs to /commit/{sha} format.
        Example: .../pull/988/commits/abc123 -> .../commit/abc123
        """
        import re
        match = re.search(r'(https://github\.com/[^/]+/[^/]+)/pull/\d+/commits/([a-f0-9]+)', link)
        if match:
            base_url = match.group(1)
            commit_sha = match.group(2)
            return f"{base_url}/commit/{commit_sha}"
        return link

    @staticmethod
    def extract_all_links(pr_link: str, notes: str, project_url: str) -> List[dict]:
        """
        Extract and classify all GitHub links from PR Link and Notes.
        Returns list of dicts with 'url', 'type', 'source' keys.
        """
        links = []

        # From PR Link column
        if pr_link and 'github.com/' in pr_link and 'TestingResearchIllinois/idoft' not in pr_link:
            link_type = LinkClassifier.classify_link(pr_link)
            # Normalize PR commit URLs to direct commit URLs
            normalized_url = LinkClassifier.normalize_pr_commit_to_commit(pr_link) if link_type == 'pr_commit' else pr_link
            actual_type = 'commit' if link_type == 'pr_commit' else link_type
            links.append({
                'url': normalized_url,
                'type': actual_type,
                'source': 'pr_link_column'
            })

        # From Notes - full URLs
        if notes and 'github.com/' in notes:
            github_urls = re.findall(r'https://github\.com/[^\s;,]+', notes)
            for url in github_urls:
                if 'TestingResearchIllinois/idoft' not in url:
                    link_type = LinkClassifier.classify_link(url)
                    # Normalize PR commit URLs to direct commit URLs
                    normalized_url = LinkClassifier.normalize_pr_commit_to_commit(url) if link_type == 'pr_commit' else url
                    actual_type = 'commit' if link_type == 'pr_commit' else link_type
                    links.append({
                        'url': normalized_url,
                        'type': actual_type,
                        'source': 'notes'
                    })

        # From Notes - bare commit SHAs
        if notes:
            bare_shas = re.findall(LinkClassifier.BARE_SHA_PATTERN, notes)
            for sha in bare_shas:
                # Check if this SHA is already part of a URL we extracted
                if not any(sha in link['url'] for link in links):
                    # Construct full URL from project URL
                    if project_url and 'github.com' in project_url:
                        commit_url = f"{project_url}/commit/{sha}"
                        links.append({
                            'url': commit_url,
                            'type': 'bare_sha',
                            'source': 'notes_bare_sha'
                        })

        return links

    @staticmethod
    def prioritize_link(links: List[dict]) -> Tuple[Optional[str], str, str]:
        """
        Prioritize links and return the best one for origin analysis.
        Returns: (best_link_url, link_type, quality)

        Priority order:
        1. Commit links (high quality)
        2. Bare SHAs converted to commit URLs (high quality)
        3. PR links (medium quality)
        4. Issue links (low quality)
        5. Branch links (low quality)
        """
        if not links:
            return None, 'none', 'none'

        # Priority 1: Commit links from URLs
        commit_links = [l for l in links if l['type'] == 'commit']
        if commit_links:
            # Prefer commits from Notes over PR Link column (more specific)
            notes_commits = [l for l in commit_links if l['source'] == 'notes']
            if notes_commits:
                return notes_commits[0]['url'], 'commit', 'high'
            return commit_links[0]['url'], 'commit', 'high'

        # Priority 2: Bare SHAs
        bare_sha_links = [l for l in links if l['type'] == 'bare_sha']
        if bare_sha_links:
            return bare_sha_links[0]['url'], 'bare_sha', 'high'

        # Priority 3: PR links
        pr_links = [l for l in links if l['type'] == 'pr']
        if pr_links:
            # Prefer PR from PR Link column (primary source)
            column_prs = [l for l in pr_links if l['source'] == 'pr_link_column']
            if column_prs:
                return column_prs[0]['url'], 'pr', 'medium'
            return pr_links[0]['url'], 'pr', 'medium'

        # Priority 4: Issue links (need manual review or API)
        issue_links = [l for l in links if l['type'] == 'issue']
        if issue_links:
            return issue_links[0]['url'], 'issue', 'low'

        # Priority 5: Branch links (unstable)
        branch_links = [l for l in links if l['type'] == 'branch']
        if branch_links:
            return branch_links[0]['url'], 'branch', 'low'

        # Fallback: unknown type
        return links[0]['url'], 'unknown', 'low'


def has_fix_evidence(row) -> bool:
    """
    Returns True if a fixed test has evidence (GitHub link in PR Link or Notes).
    Excludes links to the idoft dataset repo itself.
    """
    pr_link = str(row['PR Link']).strip() if pd.notna(row['PR Link']) else ''
    has_pr = pr_link != '' and 'github.com/TestingResearchIllinois/idoft' not in pr_link
    
    notes = str(row['Notes']) if pd.notna(row['Notes']) else ''
    has_github_in_notes = ('github.com/' in notes and 
                          'github.com/TestingResearchIllinois/idoft' not in notes)
    
    # Also check for bare SHAs
    has_bare_sha = bool(re.search(r'\b[a-f0-9]{40}\b', notes)) if notes else False

    return has_pr or has_github_in_notes or has_bare_sha


def analyze_fix_evidence(row) -> dict:
    """
    Analyze a row and extract all fix evidence with classification.
    Returns dict with: Best_Fix_Link, Fix_Link_Type, All_Fix_Links, Evidence_Quality
    """
    pr_link = str(row['PR Link']).strip() if pd.notna(row['PR Link']) else ''
    notes = str(row['Notes']) if pd.notna(row['Notes']) else ''
    project_url = str(row['Project URL']).strip() if pd.notna(row['Project URL']) else ''

    # Extract and classify all links
    all_links = LinkClassifier.extract_all_links(pr_link, notes, project_url)

    # Get all URLs as semicolon-separated list
    all_urls = '; '.join([link['url'] for link in all_links]) if all_links else None

    # Prioritize and get best link
    best_link, link_type, quality = LinkClassifier.prioritize_link(all_links)

    return {
        'Best_Fix_Link': best_link,
        'Fix_Link_Type': link_type,
        'All_Fix_Links': all_urls,
        'Evidence_Quality': quality
    }


def extract_tests_with_fixes(df, dataset_name):
    """Extract tests that have fix evidence we can analyze"""
    
    print(f"\n{'='*60}")
    print(f"{dataset_name}")
    print(f"{'='*60}")
    
    # Filter by fix status
    fixed_tests = df[df['Status'].isin(FIX_STATUSES)].copy()
    print(f"Tests with fix status: {len(fixed_tests)}")
    
    # Apply unified evidence criteria
    has_evidence_mask = fixed_tests.apply(has_fix_evidence, axis=1)

    # Filter to only tests with evidence
    tests_with_evidence = fixed_tests[has_evidence_mask].copy()

    print(f"  With fix evidence: {len(tests_with_evidence)}")
    print(f"  Without evidence: {len(fixed_tests) - len(tests_with_evidence)}")
    
    # Analyze and classify evidence for each test
    print(f"  Analyzing evidence...")
    evidence_results = tests_with_evidence.apply(analyze_fix_evidence, axis=1, result_type='expand')

    # Add new columns to dataframe
    tests_with_evidence = pd.concat([tests_with_evidence, evidence_results], axis=1)

    # Statistics by link type
    print(f"\nEvidence breakdown by type:")
    link_type_counts = tests_with_evidence['Fix_Link_Type'].value_counts()
    for link_type, count in link_type_counts.items():
        print(f"  {link_type}: {count}")

    # Statistics by quality
    print(f"\nEvidence breakdown by quality:")
    quality_counts = tests_with_evidence['Evidence_Quality'].value_counts()
    for quality, count in quality_counts.items():
        print(f"  {quality}: {count}")

    return tests_with_evidence


def main():
    print("="*80)
    print("Extract Tests With Fix Evidence")
    print("="*80)
    
    # Check if we're in the right directory
    data_dir = Path('.')
    if not (data_dir / 'pr-data.csv').exists():
        print("\nError: Could not find pr-data.csv")
        print("Please run this script from the idoft directory containing the CSV files.")
        sys.exit(1)
    
    # Load datasets
    print("\nLoading datasets...")
    try:
        pr_data = pd.read_csv('pr-data.csv')
        gr_data = pd.read_csv('gr-data.csv')
        py_data = pd.read_csv('py-data.csv')
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
    
    print(f"  Java Maven (pr-data.csv): {len(pr_data)} tests")
    print(f"  Java Gradle (gr-data.csv): {len(gr_data)} tests")
    print(f"  Python (py-data.csv): {len(py_data)} tests")
    
    # Extract tests with fixes from each dataset
    pr_fixable = extract_tests_with_fixes(pr_data, 'Java Maven (pr-data.csv)')
    gr_fixable = extract_tests_with_fixes(gr_data, 'Java Gradle (gr-data.csv)')
    py_fixable = extract_tests_with_fixes(py_data, 'Python (py-data.csv)')
    
    total_with_fixes = len(pr_fixable) + len(gr_fixable) + len(py_fixable)
    print(f"\n{'='*80}")
    print(f"Total tests with analyzable fixes: {total_with_fixes}")
    print(f"{'='*80}")
    
    # Save the filtered datasets
    output_dir = Path('data_transformation/output')
    output_dir.mkdir(parents=True, exist_ok=True)
    
    pr_output = output_dir / 'pr-data-with-fixes.csv'
    gr_output = output_dir / 'gr-data-with-fixes.csv'
    py_output = output_dir / 'py-data-with-fixes.csv'
    
    pr_fixable.to_csv(pr_output, index=False)
    gr_fixable.to_csv(gr_output, index=False)
    py_fixable.to_csv(py_output, index=False)
    
    print(f"\nSaved filtered data to data_transformation/output/:")
    print(f"  - pr-data-with-fixes.csv ({len(pr_fixable)} tests)")
    print(f"  - gr-data-with-fixes.csv ({len(gr_fixable)} tests)")
    print(f"  - py-data-with-fixes.csv ({len(py_fixable)} tests)")
    
    # Show some examples
    print(f"\n{'='*80}")
    print("Example tests with fix evidence (first 5 from Java Maven):")
    print(f"{'='*80}")
    
    if len(pr_fixable) > 0:
        for idx, row in pr_fixable.head(5).iterrows():
            print(f"\nProject: {row['Project URL']}")
            print(f"Status: {row['Status']}")
            print(f"Best Fix Link: {row['Best_Fix_Link']}")
            print(f"Link Type: {row['Fix_Link_Type']}")
            print(f"Evidence Quality: {row['Evidence_Quality']}")
            if row['All_Fix_Links'] != row['Best_Fix_Link']:
                print(f"All Links: {row['All_Fix_Links'][:150]}{'...' if len(str(row['All_Fix_Links'])) > 150 else ''}")

    return 0


if __name__ == '__main__':
    sys.exit(main())

