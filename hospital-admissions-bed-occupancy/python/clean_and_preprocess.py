"""Clean, validate, and analyze hospital admissions data for Oracle SQL and Power BI.

Handles:
1. Text and date format standardization (mixed YYYY-MM-DD, YYYY/MM/DD, DD-MM-YYYY).
2. Same-day discharges (los_days = 0, effective_bed_days = 1).
3. Missing discharge dates (active inpatients vs. stale clerical missing dates).
4. Overlapping admissions (both same-patient overlaps and same-bed conflicts).
5. KPI calculations (ALOS, bed occupancy %, admissions by department, monthly trends).
6. Export of Power BI-ready CSV files and a data quality audit report.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import numpy as np
import pandas as pd


SNAPSHOT_DATE = pd.Timestamp("2026-11-30")
ACTIVE_WINDOW_DAYS = 45

DEPARTMENT_CANONICAL = {
    "cardiology": "Cardiology",
    "emergency": "Emergency",
    "general medicine": "General Medicine",
    "orthopedics": "Orthopedics",
    "pediatrics": "Pediatrics",
    "neurology": "Neurology",
    "icu": "ICU",
}

GENDER_CANONICAL = {
    "m": "M",
    "male": "M",
    "f": "F",
    "female": "F",
    "other": "Other",
}


@dataclass
class PipelineResult:
    """Container for all cleaned DataFrames and summary KPI tables."""

    admissions_cleaned: pd.DataFrame
    beds_cleaned: pd.DataFrame
    daily_occupancy: pd.DataFrame
    department_kpis: pd.DataFrame
    monthly_kpis: pd.DataFrame
    data_quality_report: pd.DataFrame


def parse_mixed_dates(series: pd.Series) -> pd.Series:
    """Parse date strings across multiple common hospital export formats."""
    cleaned = series.astype(str).str.strip().replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})
    parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")

    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y"):
        mask = parsed.isna() & cleaned.notna()
        if not mask.any():
            break
        parsed.loc[mask] = pd.to_datetime(cleaned.loc[mask], format=fmt, errors="coerce")

    # Fallback for any remaining unparsed non-null date strings
    remaining = parsed.isna() & cleaned.notna()
    if remaining.any():
        parsed.loc[remaining] = pd.to_datetime(cleaned.loc[remaining], errors="coerce")

    return parsed


def standardize_text_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Trim whitespace and normalize department, gender, and status labels."""
    out = df.copy()
    dept_key = out["department"].astype(str).str.strip().str.lower()
    out["department"] = dept_key.map(DEPARTMENT_CANONICAL).fillna(
        out["department"].astype(str).str.strip().str.title()
    )

    gender_key = out["patient_gender"].astype(str).str.strip().str.lower()
    out["patient_gender"] = gender_key.map(GENDER_CANONICAL).fillna("Other")

    for col in ("admission_id", "patient_id", "ward_name", "bed_id", "bed_type", "diagnosis_code", "diagnosis_description", "admission_type", "discharge_status"):
        out[col] = out[col].astype(str).str.strip()

    return out


def detect_interval_overlaps(
    df: pd.DataFrame,
    group_col: str,
    start_col: str = "admission_date",
    end_col: str = "occupied_end_date",
) -> tuple[pd.Series, pd.Series]:
    """Identify overlapping [start_col, end_col) intervals within each group.

    Same-day discharge followed by a new admission on that same discharge date
    does NOT count as an overlap (standard hospital bed turnover semantics).

    Returns:
        involved_mask: True for every record participating in at least one overlap.
        secondary_mask: True for the later/overlapping record(s) suitable for
            de-duplication when resolving same-patient concurrent admissions.
    """
    involved = pd.Series(False, index=df.index)
    secondary = pd.Series(False, index=df.index)

    valid = df[df[start_col].notna() & df[end_col].notna()].sort_values(
        by=[group_col, start_col, end_col, "admission_id"]
    )

    for _, grp in valid.groupby(group_col, sort=False):
        if len(grp) < 2:
            continue
        max_end = None
        max_idx = None
        for idx, row in grp.iterrows():
            s = row[start_col]
            e = row[end_col]
            if max_end is not None and s < max_end:
                involved.loc[idx] = True
                involved.loc[max_idx] = True
                secondary.loc[idx] = True
            if max_end is None or e > max_end:
                max_end = e
                max_idx = idx

    return involved, secondary


