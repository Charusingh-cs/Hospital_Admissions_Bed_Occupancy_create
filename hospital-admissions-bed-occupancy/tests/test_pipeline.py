"""Automated unit and integration tests for the hospital analytics pipeline."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "python"))

from clean_and_preprocess import (  # noqa: E402
    SNAPSHOT_DATE,
    clean_admissions_data,
    parse_mixed_dates,
)


def _sample_beds() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"bed_id": "CARD-01", "department": "Cardiology", "ward_name": "Cardiology-A", "bed_type": "Standard", "is_active": 1},
            {"bed_id": "CARD-02", "department": "Cardiology", "ward_name": "Cardiology-A", "bed_type": "Standard", "is_active": 1},
            {"bed_id": "EMER-01", "department": "Emergency", "ward_name": "ER-Trauma", "bed_type": "Observation", "is_active": 1},
        ]
    )


class TestHospitalPipeline(unittest.TestCase):
    def test_mixed_date_parsing(self) -> None:
        s = pd.Series(["2026-11-01", "2026/11/02", "03-11-2026", ""])
        parsed = parse_mixed_dates(s)
        self.assertEqual(parsed.iloc[0], pd.Timestamp("2026-11-01"))
        self.assertEqual(parsed.iloc[1], pd.Timestamp("2026-11-02"))
        self.assertEqual(parsed.iloc[2], pd.Timestamp("2026-11-03"))
        self.assertTrue(pd.isna(parsed.iloc[3]))

    def test_same_day_missing_and_overlapping_rules(self) -> None:
        beds = _sample_beds()
        raw = pd.DataFrame(
            [
                # 1. Same-day discharge
                {
                    "admission_id": "ADM-1",
                    "patient_id": "PAT-1",
                    "patient_age": "45",
                    "patient_gender": "male",
                    "admission_date": "2026-11-10",
                    "discharge_date": "2026-11-10",
                    "department": " emergency ",
                    "ward_name": "ER-Trauma",
                    "bed_id": "EMER-01",
                    "bed_type": "Observation",
                    "diagnosis_code": "R07.9",
                    "diagnosis_description": "Acute Chest Pain",
                    "admission_type": "Observation",
                    "discharge_status": "Discharged",
                },
                # 2. Active inpatient (missing discharge date within window)
                {
                    "admission_id": "ADM-2",
                    "patient_id": "PAT-2",
                    "patient_age": "62",
                    "patient_gender": "F",
                    "admission_date": "2026-11-27",
                    "discharge_date": "",
                    "department": "Cardiology",
                    "ward_name": "Cardiology-A",
                    "bed_id": "CARD-01",
                    "bed_type": "Standard",
                    "diagnosis_code": "I21.9",
                    "diagnosis_description": "Acute Myocardial Infarction",
                    "admission_type": "Emergency",
                    "discharge_status": "Admitted",
                },
                # 3. Stale missing discharge date (clerical gap -> imputed)
                {
                    "admission_id": "ADM-3",
                    "patient_id": "PAT-3",
                    "patient_age": "50",
                    "patient_gender": "M",
                    "admission_date": "2026-06-01",
                    "discharge_date": "",
                    "department": "Cardiology",
                    "ward_name": "Cardiology-A",
                    "bed_id": "CARD-02",
                    "bed_type": "Standard",
                    "diagnosis_code": "I50.9",
                    "diagnosis_description": "Congestive Heart Failure",
                    "admission_type": "Elective",
                    "discharge_status": "Discharged",
                },
                # 4 & 5. Same-patient overlapping admissions (PAT-4)
                {
                    "admission_id": "ADM-4",
                    "patient_id": "PAT-4",
                    "patient_age": "55",
                    "patient_gender": "F",
                    "admission_date": "2026-11-01",
                    "discharge_date": "2026-11-06",
                    "department": "Cardiology",
                    "ward_name": "Cardiology-A",
                    "bed_id": "CARD-01",
                    "bed_type": "Standard",
                    "diagnosis_code": "I48.9",
                    "diagnosis_description": "Atrial Fibrillation",
                    "admission_type": "Emergency",
                    "discharge_status": "Discharged",
                },
                {
                    "admission_id": "ADM-5",
                    "patient_id": "PAT-4",
                    "patient_age": "55",
                    "patient_gender": "F",
                    "admission_date": "2026-11-03",
                    "discharge_date": "2026-11-07",
                    "department": "Cardiology",
                    "ward_name": "Cardiology-A",
                    "bed_id": "CARD-02",
                    "bed_type": "Standard",
                    "diagnosis_code": "I48.9",
                    "diagnosis_description": "Atrial Fibrillation",
                    "admission_type": "Emergency",
                    "discharge_status": "Discharged",
                },
                # 6. Same-bed turnover on discharge day (NOT an overlap with ADM-4)
                #    + Same-bed overlap with ADM-7 on EMER-01
                {
                    "admission_id": "ADM-6",
                    "patient_id": "PAT-6",
                    "patient_age": "35",
                    "patient_gender": "M",
                    "admission_date": "2026-11-06",
                    "discharge_date": "2026-11-09",
                    "department": "Cardiology",
                    "ward_name": "Cardiology-A",
                    "bed_id": "CARD-01",
                    "bed_type": "Standard",
                    "diagnosis_code": "I10",
                    "diagnosis_description": "Hypertensive Crisis",
                    "admission_type": "Elective",
                    "discharge_status": "Discharged",
                },
                # 7 & 8. Same-bed overlap on EMER-01 (distinct patients)
                {
                    "admission_id": "ADM-7",
                    "patient_id": "PAT-7",
                    "patient_age": "41",
                    "patient_gender": "M",
                    "admission_date": "2026-11-12",
                    "discharge_date": "2026-11-16",
                    "department": "Emergency",
                    "ward_name": "ER-Trauma",
                    "bed_id": "EMER-01",
                    "bed_type": "Observation",
                    "diagnosis_code": "S09.9",
                    "diagnosis_description": "Minor Head Trauma",
                    "admission_type": "Emergency",
                    "discharge_status": "Discharged",
                },
                {
                    "admission_id": "ADM-8",
                    "patient_id": "PAT-8",
                    "patient_age": "42",
                    "patient_gender": "F",
                    "admission_date": "2026-11-14",
                    "discharge_date": "2026-11-17",
                    "department": "Emergency",
                    "ward_name": "ER-Trauma",
                    "bed_id": "EMER-01",
                    "bed_type": "Observation",
                    "diagnosis_code": "R10.9",
                    "diagnosis_description": "Acute Abdominal Pain",
                    "admission_type": "Emergency",
                    "discharge_status": "Discharged",
                },
                # 9. Inverted dates error
                {
                    "admission_id": "ADM-9",
                    "patient_id": "PAT-9",
                    "patient_age": "29",
                    "patient_gender": "F",
                    "admission_date": "2026-11-20",
                    "discharge_date": "2026-11-18",
                    "department": "Emergency",
                    "ward_name": "ER-Trauma",
                    "bed_id": "EMER-01",
                    "bed_type": "Observation",
                    "diagnosis_code": "R07.9",
                    "diagnosis_description": "Acute Chest Pain",
                    "admission_type": "Emergency",
                    "discharge_status": "Discharged",
                },
            ]
        )

        res = clean_admissions_data(raw, beds)
        cleaned = res.admissions_cleaned.set_index("admission_id")

        # Text normalization
        self.assertEqual(cleaned.loc["ADM-1", "department"], "Emergency")
        self.assertEqual(cleaned.loc["ADM-1", "patient_gender"], "M")

        # Same-day discharge checks
        self.assertEqual(cleaned.loc["ADM-1", "is_same_day_discharge"], 1)
        self.assertEqual(cleaned.loc["ADM-1", "los_days"], 0)
        self.assertEqual(cleaned.loc["ADM-1", "effective_bed_days"], 1)

        # Active inpatient checks
        self.assertEqual(cleaned.loc["ADM-2", "stay_status"], "Active")
        self.assertTrue(pd.isna(cleaned.loc["ADM-2", "discharge_date"]))
        self.assertEqual(cleaned.loc["ADM-2", "effective_discharge_date"], SNAPSHOT_DATE)

        # Stale missing discharge imputed
        self.assertEqual(cleaned.loc["ADM-3", "stay_status"], "Imputed_Discharge")
        self.assertTrue(pd.notna(cleaned.loc["ADM-3", "effective_discharge_date"]))

        # Same-patient overlap detected and secondary row quarantined
        self.assertEqual(cleaned.loc["ADM-4", "has_patient_overlap"], 1)
        self.assertEqual(cleaned.loc["ADM-5", "has_patient_overlap"], 1)
        self.assertEqual(cleaned.loc["ADM-4", "exclude_from_kpi"], 0)
        self.assertEqual(cleaned.loc["ADM-5", "exclude_from_kpi"], 1)

        # Same-bed turnover on discharge day (ADM-4 ends Nov 6, ADM-6 starts Nov 6) is NOT overlap
        self.assertEqual(cleaned.loc["ADM-6", "has_bed_overlap"], 0)

        # Same-bed overlap on EMER-01 is flagged and occupancy never exceeds 100%
        self.assertEqual(cleaned.loc["ADM-7", "has_bed_overlap"], 1)
        self.assertEqual(cleaned.loc["ADM-8", "has_bed_overlap"], 1)
        self.assertLessEqual(res.daily_occupancy["bed_occupancy_pct"].max(), 100.0)

        # Inverted date quarantined
        self.assertEqual(cleaned.loc["ADM-9", "stay_status"], "Invalid_Date_Error")
        self.assertEqual(cleaned.loc["ADM-9", "exclude_from_kpi"], 1)

    def test_generated_project_outputs_exist_and_valid(self) -> None:
        raw_path = PROJECT_ROOT / "data" / "raw" / "hospital_admissions_raw.csv"
        cleaned_path = PROJECT_ROOT / "data" / "processed" / "hospital_admissions_cleaned.csv"
        daily_path = PROJECT_ROOT / "data" / "processed" / "daily_bed_occupancy.csv"
        dept_path = PROJECT_ROOT / "data" / "processed" / "department_kpis.csv"
        monthly_path = PROJECT_ROOT / "data" / "processed" / "monthly_admissions_kpis.csv"

        for p in (raw_path, cleaned_path, daily_path, dept_path, monthly_path):
            self.assertTrue(p.exists(), f"Missing expected output file: {p}")

        raw_df = pd.read_csv(raw_path)
        self.assertGreaterEqual(len(raw_df), 500)

        cleaned_df = pd.read_csv(cleaned_path)
        daily_df = pd.read_csv(daily_path)
        self.assertTrue((daily_df["bed_occupancy_pct"] >= 0.0).all())
        self.assertTrue((daily_df["bed_occupancy_pct"] <= 100.0).all())
        self.assertGreater((cleaned_df["is_same_day_discharge"] == 1).sum(), 0)
        self.assertGreater((cleaned_df["stay_status"] == "Active").sum(), 0)
        self.assertGreater((cleaned_df["has_patient_overlap"] == 1).sum(), 0)
        self.assertGreater((cleaned_df["has_bed_overlap"] == 1).sum(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
