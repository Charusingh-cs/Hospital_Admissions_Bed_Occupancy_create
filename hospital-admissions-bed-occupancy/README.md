# Hospital Admissions and Bed Occupancy Dashboard

An end-to-end **Data Analytics & Healthcare BI** project built with **Python (Pandas & NumPy)**, **Oracle SQL**, and **Power BI**.

This repository demonstrates how a hospital operations team transforms messy raw Electronic Health Record (EHR) admission logs into clean analytical tables, loads them into an Oracle relational database, and visualizes capacity KPIs in an interactive Power BI dashboard.

---

## Project Architecture

```text
  Raw CSVs (data/raw/)
         │
         ▼
  Python ETL & Quality Checks (python/clean_and_preprocess.py)
   ├─ Standardize text & mixed date formats
   ├─ Handle same-day discharges (LOS = 0, Bed-Day = 1)
   ├─ Handle missing discharge dates (Active vs. Imputed)
   └─ Detect & resolve overlapping patient/bed admissions
         │
         ├──────────────────────────────────────────┐
         ▼                                          ▼
  Cleaned CSVs (data/processed/)         Oracle SQL Scripts (oracle_sql/)
         │                                 ├─ create_tables.sql
         │                                 ├─ insert_data.sql
         ▼                                 ├─ views.sql
  Power BI Dashboard                       └─ queries.sql
  (powerbi/DASHBOARD_DESIGN.md)
```

---

## Folder Structure

```text
hospital-admissions-bed-occupancy/
├── data/
│   ├── raw/
│   │   ├── hospital_admissions_raw.csv       # 1,800 simulated raw hospital admissions
│   │   └── hospital_beds_master.csv          # 34 beds across 7 hospital departments
│   └── processed/
│       ├── hospital_admissions_cleaned.csv   # Cleaned admissions with quality flags & LOS
│       ├── hospital_beds_cleaned.csv         # Cleaned bed capacity dimension
│       ├── daily_bed_occupancy.csv           # Daily bed occupancy % per department
│       ├── department_kpis.csv               # Department-level summary KPIs
│       ├── monthly_admissions_kpis.csv       # Monthly admissions & occupancy summary
│       └── data_quality_report.csv           # Audit log of detected anomalies & fixes
├── python/
│   ├── generate_dataset.py                   # Generates reproducible raw CSVs
│   ├── clean_and_preprocess.py               # Cleaning, edge-case handling & KPI engine
│   ├── generate_oracle_inserts.py            # Generates Oracle insert_data.sql from CSVs
│   └── run_all.py                            # Single-command runner for full Python flow
├── tests/
│   └── test_pipeline.py                      # Automated unit & integration tests
├── oracle_sql/
│   ├── create_tables.sql                     # Oracle DDL (tables, constraints, indexes)
│   ├── insert_data.sql                       # Oracle DML inserts (synced with processed CSVs)
│   ├── views.sql                             # Analytical views for KPIs & occupancy
│   └── queries.sql                           # 8 business & data-quality SQL queries
├── powerbi/
│   ├── HospitalAdmissionsDashboard.pbip             # Power BI Project entry point (PBIP)
│   ├── HospitalAdmissionsDashboard.SemanticModel/   # TMDL semantic model bound to all 6 CSVs
│   ├── HospitalAdmissionsDashboard.Report/          # PBIR 16:9 dashboard + healthcare theme
│   ├── DASHBOARD_DESIGN.md                          # Open guide & Power BI Desktop blueprint
│   └── dax_measures.txt                             # Copy-paste DAX measures & hierarchies
├── requirements.txt
└── README.md
```

---

## How Edge Cases Are Handled (Beginner-Friendly Explanation)

Real hospital datasets are never perfect. This project explicitly handles four classic healthcare data challenges:

1. **Mixed Date Formats & Typos**
   - Raw EHR exports often mix `YYYY-MM-DD`, `YYYY/MM/DD`, and `DD-MM-YYYY`.
   - `parse_mixed_dates()` parses all formats consistently. Any impossible row where `discharge_date < admission_date` is flagged (`INVALID_INVERTED_DATES`) and quarantined (`exclude_from_kpi = 1`) so negative stays never corrupt Average Length of Stay (ALOS).
2. **Same-Day Discharges (`admission_date == discharge_date`)**
   - Calendar `los_days` is `0`, and `is_same_day_discharge = 1`.
   - For capacity math, `effective_bed_days` is set to `1` so same-day ER/observation visits are still counted as occupying a bed on their admission date.
