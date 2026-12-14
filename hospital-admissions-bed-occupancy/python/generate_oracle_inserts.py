"""Generate Oracle SQL insert_data.sql directly from cleaned CSV outputs.

Keeping SQL inserts synchronized with the Python-cleaned CSVs ensures that
Oracle SQL queries and Power BI dashboards report identical numbers.
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd


def _sql_str(val: object) -> str:
    """Format a Python value as an Oracle SQL single-quoted string or NULL."""
    if pd.isna(val) or str(val).strip() == "":
        return "NULL"
    escaped = str(val).replace("'", "''")
    return f"'{escaped}'"


def _sql_date(val: object) -> str:
    """Format an ISO YYYY-MM-DD string as Oracle TO_DATE(...) or NULL."""
    if pd.isna(val) or str(val).strip() == "":
        return "NULL"
    return f"TO_DATE('{str(val).strip()}', 'YYYY-MM-DD')"


def _sql_num(val: object, is_int: bool = False) -> str:
    """Format a numeric value as SQL literal or NULL."""
    if pd.isna(val) or str(val).strip() == "":
        return "NULL"
    return str(int(float(val))) if is_int else str(round(float(val), 2))


def generate_insert_sql(project_root: Path | None = None) -> Path:
    """Read processed CSV files and write oracle_sql/insert_data.sql."""
    if project_root is None:
        project_root = Path(__file__).resolve().parent.parent

    processed_dir = project_root / "data" / "processed"
    sql_dir = project_root / "oracle_sql"
    sql_dir.mkdir(parents=True, exist_ok=True)

    beds_df = pd.read_csv(processed_dir / "hospital_beds_cleaned.csv")
    adm_df = pd.read_csv(processed_dir / "hospital_admissions_cleaned.csv", dtype=str, keep_default_na=False)
    daily_df = pd.read_csv(processed_dir / "daily_bed_occupancy.csv")

    dept_summary = (
        beds_df.groupby("department")
        .agg(total_beds=("bed_id", "nunique"))
        .reset_index()
        .sort_values("department")
    )

    lines: list[str] = [
        "-- =============================================================================",
        "-- Hospital Admissions and Bed Occupancy Dashboard - Oracle Data Load Script",
        "-- Auto-generated from data/processed/*.csv by python/generate_oracle_inserts.py",
        "-- =============================================================================",
        "SET DEFINE OFF;",
        "",
        "-- 1. Populate DIM_DEPARTMENTS",
    ]

    for _, row in dept_summary.iterrows():
        lines.append(
            "INSERT INTO DIM_DEPARTMENTS (DEPARTMENT_NAME, TOTAL_BEDS) "
            f"VALUES ({_sql_str(row['department'])}, {_sql_num(row['total_beds'], is_int=True)});"
        )

    lines.extend(["", "-- 2. Populate DIM_BEDS"])
    for _, row in beds_df.iterrows():
        lines.append(
            "INSERT INTO DIM_BEDS (BED_ID, DEPARTMENT_NAME, WARD_NAME, BED_TYPE, IS_ACTIVE) "
            f"VALUES ({_sql_str(row['bed_id'])}, {_sql_str(row['department'])}, "
            f"{_sql_str(row['ward_name'])}, {_sql_str(row['bed_type'])}, "
            f"{_sql_num(row['is_active'], is_int=True)});"
        )

    lines.extend(["", "-- 3. Populate FACT_ADMISSIONS"])
    for idx, row in adm_df.iterrows():
        lines.append(
            "INSERT INTO FACT_ADMISSIONS ("
            "ADMISSION_ID, PATIENT_ID, PATIENT_AGE, PATIENT_GENDER, "
            "ADMISSION_DATE, DISCHARGE_DATE, EFFECTIVE_DISCHARGE_DATE, "
            "DEPARTMENT_NAME, WARD_NAME, BED_ID, BED_TYPE, "
            "DIAGNOSIS_CODE, DIAGNOSIS_DESCRIPTION, ADMISSION_TYPE, DISCHARGE_STATUS, "
            "STAY_STATUS, LOS_DAYS, EFFECTIVE_BED_DAYS, IS_SAME_DAY_DISCHARGE, "
            "IS_MISSING_DISCHARGE, HAS_PATIENT_OVERLAP, HAS_BED_OVERLAP, "
            "EXCLUDE_FROM_KPI, DATA_QUALITY_FLAG, OVERLAP_RESOLUTION_ACTION"
            ") VALUES ("
            f"{_sql_str(row['admission_id'])}, {_sql_str(row['patient_id'])}, "
            f"{_sql_num(row['patient_age'], is_int=True)}, {_sql_str(row['patient_gender'])}, "
            f"{_sql_date(row['admission_date'])}, {_sql_date(row['discharge_date'])}, "
            f"{_sql_date(row['effective_discharge_date'])}, "
            f"{_sql_str(row['department'])}, {_sql_str(row['ward_name'])}, "
            f"{_sql_str(row['bed_id'])}, {_sql_str(row['bed_type'])}, "
            f"{_sql_str(row['diagnosis_code'])}, {_sql_str(row['diagnosis_description'])}, "
            f"{_sql_str(row['admission_type'])}, {_sql_str(row['discharge_status'])}, "
            f"{_sql_str(row['stay_status'])}, {_sql_num(row['los_days'], is_int=True)}, "
            f"{_sql_num(row['effective_bed_days'], is_int=True)}, "
            f"{_sql_num(row['is_same_day_discharge'], is_int=True)}, "
            f"{_sql_num(row['is_missing_discharge'], is_int=True)}, "
            f"{_sql_num(row['has_patient_overlap'], is_int=True)}, "
            f"{_sql_num(row['has_bed_overlap'], is_int=True)}, "
            f"{_sql_num(row['exclude_from_kpi'], is_int=True)}, "
            f"{_sql_str(row['data_quality_flag'])}, {_sql_str(row['overlap_resolution_action'])}"
            ");"
        )
        if (idx + 1) % 500 == 0:
            lines.append("COMMIT;")

    lines.extend(["", "-- 4. Populate FACT_DAILY_OCCUPANCY"])
    for idx, row in daily_df.iterrows():
        lines.append(
            "INSERT INTO FACT_DAILY_OCCUPANCY ("
            "OCCUPANCY_DATE, DEPARTMENT_NAME, TOTAL_BEDS, OCCUPIED_BEDS, "
            "BED_ASSIGNMENTS, AVAILABLE_BEDS, BED_OCCUPANCY_PCT"
            ") VALUES ("
            f"{_sql_date(row['occupancy_date'])}, {_sql_str(row['department'])}, "
            f"{_sql_num(row['total_beds'], is_int=True)}, {_sql_num(row['occupied_beds'], is_int=True)}, "
            f"{_sql_num(row['bed_assignments'], is_int=True)}, {_sql_num(row['available_beds'], is_int=True)}, "
            f"{_sql_num(row['bed_occupancy_pct'], is_int=False)}"
            ");"
        )
        if (idx + 1) % 500 == 0:
            lines.append("COMMIT;")

    lines.extend(["", "COMMIT;", ""])

    out_path = sql_dir / "insert_data.sql"
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def main() -> None:
    out_path = generate_insert_sql()
    print(f"Generated Oracle insert script -> {out_path}")


if __name__ == "__main__":
    main()
