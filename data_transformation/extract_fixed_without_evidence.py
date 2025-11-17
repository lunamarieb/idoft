#!/usr/bin/env python3
"""
Extract Fixed Tests Without Evidence

This script identifies all flaky tests that have a "fixed" status
(DeveloperFixed, Accepted, InspiredAFix, FixedOrder) but lack
verifiable evidence (no GitHub links in PR Link or Notes columns).

Output: fixed-without-evidence.csv
"""

import pandas as pd
import sys

# Define fix statuses
FIX_STATUSES = ['DeveloperFixed', 'Accepted', 'InspiredAFix', 'FixedOrder']

def has_fix_evidence(row):
    """
    Returns True if a fixed test has evidence (GitHub link in PR Link or Notes).
    Excludes links to the idoft dataset repo itself.
    """
    # Check PR Link column
    pr_link = str(row['PR Link']).strip() if pd.notna(row['PR Link']) else ''
    has_pr = pr_link != '' and 'github.com/TestingResearchIllinois/idoft' not in pr_link
    
    # Check Notes for any GitHub link (excluding idoft repo)
    notes = str(row['Notes']) if pd.notna(row['Notes']) else ''
    has_github_in_notes = ('github.com/' in notes and 
                          'github.com/TestingResearchIllinois/idoft' not in notes)
    
    return has_pr or has_github_in_notes


def main():
    print("="*80)
    print("Extracting Fixed Tests Without Evidence")
    print("="*80)
    
    # Load datasets
    print("\nLoading datasets...")
    try:
        pr_data = pd.read_csv('pr-data.csv')
        gr_data = pd.read_csv('gr-data.csv')
        py_data = pd.read_csv('py-data.csv')
    except FileNotFoundError as e:
        print(f"Error: Could not find data file: {e}")
        print("Please run this script from the directory containing the CSV files.")
        sys.exit(1)
    
    # Add dataset identifier
    pr_data['Dataset'] = 'Java-Maven'
    gr_data['Dataset'] = 'Java-Gradle'
    py_data['Dataset'] = 'Python'
    
    print(f"  Java Maven (pr-data.csv): {len(pr_data)} tests")
    print(f"  Java Gradle (gr-data.csv): {len(gr_data)} tests")
    print(f"  Python (py-data.csv): {len(py_data)} tests")
    
    # Combine datasets
    all_data = pd.concat([pr_data, gr_data, py_data], ignore_index=True)
    print(f"\nTotal tests: {len(all_data)}")
    
    # Filter to fixed tests only
    fixed_tests = all_data[all_data['Status'].isin(FIX_STATUSES)].copy()
    print(f"Fixed tests (any fix status): {len(fixed_tests)}")
    
    # Check for evidence
    fixed_tests['Has_Evidence'] = fixed_tests.apply(has_fix_evidence, axis=1)
    
    # Filter to tests WITHOUT evidence
    without_evidence = fixed_tests[~fixed_tests['Has_Evidence']].copy()
    
    print(f"\n{'='*80}")
    print("RESULTS")
    print(f"{'='*80}")
    print(f"Fixed tests WITH evidence: {fixed_tests['Has_Evidence'].sum()}")
    print(f"Fixed tests WITHOUT evidence: {len(without_evidence)}")
    print(f"Percentage without evidence: {(len(without_evidence)/len(fixed_tests)*100):.2f}%")
    
    # Breakdown by dataset
    print(f"\nBreakdown by dataset:")
    for dataset in ['Java-Maven', 'Java-Gradle', 'Python']:
        dataset_without = without_evidence[without_evidence['Dataset'] == dataset]
        dataset_fixed = fixed_tests[fixed_tests['Dataset'] == dataset]
        print(f"  {dataset:15}: {len(dataset_without):4} / {len(dataset_fixed):4} ({(len(dataset_without)/len(dataset_fixed)*100 if len(dataset_fixed) > 0 else 0):.1f}%)")
    
    # Breakdown by status
    print(f"\nBreakdown by status:")
    for status in FIX_STATUSES:
        status_without = without_evidence[without_evidence['Status'] == status]
        status_fixed = fixed_tests[fixed_tests['Status'] == status]
        print(f"  {status:15}: {len(status_without):4} / {len(status_fixed):4} ({(len(status_without)/len(status_fixed)*100 if len(status_fixed) > 0 else 0):.1f}%)")
    
    # Save to CSV
    output_file = 'fixed-without-evidence.csv'
    
    # Select relevant columns for output
    output_columns = [
        'Dataset',
        'Project URL',
        'SHA Detected',
        'Status',
        'PR Link',
        'Notes'
    ]
    
    # Add test name column (different names for Java vs Python)
    if 'Fully-Qualified Test Name (packageName.ClassName.methodName)' in without_evidence.columns:
        without_evidence['Test Name'] = without_evidence.get(
            'Fully-Qualified Test Name (packageName.ClassName.methodName)',
            without_evidence.get('Pytest Test Name (PathToFile::TestClass::TestMethod or PathToFile::TestMethod)', '')
        )
    else:
        without_evidence['Test Name'] = without_evidence.get(
            'Pytest Test Name (PathToFile::TestClass::TestMethod or PathToFile::TestMethod)', ''
        )
    
    output_columns.insert(3, 'Test Name')
    
    # Ensure all columns exist
    available_columns = [col for col in output_columns if col in without_evidence.columns]
    
    without_evidence[available_columns].to_csv(output_file, index=False)
    
    print(f"\n{'='*80}")
    print(f"Saved {len(without_evidence)} tests to: {output_file}")
    print(f"{'='*80}")
    
    # Show some examples
    print(f"\nFirst 5 examples:")
    print("-"*80)
    for idx, row in without_evidence.head(5).iterrows():
        print(f"\nDataset: {row['Dataset']}")
        print(f"Status: {row['Status']}")
        print(f"Project: {row['Project URL']}")

        # Handle PR Link
        pr_val = row.get('PR Link')
        pr_link = str(pr_val) if pd.notna(pr_val) else 'N/A'
        print(f"PR Link: {pr_link}")

        # Handle Notes
        notes_val = row.get('Notes')
        notes = str(notes_val) if pd.notna(notes_val) else 'N/A'
        print(f"Notes: {notes[:100]}{'...' if len(notes) > 100 else ''}")

    return 0


if __name__ == '__main__':
    sys.exit(main())

