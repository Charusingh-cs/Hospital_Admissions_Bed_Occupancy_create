"""Single-command entry point to run the entire hospital analytics Python pipeline."""

from __future__ import annotations

from pathlib import Path
import sys

# Ensure python/ directory is on sys.path when executed from project root
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_dataset import main as generate_raw_data
from clean_and_preprocess import main as clean_and_analyze
from generate_oracle_inserts import main as build_oracle_inserts


def main() -> None:
    print("[1/3] Generating realistic raw hospital admissions dataset...")
    generate_raw_data()

    print("\n[2/3] Cleaning data, running quality checks, and calculating KPIs...")
    clean_and_analyze()

    print("\n[3/3] Generating Oracle SQL insert_data.sql...")
    build_oracle_inserts()

    print("\nPipeline finished successfully.")


if __name__ == "__main__":
    main()