def clean_admissions_data(
    raw_df: pd.DataFrame,
    beds_df: pd.DataFrame,
    snapshot_date: pd.Timestamp = SNAPSHOT_DATE,
) -> PipelineResult:
    """Execute full cleaning, validation, KPI aggregation, and quality reporting."""
    df = standardize_text_columns(raw_df)

    # Deduplicate exact admission_id rows if any exist
    duplicate_id_count = int(df.duplicated(subset=["admission_id"]).sum())
    if duplicate_id_count > 0:
        df = df.drop_duplicates(subset=["admission_id"], keep="first").reset_index(drop=True)

    # Parse dates cleanly
    df["admission_date"] = parse_mixed_dates(df["admission_date"])
    df["discharge_date"] = parse_mixed_dates(df["discharge_date"])

    # Flag invalid / inverted dates (discharge_date < admission_date)
    invalid_date_mask = df["admission_date"].isna() | (
        df["discharge_date"].notna() & (df["discharge_date"] < df["admission_date"])
    )

    # Compute department median LOS from valid completed multi-day/same-day discharges
    valid_completed = df[~invalid_date_mask & df["discharge_date"].notna()].copy()
    valid_completed["_raw_los"] = (
        valid_completed["discharge_date"] - valid_completed["admission_date"]
    ).dt.days
    dept_median_los = (
        valid_completed.groupby("department")["_raw_los"]
        .median()
        .round()
        .clip(lower=1)
        .to_dict()
    )
    overall_median_los = max(1, int(round(valid_completed["_raw_los"].median())))

    # Classify missing discharge dates into Active vs. Stale Imputed
    missing_disc_mask = df["discharge_date"].isna() & ~invalid_date_mask
    days_since_adm = (snapshot_date - df["admission_date"]).dt.days
    active_mask = (
        missing_disc_mask
        & (df["discharge_status"] == "Admitted")
        & (days_since_adm >= 0)
        & (days_since_adm <= ACTIVE_WINDOW_DAYS)
    )
    stale_missing_mask = missing_disc_mask & ~active_mask

    df["is_missing_discharge"] = missing_disc_mask.astype(int)
    df["stay_status"] = "Discharged"
    df.loc[active_mask, "stay_status"] = "Active"
    df.loc[stale_missing_mask, "stay_status"] = "Imputed_Discharge"
    df.loc[invalid_date_mask, "stay_status"] = "Invalid_Date_Error"

    # Build effective_discharge_date for LOS and occupancy expansion
    df["effective_discharge_date"] = df["discharge_date"]
    df.loc[active_mask, "effective_discharge_date"] = snapshot_date

    if stale_missing_mask.any():
        imputed_days = df.loc[stale_missing_mask, "department"].map(dept_median_los).fillna(overall_median_los)
        imputed_dates = df.loc[stale_missing_mask, "admission_date"] + pd.to_timedelta(imputed_days, unit="D")
        df.loc[stale_missing_mask, "effective_discharge_date"] = imputed_dates.clip(upper=snapshot_date)

    # Same-day discharge handling
    same_day_mask = (
        ~invalid_date_mask
        & df["discharge_date"].notna()
        & (df["discharge_date"] == df["admission_date"])
    )
    df["is_same_day_discharge"] = same_day_mask.astype(int)

    # Length of Stay (calendar days) and Effective Bed-Days (same-day counts as 1 bed-day)
    df["los_days"] = np.where(
        ~invalid_date_mask & df["effective_discharge_date"].notna(),
        (df["effective_discharge_date"] - df["admission_date"]).dt.days,
        np.nan,
    )
    df["effective_bed_days"] = np.where(
        df["los_days"].notna(),
        np.maximum(df["los_days"], 1),
        np.nan,
    )

    # Occupied interval end: at least admission_date + 1 day for same-day stays
    df["occupied_end_date"] = pd.NaT
    valid_interval_mask = ~invalid_date_mask & df["effective_discharge_date"].notna()
    df.loc[valid_interval_mask, "occupied_end_date"] = np.maximum(
        df.loc[valid_interval_mask, "effective_discharge_date"],
        df.loc[valid_interval_mask, "admission_date"] + pd.Timedelta(days=1),
    )

    # Detect overlapping admissions (same patient & same bed) on non-invalid records
    candidate_df = df.loc[valid_interval_mask].copy()
    pat_involved, pat_secondary = detect_interval_overlaps(candidate_df, group_col="patient_id")
    bed_involved, _ = detect_interval_overlaps(candidate_df, group_col="bed_id")

    df["has_patient_overlap"] = 0
    df["has_bed_overlap"] = 0
    df.loc[pat_involved[pat_involved].index, "has_patient_overlap"] = 1
    df.loc[bed_involved[bed_involved].index, "has_bed_overlap"] = 1

    # Resolution rules & KPI inclusion flags
    df["exclude_from_kpi"] = 0
    df["data_quality_flag"] = "VALID"
    df["overlap_resolution_action"] = "None"

    df.loc[same_day_mask, "data_quality_flag"] = "SAME_DAY_DISCHARGE"
    df.loc[active_mask, "data_quality_flag"] = "ACTIVE_INPATIENT"
    df.loc[stale_missing_mask, "data_quality_flag"] = "MISSING_DISCHARGE_IMPUTED"
    df.loc[bed_involved[bed_involved].index, "data_quality_flag"] = "BED_OVERLAP_CONFLICT"
    df.loc[bed_involved[bed_involved].index, "overlap_resolution_action"] = (
        "Flagged_Bed_Conflict_Distinct_Bed_Occupancy_Applied"
    )

    # Secondary overlapping patient rows are excluded from admission/ALOS totals to prevent double-counting
    pat_sec_idx = pat_secondary[pat_secondary].index
    df.loc[pat_sec_idx, "exclude_from_kpi"] = 1
    df.loc[pat_sec_idx, "data_quality_flag"] = "PATIENT_OVERLAP_DUPLICATE"
    df.loc[pat_sec_idx, "overlap_resolution_action"] = "Quarantined_Secondary_Overlap"

    df.loc[invalid_date_mask, "exclude_from_kpi"] = 1
    df.loc[invalid_date_mask, "data_quality_flag"] = "INVALID_INVERTED_DATES"
    df.loc[invalid_date_mask, "overlap_resolution_action"] = "Excluded_Invalid_Dates"

    # Enrich calendar attributes for Power BI & Oracle slicing
    df["admission_year"] = df["admission_date"].dt.year
    df["admission_month_num"] = df["admission_date"].dt.month
    df["admission_month"] = df["admission_date"].dt.strftime("%Y-%m")
    df["admission_month_name"] = df["admission_date"].dt.strftime("%b %Y")
    df["admission_quarter"] = df["admission_date"].dt.to_period("Q").astype(str)

    # Validate bed master alignment
    beds_cleaned = beds_df.copy()
    beds_cleaned["department"] = (
        beds_cleaned["department"].astype(str).str.strip().str.lower().map(DEPARTMENT_CANONICAL)
    )

    # Build daily bed occupancy table
    daily_occupancy = build_daily_occupancy(df, beds_cleaned, snapshot_date)

    # Build summary KPI tables
    department_kpis = build_department_kpis(df, beds_cleaned, daily_occupancy)
    monthly_kpis = build_monthly_kpis(df, daily_occupancy)
    dq_report = build_data_quality_report(df, duplicate_id_count)

    # Drop internal helper column occupied_end_date from final Power BI table
    admissions_cleaned = df.drop(columns=["occupied_end_date"]).sort_values(
        by=["admission_date", "admission_id"]
    ).reset_index(drop=True)

    return PipelineResult(
        admissions_cleaned=admissions_cleaned,
        beds_cleaned=beds_cleaned,
        daily_occupancy=daily_occupancy,
        department_kpis=department_kpis,
        monthly_kpis=monthly_kpis,
        data_quality_report=dq_report,
    )


