#!/usr/bin/env python3
"""
Assign Final Origin

Takes the output of determine_test_origin.py (*-origin.csv with Heuristic_Origin)
and produces the final datasets (*-data-final.csv) by applying:
  1. Validation labels from the stratified sample (validation_set_final.csv)
  2. Manual review decisions for mixed-location fixes (manual_review_decisions.csv)

The Heuristic_Origin column reflects the automated file-based heuristic:
  - Test:    only test files changed in the fix
  - SUT:     only production files changed in the fix
  - manual:  both test and production files changed (needs manual review)
  - unknown: no file information available

The Final_Origin column reflects the ground-truth classification after human review.
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
)
log = logging.getLogger(__name__)

COLUMN_RENAMES = {
    "Best_Fix_Link": "Best_Evidence",
    "Fix_Link_Type": "Type_of_Best_Evidence",
    "Origin": "Heuristic_Origin",
}

DROP_COLUMNS = ["All_Fix_Links", "Num_Commits"]

VALIDATION_OVERRIDE_MAP = {
    "correct": None,  # keep Heuristic_Origin
    "should be: test": "Test",
    "should be: unknown": "unknown",
}


def load_validation_set(path: Path) -> dict:
    """Load the validation set and return a mapping: Best_Fix_Link -> Validation label."""
    vs = pd.read_csv(path)
    return dict(zip(vs["Best_Fix_Link"], vs["Validation"]))


def load_manual_decisions(path: Path) -> dict:
    """Load manual review decisions and return a mapping: Best_Evidence -> Final_Origin."""
    md = pd.read_csv(path)
    return dict(zip(md["Best_Evidence"], md["Final_Origin"]))


def assign_final_origin(
    df: pd.DataFrame,
    validation_map: dict,
    manual_map: dict,
) -> pd.DataFrame:
    """
    Assign Validation and Final_Origin columns to a dataset.

    Logic:
      - For all rows, look up Best_Evidence in validation_map:
        - If found, set Validation to that label
        - "correct" → Final_Origin = Heuristic_Origin
        - "should be: test" → Final_Origin = Test
        - "should be: unknown" → Final_Origin = unknown
      - For Heuristic_Origin == "manual", look up Best_Evidence in manual_map
        to get Final_Origin
      - For Heuristic_Origin == "unknown" (no validation), Final_Origin = unknown
      - Otherwise, Final_Origin = Heuristic_Origin
    """
    df = df.copy()

    validations = []
    final_origins = []

    for _, row in df.iterrows():
        evidence = row["Best_Evidence"]
        heuristic = row["Heuristic_Origin"]
        validation_label = validation_map.get(evidence)

        validations.append(validation_label if validation_label else "")

        if validation_label and validation_label in VALIDATION_OVERRIDE_MAP:
            override = VALIDATION_OVERRIDE_MAP[validation_label]
            if override is not None:
                final_origins.append(override)
            else:
                final_origins.append(heuristic)
        elif heuristic == "manual":
            manual_origin = manual_map.get(evidence, "unknown")
            final_origins.append(manual_origin)
        elif heuristic == "unknown":
            final_origins.append("unknown")
        else:
            final_origins.append(heuristic)

    df["Validation"] = validations
    df["Validation"] = df["Validation"].replace("", pd.NA)
    df["Final_Origin"] = final_origins
    return df


def process_dataset(
    input_file: Path,
    output_file: Path,
    validation_map: dict,
    manual_map: dict,
):
    """Process a single dataset: rename, drop, assign, save."""
    log.info("Processing %s", input_file.name)
    df = pd.read_csv(input_file)
    log.info("  Loaded %d rows", len(df))

    existing_renames = {k: v for k, v in COLUMN_RENAMES.items() if k in df.columns}
    df = df.rename(columns=existing_renames)

    existing_drops = [c for c in DROP_COLUMNS if c in df.columns]
    df = df.drop(columns=existing_drops)

    df = assign_final_origin(df, validation_map, manual_map)

    counts = df["Final_Origin"].value_counts()
    log.info("  Final_Origin distribution:")
    for origin, count in counts.items():
        log.info("    %s: %d (%.1f%%)", origin, count, count / len(df) * 100)

    df.to_csv(output_file, index=False)
    log.info("  Saved to %s", output_file.name)


def main():
    parser = argparse.ArgumentParser(
        description="Assign Final_Origin by applying validation and manual review."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path(__file__).parent / "output",
        help="Directory containing *-origin.csv files (default: origin_of_flakiness/output/)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).parent / "output",
        help="Directory for *-data-final.csv output (default: same as input)",
    )
    parser.add_argument(
        "--validation-set",
        type=Path,
        default=Path(__file__).parent / "output" / "validation_set_final.csv",
        help="Path to validation_set_final.csv",
    )
    parser.add_argument(
        "--manual-decisions",
        type=Path,
        default=Path(__file__).parent / "output" / "manual_review_decisions.csv",
        help="Path to manual_review_decisions.csv",
    )
    args = parser.parse_args()

    log.info("=" * 60)
    log.info("Assign Final Origin")
    log.info("=" * 60)

    if not args.validation_set.exists():
        log.error("Validation set not found: %s", args.validation_set)
        sys.exit(1)
    if not args.manual_decisions.exists():
        log.error("Manual decisions not found: %s", args.manual_decisions)
        sys.exit(1)

    validation_map = load_validation_set(args.validation_set)
    manual_map = load_manual_decisions(args.manual_decisions)
    log.info("Loaded %d validation labels, %d manual decisions", len(validation_map), len(manual_map))

    args.output_dir.mkdir(parents=True, exist_ok=True)

    datasets = [
        ("pr-data-origin.csv", "pr-data-final.csv"),
        ("gr-data-origin.csv", "gr-data-final.csv"),
        ("py-data-origin.csv", "py-data-final.csv"),
    ]

    for input_name, output_name in datasets:
        input_file = args.input_dir / input_name
        if not input_file.exists():
            log.warning("Skipping %s (not found)", input_name)
            continue
        process_dataset(input_file, args.output_dir / output_name, validation_map, manual_map)

    log.info("Done.")


if __name__ == "__main__":
    main()
