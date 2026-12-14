"""Generate realistic raw hospital admissions and bed master CSV datasets.

This script creates reproducible synthetic healthcare datasets with intentional
real-world data quality challenges (same-day discharges, missing discharge dates,
overlapping patient/bed admissions, formatting inconsistencies, and date typos)
so the cleaning pipeline can detect, log, and resolve them cleanly.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import numpy as np
import pandas as pd


RANDOM_SEED = 42
SNAPSHOT_DATE = date(2026, 11, 30)
START_DATE = date(2025, 12, 1)

DEPARTMENTS = [
    {
        "department": "Cardiology",
        "total_beds": 6,
        "prefix": "CARD",
        "wards": ["Cardiology-A", "Cardiology-ICU"],
        "bed_types": ["Standard", "ICU"],
        "avg_los": 4.8,
        "diagnoses": [
            ("I21.9", "Acute Myocardial Infarction"),
            ("I50.9", "Congestive Heart Failure"),
            ("I48.9", "Atrial Fibrillation"),
            ("I10", "Hypertensive Crisis"),
        ],
    },
    {
        "department": "Emergency",
        "total_beds": 5,
        "prefix": "EMER",
        "wards": ["ER-Trauma", "ER-Obs"],
        "bed_types": ["Observation", "Standard"],
        "avg_los": 2.0,
        "diagnoses": [
            ("R07.9", "Acute Chest Pain"),
            ("S09.9", "Minor Head Trauma"),
            ("T78.4", "Severe Allergic Reaction"),
            ("R10.9", "Acute Abdominal Pain"),
        ],
    },
    {
        "department": "General Medicine",
        "total_beds": 8,
        "prefix": "GMED",
        "wards": ["Med-East", "Med-West"],
        "bed_types": ["Standard", "Isolation"],
        "avg_los": 4.4,
        "diagnoses": [
            ("J18.9", "Community-Acquired Pneumonia"),
            ("E11.6", "Uncontrolled Type 2 Diabetes"),
            ("N39.0", "Urinary Tract Infection"),
            ("A09", "Acute Gastroenteritis"),
        ],
    },
    {
        "department": "Orthopedics",
        "total_beds": 5,
        "prefix": "ORTH",
        "wards": ["Ortho-1", "Ortho-2"],
        "bed_types": ["Standard", "Standard"],
        "avg_los": 5.3,
        "diagnoses": [
            ("S72.0", "Femoral Neck Fracture"),
            ("M17.1", "Knee Osteoarthritis Replacement"),
            ("S82.2", "Tibial Shaft Fracture"),
            ("M51.2", "Lumbar Disc Herniation"),
        ],
    },
    {
        "department": "Pediatrics",
        "total_beds": 4,
        "prefix": "PEDS",
        "wards": ["Peds-Ward", "Peds-ICU"],
        "bed_types": ["Standard", "ICU"],
        "avg_los": 3.3,
        "diagnoses": [
            ("J21.9", "Acute Bronchiolitis"),
            ("J45.9", "Pediatric Asthma Exacerbation"),
            ("R56.0", "Febrile Seizures"),
            ("A08.0", "Viral Gastroenteritis"),
        ],
    },
    {
        "department": "Neurology",
        "total_beds": 3,
        "prefix": "NEUR",
        "wards": ["Neuro-Ward", "Neuro-ICU"],
        "bed_types": ["Standard", "ICU"],
        "avg_los": 5.8,
        "diagnoses": [
            ("I63.9", "Acute Ischemic Stroke"),
            ("G40.9", "Status Epilepticus"),
            ("G43.9", "Intractable Migraine"),
            ("G61.0", "Guillain-Barre Syndrome"),
        ],
    },
    {
        "department": "ICU",
        "total_beds": 3,
        "prefix": "ICU",
        "wards": ["Central-ICU"],
        "bed_types": ["ICU"],
        "avg_los": 6.8,
        "diagnoses": [
            ("A41.9", "Severe Sepsis"),
            ("J96.0", "Acute Respiratory Failure"),
            ("I46.9", "Post-Cardiac Arrest Care"),
            ("K92.2", "Massive GI Hemorrhage"),
        ],
    },
]


def build_beds_master() -> pd.DataFrame:
    """Create the hospital bed capacity reference table (34 total beds)."""
    rows = []
    for dept in DEPARTMENTS:
        total = dept["total_beds"]
        wards = dept["wards"]
        bed_types = dept["bed_types"]
        for i in range(1, total + 1):
            ward = wards[0] if i <= (total * 2) // 3 or len(wards) == 1 else wards[1]
            bed_type = (
                bed_types[0]
                if i <= (total * 2) // 3 or len(bed_types) == 1
                else bed_types[1]
            )
            rows.append(
                {
                    "bed_id": f"{dept['prefix']}-{i:02d}",
                    "department": dept["department"],
                    "ward_name": ward,
                    "bed_type": bed_type,
                    "is_active": 1,
                }
            )
    return pd.DataFrame(rows)


def _format_date_messy(dt: date, rng: np.random.Generator) -> str:
    """Return ISO date most of the time, with occasional slash-formatted dates."""
    roll = rng.random()
    if roll < 0.03:
        return dt.strftime("%Y/%m/%d")
    if roll < 0.05:
        return dt.strftime("%d-%m-%Y")
    return dt.strftime("%Y-%m-%d")


def generate_admissions(beds_df: pd.DataFrame, target_rows: int = 1800) -> pd.DataFrame:
    """Generate realistic hospital admissions with controlled quality edge cases."""
    rng = np.random.default_rng(RANDOM_SEED)
    total_days = (SNAPSHOT_DATE - START_DATE).days

    dept_weights = np.array([0.17, 0.22, 0.25, 0.12, 0.10, 0.07, 0.07])
    dept_weights = dept_weights / dept_weights.sum()

    # Track occupied intervals per bed and per patient so baseline rows stay conflict-free
    # before we intentionally inject overlapping-bed and overlapping-patient scenarios.
    bed_schedules: dict[str, list[tuple[date, date]]] = {
        b: [] for b in beds_df["bed_id"].tolist()
    }
    patient_schedules: dict[str, list[tuple[date, date]]] = {}
    beds_by_dept = {
        dept: beds_df[beds_df["department"] == dept]
        for dept in beds_df["department"].unique()
    }

    records: list[dict] = []
    admission_counter = 10001

    # Reserve slots for intentional edge cases added after baseline generation
    baseline_count = target_rows - 45

    def _has_overlap(intervals: list[tuple[date, date]], s_dt: date, e_dt: date) -> bool:
        e_norm = max(e_dt, s_dt + timedelta(days=1))
        for prev_s, prev_e in intervals:
            prev_e_norm = max(prev_e, prev_s + timedelta(days=1))
            if s_dt < prev_e_norm and e_norm > prev_s:
                return True
        return False

    for _ in range(baseline_count):
        dept_cfg = DEPARTMENTS[int(rng.choice(len(DEPARTMENTS), p=dept_weights))]
        dept_name = dept_cfg["department"]
        dept_beds = beds_by_dept[dept_name]

        day_offset = int(rng.integers(0, total_days - 2))
        adm_date = START_DATE + timedelta(days=day_offset)

        # Pick realistic LOS; ~5% same-day discharge in baseline
        if rng.random() < 0.06 and dept_name in ("Emergency", "Pediatrics", "General Medicine"):
            los = 0
        else:
            los = max(1, int(round(rng.exponential(scale=dept_cfg["avg_los"]))))
            los = min(los, 18)

        # Find a free bed and date slot so baseline data has no accidental bed conflicts
        chosen_bed = None
        is_active_stay = False
        effective_end = adm_date
        disc_date = adm_date
        for _date_try in range(25):
            cand_offset = int(rng.integers(0, total_days - 2)) if _date_try > 0 else day_offset
            cand_adm = START_DATE + timedelta(days=cand_offset)
            cand_disc = cand_adm + timedelta(days=los)
            cand_active = cand_disc > SNAPSHOT_DATE
            cand_eff_end = min(cand_disc, SNAPSHOT_DATE)
            shuffled_beds = dept_beds.sample(frac=1.0, random_state=int(rng.integers(0, 100000)))
            for _, bed_row in shuffled_beds.iterrows():
                bid = bed_row["bed_id"]
                if not _has_overlap(bed_schedules[bid], cand_adm, cand_eff_end):
                    chosen_bed = bed_row
                    adm_date = cand_adm
                    disc_date = cand_disc
                    is_active_stay = cand_active
                    effective_end = cand_eff_end
                    bed_schedules[bid].append((adm_date, effective_end))
                    break
            if chosen_bed is not None:
                break

        if chosen_bed is None:
            chosen_bed = dept_beds.iloc[int(rng.integers(0, len(dept_beds)))]
            bed_schedules[chosen_bed["bed_id"]].append((adm_date, effective_end))

        # Pick a patient ID with no overlapping stay
        patient_id = f"PAT-{int(rng.integers(2001, 3400))}"
        for _attempt in range(10):
            if not _has_overlap(patient_schedules.get(patient_id, []), adm_date, effective_end):
                break
            patient_id = f"PAT-{int(rng.integers(2001, 3400))}"
        else:
            patient_id = f"PAT-UNIQ-{admission_counter}"
        patient_schedules.setdefault(patient_id, []).append((adm_date, effective_end))

        diag_code, diag_desc = dept_cfg["diagnoses"][
            int(rng.integers(0, len(dept_cfg["diagnoses"])))
        ]
        age = (
            int(rng.integers(1, 18))
            if dept_name == "Pediatrics"
            else int(rng.integers(19, 91))
        )
        gender = str(rng.choice(["M", "F", "Other"], p=[0.49, 0.49, 0.02]))
        adm_type = (
            "Emergency"
            if dept_name in ("Emergency", "ICU")
            else str(rng.choice(["Emergency", "Elective", "Urgent"], p=[0.45, 0.35, 0.20]))
        )

        # Occasional formatting noise to test standardization
        dept_raw = dept_name
        if rng.random() < 0.025:
            dept_raw = f"  {dept_name.lower()} "
        elif rng.random() < 0.015:
            dept_raw = dept_name.upper()

        gender_raw = gender
        if rng.random() < 0.02:
            gender_raw = "male" if gender == "M" else ("female" if gender == "F" else "other")

        if is_active_stay:
            disc_str = ""
            disc_status = "Admitted"
        else:
            disc_str = _format_date_messy(disc_date, rng)
            disc_status = "Transferred" if rng.random() < 0.06 else "Discharged"

        records.append(
            {
                "admission_id": f"ADM-{admission_counter}",
                "patient_id": patient_id,
                "patient_age": age,
                "patient_gender": gender_raw,
                "admission_date": _format_date_messy(adm_date, rng),
                "discharge_date": disc_str,
                "department": dept_raw,
                "ward_name": chosen_bed["ward_name"],
                "bed_id": chosen_bed["bed_id"],
                "bed_type": chosen_bed["bed_type"],
                "diagnosis_code": diag_code,
                "diagnosis_description": diag_desc,
                "admission_type": adm_type,
                "discharge_status": disc_status,
            }
        )
        admission_counter += 1

    # 1) Add 15 explicit same-day discharges
    for i in range(15):
        dept_cfg = DEPARTMENTS[i % 3]  # Emergency, Cardiology, General Medicine
        dept_beds = beds_by_dept[dept_cfg["department"]]
        bed_row = dept_beds.iloc[i % len(dept_beds)]
        adm_date = START_DATE + timedelta(days=int(rng.integers(10, total_days - 5)))
        diag_code, diag_desc = dept_cfg["diagnoses"][0]
        records.append(
            {
                "admission_id": f"ADM-{admission_counter}",
                "patient_id": f"PAT-{2500 + i}",
                "patient_age": int(rng.integers(22, 75)),
                "patient_gender": "F" if i % 2 == 0 else "M",
                "admission_date": adm_date.strftime("%Y-%m-%d"),
                "discharge_date": adm_date.strftime("%Y-%m-%d"),
                "department": dept_cfg["department"],
                "ward_name": bed_row["ward_name"],
                "bed_id": bed_row["bed_id"],
                "bed_type": bed_row["bed_type"],
                "diagnosis_code": diag_code,
                "diagnosis_description": diag_desc,
                "admission_type": "Observation" if dept_cfg["department"] == "Emergency" else "Emergency",
                "discharge_status": "Discharged",
            }
        )
        admission_counter += 1

    # 2) Add 10 active (missing discharge_date) recent patients near SNAPSHOT_DATE
    for i in range(10):
        dept_cfg = DEPARTMENTS[i % len(DEPARTMENTS)]
        dept_beds = beds_by_dept[dept_cfg["department"]]
        bed_row = dept_beds.iloc[(i + 3) % len(dept_beds)]
        adm_date = SNAPSHOT_DATE - timedelta(days=int(rng.integers(1, 8)))
        diag_code, diag_desc = dept_cfg["diagnoses"][1]
        records.append(
            {
                "admission_id": f"ADM-{admission_counter}",
                "patient_id": f"PAT-{2600 + i}",
                "patient_age": 10 if dept_cfg["department"] == "Pediatrics" else int(rng.integers(30, 82)),
                "patient_gender": "M" if i % 2 == 0 else "F",
                "admission_date": adm_date.strftime("%Y-%m-%d"),
                "discharge_date": "",
                "department": dept_cfg["department"],
                "ward_name": bed_row["ward_name"],
                "bed_id": bed_row["bed_id"],
                "bed_type": bed_row["bed_type"],
                "diagnosis_code": diag_code,
                "diagnosis_description": diag_desc,
                "admission_type": "Emergency",
                "discharge_status": "Admitted",
            }
        )
        admission_counter += 1

    # 3) Add 5 stale/clerical missing discharge_date records (old admissions marked Discharged without date)
    for i in range(5):
        dept_cfg = DEPARTMENTS[(i + 2) % len(DEPARTMENTS)]
        dept_beds = beds_by_dept[dept_cfg["department"]]
        bed_row = dept_beds.iloc[(i + 5) % len(dept_beds)]
        adm_date = START_DATE + timedelta(days=30 + i * 25)
        diag_code, diag_desc = dept_cfg["diagnoses"][2]
        records.append(
            {
                "admission_id": f"ADM-{admission_counter}",
                "patient_id": f"PAT-{2700 + i}",
                "patient_age": int(rng.integers(25, 78)),
                "patient_gender": "F",
                "admission_date": adm_date.strftime("%Y-%m-%d"),
                "discharge_date": "",
                "department": dept_cfg["department"],
                "ward_name": bed_row["ward_name"],
                "bed_id": bed_row["bed_id"],
                "bed_type": bed_row["bed_type"],
                "diagnosis_code": diag_code,
                "diagnosis_description": diag_desc,
                "admission_type": "Elective",
                "discharge_status": "Discharged",
            }
        )
        admission_counter += 1

    # 4) Add 6 same-patient overlapping admissions (3 pairs)
    for i in range(3):
        dept_cfg = DEPARTMENTS[i]
        dept_beds = beds_by_dept[dept_cfg["department"]]
        adm_1 = START_DATE + timedelta(days=40 + i * 30)
        disc_1 = adm_1 + timedelta(days=5)
        adm_2 = adm_1 + timedelta(days=2)  # Overlaps with adm_1..disc_1
        disc_2 = adm_1 + timedelta(days=7)
        pid = f"PAT-OVERLAP-{i + 1}"
        diag_code, diag_desc = dept_cfg["diagnoses"][0]

        for idx, (a_dt, d_dt) in enumerate([(adm_1, disc_1), (adm_2, disc_2)]):
            bed_row = dept_beds.iloc[(i * 2 + idx) % len(dept_beds)]
            records.append(
                {
                    "admission_id": f"ADM-{admission_counter}",
                    "patient_id": pid,
                    "patient_age": 54 + i,
                    "patient_gender": "M",
                    "admission_date": a_dt.strftime("%Y-%m-%d"),
                    "discharge_date": d_dt.strftime("%Y-%m-%d"),
                    "department": dept_cfg["department"],
                    "ward_name": bed_row["ward_name"],
                    "bed_id": bed_row["bed_id"],
                    "bed_type": bed_row["bed_type"],
                    "diagnosis_code": diag_code,
                    "diagnosis_description": diag_desc,
                    "admission_type": "Emergency",
                    "discharge_status": "Discharged",
                }
            )
            admission_counter += 1

    # 5) Add 6 same-bed overlapping admissions (3 bed-conflict pairs, distinct patients)
    for i in range(3):
        dept_cfg = DEPARTMENTS[(i + 3) % len(DEPARTMENTS)]
        dept_beds = beds_by_dept[dept_cfg["department"]]
        shared_bed = dept_beds.iloc[0]
        adm_1 = START_DATE + timedelta(days=100 + i * 25)
        disc_1 = adm_1 + timedelta(days=6)
        adm_2 = adm_1 + timedelta(days=3)
        disc_2 = adm_1 + timedelta(days=8)
        diag_code, diag_desc = dept_cfg["diagnoses"][1]

        for idx, (a_dt, d_dt) in enumerate([(adm_1, disc_1), (adm_2, disc_2)]):
            records.append(
                {
                    "admission_id": f"ADM-{admission_counter}",
                    "patient_id": f"PAT-BEDCONF-{i}-{idx}",
                    "patient_age": 40 + i * 5 + idx,
                    "patient_gender": "F" if idx == 0 else "M",
                    "admission_date": a_dt.strftime("%Y-%m-%d"),
                    "discharge_date": d_dt.strftime("%Y-%m-%d"),
                    "department": dept_cfg["department"],
                    "ward_name": shared_bed["ward_name"],
                    "bed_id": shared_bed["bed_id"],
                    "bed_type": shared_bed["bed_type"],
                    "diagnosis_code": diag_code,
                    "diagnosis_description": diag_desc,
                    "admission_type": "Urgent",
                    "discharge_status": "Discharged",
                }
            )
            admission_counter += 1

    # 6) Add 3 inverted-date data entry errors (discharge_date < admission_date)
    for i in range(3):
        dept_cfg = DEPARTMENTS[i]
        dept_beds = beds_by_dept[dept_cfg["department"]]
        bed_row = dept_beds.iloc[-1]
        adm_date = START_DATE + timedelta(days=150 + i * 20)
        wrong_disc = adm_date - timedelta(days=2)
        diag_code, diag_desc = dept_cfg["diagnoses"][0]
        records.append(
            {
                "admission_id": f"ADM-{admission_counter}",
                "patient_id": f"PAT-TYPO-{i + 1}",
                "patient_age": 48 + i,
                "patient_gender": "M",
                "admission_date": adm_date.strftime("%Y-%m-%d"),
                "discharge_date": wrong_disc.strftime("%Y-%m-%d"),
                "department": dept_cfg["department"],
                "ward_name": bed_row["ward_name"],
                "bed_id": bed_row["bed_id"],
                "bed_type": bed_row["bed_type"],
                "diagnosis_code": diag_code,
                "diagnosis_description": diag_desc,
                "admission_type": "Elective",
                "discharge_status": "Discharged",
            }
        )
        admission_counter += 1

    df = pd.DataFrame(records)
    # Shuffle rows deterministically so edge cases are distributed across the CSV
    df = df.sample(frac=1.0, random_state=RANDOM_SEED).reset_index(drop=True)
    return df


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    raw_dir = project_root / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    beds_df = build_beds_master()
    admissions_df = generate_admissions(beds_df, target_rows=1800)

    beds_path = raw_dir / "hospital_beds_master.csv"
    admissions_path = raw_dir / "hospital_admissions_raw.csv"

    beds_df.to_csv(beds_path, index=False)
    admissions_df.to_csv(admissions_path, index=False)

    print(f"Generated {len(beds_df)} beds -> {beds_path}")
    print(f"Generated {len(admissions_df)} raw admissions -> {admissions_path}")


if __name__ == "__main__":
    main()