def build_daily_occupancy(
    df: pd.DataFrame,
    beds_df: pd.DataFrame,
    snapshot_date: pd.Timestamp,
) -> pd.DataFrame:
    """Expand valid stays to daily bed occupancy and compute department occupancy %."""
    valid_stays = df[
        (df["exclude_from_kpi"] == 0)
        & df["admission_date"].notna()
        & df["occupied_end_date"].notna()
    ].copy()

    # Expand each admission across the calendar dates it occupies a bed
    # Note: occupied_end_date is exclusive of discharge day (except same-day stays where end = adm + 1)
    expanded_rows: list[dict] = []
    for _, row in valid_stays.iterrows():
        start = row["admission_date"]
        # Active stays remain occupied on snapshot_date itself
        if row["stay_status"] == "Active":
            end_inclusive = snapshot_date
        else:
            end_inclusive = min(row["occupied_end_date"] - pd.Timedelta(days=1), snapshot_date)

        if end_inclusive < start:
            end_inclusive = start

        for occ_dt in pd.date_range(start=start, end=end_inclusive, freq="D"):
            expanded_rows.append(
                {
                    "occupancy_date": occ_dt,
                    "department": row["department"],
                    "bed_id": row["bed_id"],
                    "admission_id": row["admission_id"],
                }
            )

    occ_events = pd.DataFrame(expanded_rows)
    dept_bed_counts = (
        beds_df[beds_df["is_active"] == 1]
        .groupby("department")["bed_id"]
        .nunique()
        .rename("total_beds")
        .reset_index()
    )

    min_date = valid_stays["admission_date"].min()
    all_dates = pd.date_range(start=min_date, end=snapshot_date, freq="D")
    grid = pd.MultiIndex.from_product(
        [all_dates, dept_bed_counts["department"].tolist()],
        names=["occupancy_date", "department"],
    ).to_frame(index=False)

    if occ_events.empty:
        daily_counts = pd.DataFrame(
            columns=["occupancy_date", "department", "occupied_beds", "bed_assignments"]
        )
    else:
        # Distinct bed_id count prevents bed-overlap data errors from inflating occupancy above 100%
        daily_counts = (
            occ_events.groupby(["occupancy_date", "department"])
            .agg(
                occupied_beds=("bed_id", "nunique"),
                bed_assignments=("admission_id", "nunique"),
            )
            .reset_index()
        )

    daily = (
        grid.merge(daily_counts, on=["occupancy_date", "department"], how="left")
        .merge(dept_bed_counts, on="department", how="left")
    )
    daily["occupied_beds"] = daily["occupied_beds"].fillna(0).astype(int)
    daily["bed_assignments"] = daily["bed_assignments"].fillna(0).astype(int)
    daily["available_beds"] = (daily["total_beds"] - daily["occupied_beds"]).clip(lower=0)
    daily["bed_occupancy_pct"] = np.round(
        (daily["occupied_beds"] / daily["total_beds"]) * 100.0, 2
    )
    daily["year_month"] = daily["occupancy_date"].dt.strftime("%Y-%m")
    daily["month_name"] = daily["occupancy_date"].dt.strftime("%b %Y")
    return daily.sort_values(["occupancy_date", "department"]).reset_index(drop=True)