3. **Missing Discharge Dates (`discharge_date` is blank)**
   - **Active Inpatients**: Patients with `discharge_status = 'Admitted'` near the snapshot date (`2026-11-30`) are marked `stay_status = 'Active'`. Their `discharge_date` stays `NULL`, and `effective_discharge_date` uses the snapshot date so they appear in live bed occupancy.
   - **Stale Clerical Missing Dates**: Older records marked `'Discharged'` without a date are flagged `Imputed_Discharge`, imputed using their department's median LOS for occupancy estimation, and excluded from clinical ALOS.
4. **Overlapping Admissions**
   - **Turnover Rule**: A new patient admitted on the exact day the previous patient was discharged is **normal turnover**, not an overlap (`start < prev_end`).
   - **Same-Patient Overlaps**: Duplicate/concurrent admissions for the same `patient_id` are flagged (`has_patient_overlap = 1`), and the secondary row is quarantined (`exclude_from_kpi = 1`) to avoid double-counting.
   - **Same-Bed Conflicts**: Two distinct patients assigned to the same `bed_id` on overlapping dates are flagged (`has_bed_overlap = 1`), while daily occupancy counts **distinct occupied beds** so Bed Occupancy % never falsely exceeds 100%.

---

## Quick Start: Running the Python Pipeline & Tests

1. **Install dependencies** (Python 3.10+ recommended):
   ```bash
   pip install -r requirements.txt
   ```
2. **Run the entire pipeline** (generates raw CSVs, cleans data, calculates KPIs, exports Power BI CSVs, and builds `oracle_sql/insert_data.sql`):
   ```bash
   python python/run_all.py
   ```
3. **Run automated tests**:
   ```bash
   python -m unittest discover -s tests -v
   ```

---

## Verified Python Output Summary

Running `python/clean_and_preprocess.py` on the generated dataset (`1,800` raw records, `34` beds across `7` departments over 12 months) produced:

- **KPI-Valid Admissions:** `1,794`
- **Overall Average Length of Stay (Discharged):** `3.79 days`
- **Overall Average Bed Occupancy %:** `54.92%`
- **Data Quality Detections:**
  - Same-Day Discharges: `86`
  - Active Inpatients (Missing Discharge): `24`
  - Stale Missing Discharges (Imputed): `5`
  - Same-Patient Overlapping Admissions: `6`
  - Same-Bed Overlapping Conflicts: `63`
  - Invalid / Inverted Dates: `3`

---

## Setting Up Oracle SQL

> **Note:** The SQL scripts follow Oracle SQL syntax (`VARCHAR2`, `NUMBER`, `TO_DATE`, `NVL`, `CREATE OR REPLACE VIEW`), and have not been executed against a live Oracle instance in this environment. Run them in **Oracle SQL Developer**, **SQL*Plus**, or **Oracle Live SQL** in this exact order:

1. `oracle_sql/create_tables.sql` — creates `DIM_DEPARTMENTS`, `DIM_BEDS`, `FACT_ADMISSIONS`, `FACT_DAILY_OCCUPANCY`, and indexes.
2. `oracle_sql/insert_data.sql` — loads all cleaned records into Oracle.
3. `oracle_sql/views.sql` — creates `VW_ADMISSIONS_KPI_VALID`, `VW_DEPARTMENT_KPIS`, `VW_MONTHLY_ADMISSIONS`, and `VW_DAILY_OCCUPANCY_SUMMARY`.
4. `oracle_sql/queries.sql` — run the 8 analytical queries to verify KPIs and audit reports.

---

## Opening the Power BI Dashboard

A Power BI Project (`powerbi/HospitalAdmissionsDashboard.pbip`) using **TMDL** and **PBIR** is pre-built and bound directly to all six CSVs in `data/processed/`:

1. Open **Power BI Desktop** (`2.160.1233.0` installed).
2. Ensure **Power BI Project (.pbip) save option** and **Store reports using enhanced metadata format (PBIR)** are enabled under **File -> Options and settings -> Options -> Preview features**.
3. Open `powerbi/HospitalAdmissionsDashboard.pbip` via **File -> Open report** and click **Refresh** if prompted.

For full model details and DAX formulas, see:
- [`powerbi/DASHBOARD_DESIGN.md`](powerbi/DASHBOARD_DESIGN.md)
- [`powerbi/dax_measures.txt`](powerbi/dax_measures.txt)