def build_department_kpis(
    df: pd.DataFrame,
    beds_df: pd.DataFrame,
    daily_occupancy: pd.DataFrame,
) -> pd.DataFrame:
    """Aggregate admissions, ALOS, same-day rates, and occupancy % by department."""
    valid = df[df["exclude_from_kpi"] == 0]
    discharged = valid[valid["stay_status"] == "Discharged"]

    adm_summary = (
        valid.groupby("department")
        .agg(
            total_admissions=("admission_id", "count"),
            unique_patients=("patient_id", "nunique"),
            active_inpatients=("stay_status", lambda s: int((s == "Active").sum())),
            same_day_discharges=("is_same_day_discharge", "sum"),
            total_effective_bed_days=("effective_bed_days", "sum"),
        )
        .reset_index()
    )

    los_summary = (
        discharged.groupby("department")
        .agg(
            completed_discharges=("admission_id", "count"),
            avg_los_days=("los_days", "mean"),
            median_los_days=("los_days", "median"),
            avg_effective_bed_days=("effective_bed_days", "mean"),
        )
        .reset_index()
    )

    occ_summary = (
        daily_occupancy.groupby("department")
        .agg(
            total_beds=("total_beds", "first"),
            avg_daily_occupied_beds=("occupied_beds", "mean"),
            avg_bed_occupancy_pct=("bed_occupancy_pct", "mean"),
            peak_bed_occupancy_pct=("bed_occupancy_pct", "max"),
        )
        .reset_index()
    )

    dept_kpis = (
        adm_summary.merge(los_summary, on="department", how="left")
        .merge(occ_summary, on="department", how="left")
    )

    dept_kpis["same_day_discharge_pct"] = np.round(
        (dept_kpis["same_day_discharges"] / dept_kpis["total_admissions"]) * 100.0, 2
    )
    for col in ("avg_los_days", "median_los_days", "avg_effective_bed_days", "avg_daily_occupied_beds", "avg_bed_occupancy_pct", "peak_bed_occupancy_pct"):
        dept_kpis[col] = dept_kpis[col].round(2)

    dept_kpis["total_effective_bed_days"] = dept_kpis["total_effective_bed_days"].astype(int)
    return dept_kpis.sort_values("total_admissions", ascending=False).reset_index(drop=True)


def build_monthly_kpis(df: pd.DataFrame, daily_occupancy: pd.DataFrame) -> pd.DataFrame:
    """Aggregate monthly admissions, admission-type breakdown, ALOS, and occupancy %."""
    valid = df[df["exclude_from_kpi"] == 0]
    discharged = valid[valid["stay_status"] == "Discharged"]

    monthly_adm = (
        valid.groupby(["admission_month", "admission_month_name"])
        .agg(
            total_admissions=("admission_id", "count"),
            emergency_admissions=("admission_type", lambda s: int((s == "Emergency").sum())),
            elective_admissions=("admission_type", lambda s: int((s == "Elective").sum())),
            urgent_admissions=("admission_type", lambda s: int((s == "Urgent").sum())),
            observation_admissions=("admission_type", lambda s: int((s == "Observation").sum())),
            same_day_discharges=("is_same_day_discharge", "sum"),
        )
        .reset_index()
        .rename(columns={"admission_month": "year_month", "admission_month_name": "month_name"})
    )

    monthly_los = (
        discharged.groupby("admission_month")
        .agg(
            avg_los_days=("los_days", "mean"),
            avg_effective_bed_days=("effective_bed_days", "mean"),
        )
        .reset_index()
        .rename(columns={"admission_month": "year_month"})
    )

    monthly_occ = (
        daily_occupancy.groupby("year_month")
        .agg(
            avg_bed_occupancy_pct=("bed_occupancy_pct", "mean"),
            avg_daily_occupied_beds=("occupied_beds", "mean"),
        )
        .reset_index()
    )

    monthly = (
        monthly_adm.merge(monthly_los, on="year_month", how="left")
        .merge(monthly_occ, on="year_month", how="left")
    )
    for col in ("avg_los_days", "avg_effective_bed_days", "avg_bed_occupancy_pct", "avg_daily_occupied_beds"):
        monthly[col] = monthly[col].round(2)

    return monthly.sort_values("year_month").reset_index(drop=True)


def build_data_quality_report(df: pd.DataFrame, duplicate_id_count: int) -> pd.DataFrame:
    """Summarize all data quality checks, affected row counts, and resolution actions."""
    checks = [
        (
            "Exact Duplicate Admission IDs",
            "High",
            duplicate_id_count,
            "Dropped exact duplicate admission_id rows keeping first occurrence",
            "",
        ),
        (
            "Same-Day Discharges (LOS = 0 days)",
            "Info",
            int((df["is_same_day_discharge"] == 1).sum()),
            "Retained los_days=0; assigned effective_bed_days=1 for daily bed occupancy",
            ", ".join(df.loc[df["is_same_day_discharge"] == 1, "admission_id"].head(5)),
        ),
        (
            "Active Inpatients (Missing Discharge Date)",
            "Info",
            int((df["stay_status"] == "Active").sum()),
            "Kept discharge_date NULL; set effective_discharge_date=snapshot_date for live occupancy",
            ", ".join(df.loc[df["stay_status"] == "Active", "admission_id"].head(5)),
        ),
        (
            "Stale Missing Discharge Dates (Imputed)",
            "Medium",
            int((df["stay_status"] == "Imputed_Discharge").sum()),
            "Imputed effective_discharge_date using department median LOS; kept discharge_date NULL",
            ", ".join(df.loc[df["stay_status"] == "Imputed_Discharge", "admission_id"].head(5)),
        ),
        (
            "Same-Patient Overlapping Admissions",
            "High",
            int((df["has_patient_overlap"] == 1).sum()),
            "Quarantined secondary overlapping admissions (exclude_from_kpi=1) to prevent double-counting",
            ", ".join(df.loc[df["has_patient_overlap"] == 1, "admission_id"].head(6)),
        ),
        (
            "Same-Bed Overlapping Conflicts",
            "High",
            int((df["has_bed_overlap"] == 1).sum()),
            "Flagged bed conflicts; daily occupancy counts distinct occupied beds to avoid >100% inflation",
            ", ".join(df.loc[df["has_bed_overlap"] == 1, "admission_id"].head(6)),
        ),
        (
            "Invalid / Inverted Dates (Discharge < Admission)",
            "Critical",
            int((df["stay_status"] == "Invalid_Date_Error").sum()),
            "Quarantined with exclude_from_kpi=1 so negative stays do not corrupt ALOS",
            ", ".join(df.loc[df["stay_status"] == "Invalid_Date_Error", "admission_id"].head(5)),
        ),
    ]
    return pd.DataFrame(
        checks,
        columns=["check_name", "severity", "affected_records", "resolution_applied", "sample_admission_ids"],
    )


def run_pipeline(project_root: Path | None = None) -> PipelineResult:
    """Load raw CSVs, run cleaning & analytics, and write processed Power BI CSVs."""
    if project_root is None:
        project_root = Path(__file__).resolve().parent.parent

    raw_dir = project_root / "data" / "raw"
    processed_dir = project_root / "data" / "processed"
    processed_dir.mkdir(parents=True, exist_ok=True)

    raw_df = pd.read_csv(raw_dir / "hospital_admissions_raw.csv", dtype=str, keep_default_na=False)
    beds_df = pd.read_csv(raw_dir / "hospital_beds_master.csv")

    result = clean_admissions_data(raw_df, beds_df)

    # Format date columns as ISO YYYY-MM-DD (blank for NULL discharge_date) for Power BI & Oracle
    admissions_out = result.admissions_cleaned.copy()
    for col in ("admission_date", "discharge_date", "effective_discharge_date"):
        admissions_out[col] = pd.to_datetime(admissions_out[col]).dt.strftime("%Y-%m-%d").fillna("")

    daily_out = result.daily_occupancy.copy()
    daily_out["occupancy_date"] = pd.to_datetime(daily_out["occupancy_date"]).dt.strftime("%Y-%m-%d")

    admissions_out.to_csv(processed_dir / "hospital_admissions_cleaned.csv", index=False)
    result.beds_cleaned.to_csv(processed_dir / "hospital_beds_cleaned.csv", index=False)
    daily_out.to_csv(processed_dir / "daily_bed_occupancy.csv", index=False)
    result.department_kpis.to_csv(processed_dir / "department_kpis.csv", index=False)
    result.monthly_kpis.to_csv(processed_dir / "monthly_admissions_kpis.csv", index=False)
    result.data_quality_report.to_csv(processed_dir / "data_quality_report.csv", index=False)

    return result


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    result = run_pipeline(project_root)

    valid = result.admissions_cleaned[result.admissions_cleaned["exclude_from_kpi"] == 0]
    discharged = valid[valid["stay_status"] == "Discharged"]
    overall_alos = discharged["los_days"].mean()
    overall_occ = result.daily_occupancy["bed_occupancy_pct"].mean()

    print("=== Hospital Admissions Cleaning & KPI Summary ===")
    print(f"Total raw/cleaned rows      : {len(result.admissions_cleaned)}")
    print(f"KPI-valid admissions        : {len(valid)}")
    print(f"Overall ALOS (discharged)   : {overall_alos:.2f} days")
    print(f"Overall Avg Bed Occupancy % : {overall_occ:.2f}%")
    print("\n--- Data Quality Report ---")
    print(result.data_quality_report[["check_name", "severity", "affected_records"]].to_string(index=False))
    print("\n--- Department KPIs ---")
    print(
        result.department_kpis[
            ["department", "total_admissions", "avg_los_days", "avg_bed_occupancy_pct"]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()
