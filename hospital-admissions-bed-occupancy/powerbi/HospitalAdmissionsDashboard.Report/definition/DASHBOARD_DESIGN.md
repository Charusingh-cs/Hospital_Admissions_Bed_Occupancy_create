# Power BI Dashboard Design & Open Guide

**Project:** Hospital Admissions and Bed Occupancy Dashboard  
**Generated Power BI Project:** `powerbi/HospitalAdmissionsDashboard.pbip`  
**Data Source Folder:** `data/processed/`

---

## 0. How to Open the Generated Dashboard in Power BI Desktop

A complete **Power BI Project (`.pbip`)** using **TMDL** (`HospitalAdmissionsDashboard.SemanticModel`) and **PBIR** (`HospitalAdmissionsDashboard.Report`) has been generated for your installed **Power BI Desktop (2.160.1233.0)**.

1. Launch **Power BI Desktop**.
2. Go to **File -> Options and settings -> Options -> Preview features** and confirm **Power BI Project (.pbip) save option** and **Store reports using enhanced metadata format (PBIR)** are enabled (restart Power BI Desktop if you just turned them on).
3. Click **File -> Open report -> Browse this device** (or double-click the file in Windows Explorer) and open:
   `C:\Users\Charu\.gemini\antigravity\scratch\hospital-admissions-bed-occupancy\powerbi\HospitalAdmissionsDashboard.pbip`
4. If Power BI prompts you to approve data sources or refresh the 6 local CSV files, click **Refresh** (or **Load** / **Apply changes**).
5. You will see the **16:9 (`1280 x 720`) Navy-Blue & Light-Blue Healthcare Dashboard** with:
   - **Header Banner** + **Department** and **Admission Month** dropdown slicers
   - **4 KPI Cards:** Total Admissions (`1,794`), Average Length of Stay (`3.79 days`), Bed Occupancy Percentage (`55.37%`), Total Hospital Beds (`34`)
   - **4 Charts:** Department-wise Bed Occupancy (%), Monthly Admissions Volume, Daily Bed Occupancy Trend (%), and Data Quality Issues Detected (Record Count)

---

## 1. Data Loading (Get Data)

1. Open **Power BI Desktop**.
2. Click **Get Data -> Text/CSV** and import these processed files from `data/processed/`:
   - `hospital_admissions_cleaned.csv` (rename query to **`Admissions`**)
   - `daily_bed_occupancy.csv` (rename query to **`DailyOccupancy`**)
   - `hospital_beds_cleaned.csv` (rename query to **`DimBeds`**)
   - `data_quality_report.csv` (rename query to **`DataQualityReport`**)
3. Verify data types in Power Query Editor:
   - `Admissions[admission_date]`, `discharge_date`, `effective_discharge_date` -> **Date**
   - `DailyOccupancy[occupancy_date]` -> **Date**
   - Numeric columns (`los_days`, `effective_bed_days`, `occupied_beds`, `total_beds`, `bed_occupancy_pct`) -> **Whole Number** / **Decimal Number**
4. Click **Close & Apply**.

---

## 2. Star Schema Data Model & Relationships

Create the two calculated dimension tables (`DimDate` and `DimDepartment`) from `powerbi/dax_measures.txt` via **Modeling -> New Table**, then configure these **1-to-Many (`1:*`) single-direction** relationships in **Model View**:

| From Table (Dimension - `1`) | To Table (Fact - `*`) | Join Column |
|---|---|---|
| `DimDate[Date]` | `Admissions[admission_date]` | Date -> `admission_date` |
| `DimDate[Date]` | `DailyOccupancy[occupancy_date]` | Date -> `occupancy_date` |
| `DimDepartment[department]` | `Admissions[department]` | `department` -> `department` |
| `DimDepartment[department]` | `DailyOccupancy[department]` | `department` -> `department` |
| `DimDepartment[department]` | `DimBeds[department]` | `department` -> `department` |
| `DimBeds[bed_id]` | `Admissions[bed_id]` | `bed_id` -> `bed_id` |

Also sort `DimDate[MonthName]` by `DimDate[YearMonth]` so months appear in chronological order (`Dec 2025`, `Jan 2026`, ..., `Nov 2026`) rather than alphabetical order!

---

## 3. Hierarchies for Drill-Down

1. **Calendar Hierarchy** (on `DimDate`):
   - Right-click `DimDate[Year]` -> **Create hierarchy** -> rename to `Calendar Hierarchy`.
   - Add `YearQuarter` -> `MonthName` -> `Date` in order.
2. **Hospital Facility Hierarchy** (on `Admissions` or `DimBeds`):
   - Create hierarchy `Facility Hierarchy`: `department` -> `ward_name` -> `bed_id`.

---

## 4. Dashboard Layout (2 Pages)

### Page 1: Executive Admissions & Bed Occupancy Overview

```text
+------------------------------------------------------------------------------+
|  HOSPITAL ADMISSIONS & BED OCCUPANCY DASHBOARD                               |
|  [Department Slicer]   [Month (Year-Month) Slicer]   [Admission Type Slicer] |
+---------------+---------------+---------------+--------------+---------------+
| Total         | Avg Length of | Bed           | Active       | Same-Day      |
| Admissions    | Stay (ALOS)   | Occupancy %   | Inpatients   | Discharge %   |
| (KPI Card)    | (KPI Card)    | (KPI Card)    | (KPI Card)   | (KPI Card)    |
+---------------+---------------+---------------+--------------+---------------+
| Monthly Admissions & Bed Occupancy % Trend   | Admissions by Department      |
| (Line & Clustered Column Chart)              | (Clustered Bar Chart)         |
| Axis: Calendar Hierarchy (Drill-Down!)       | Axis: Facility Hierarchy      |
| Columns: Total Admissions                    | (Dept -> Ward -> Bed Drill!)  |
| Line: Bed Occupancy %                        | Values: Total Admissions      |
+----------------------------------------------+-------------------------------+
| Bed Occupancy % by Department                | Top Diagnoses & ALOS          |
| (Clustered Bar Chart + 85% Target Line)      | (Table / Matrix Visual)       |
| Axis: DimDepartment[department]              | Diagnosis, Dept, Admissions,  |
| Values: Bed Occupancy %                      | Avg Length of Stay (Days)     |
+----------------------------------------------+-------------------------------+
```

#### Visual Configuration Details
- **Top Slicers (sync across pages):**
  1. **Department Slicer**: `DimDepartment[department]` (Dropdown or Tile style, Multi-select enabled).
  2. **Month Slicer**: `DimDate[MonthName]` (Dropdown style, sorted by `YearMonth`).
  3. **Admission Type Slicer** (optional): `Admissions[admission_type]` (`Emergency`, `Elective`, `Urgent`, `Observation`).
- **5 KPI Cards:**
  - `Total Admissions`
  - `Avg Length of Stay (Days)` (format `0.00 "days"`)
  - `Bed Occupancy %` (format `0.0%`)
  - `Active Inpatients`
  - `Same-Day Discharge %` (format `0.0%`)
- **Chart 1 — Monthly Admissions & Bed Occupancy % (Combo Chart):**
  - X-axis: `Calendar Hierarchy` (`Year` -> `YearQuarter` -> `MonthName` -> `Date`)
  - Column Y-axis: `[Total Admissions]`
  - Line Y-axis: `[Bed Occupancy %]`
  - Enable **Drill Mode** (down-arrow icon in visual header) so users can click a quarter or month to drill down to daily bed occupancy!
- **Chart 2 — Admissions by Department (Clustered Bar Chart with Drill-Down):**
  - Y-axis: `Facility Hierarchy` (`department` -> `ward_name` -> `bed_id`)
  - X-axis: `[Total Admissions]`
  - Tooltip: Add `[Avg Length of Stay (Days)]`, `[Active Inpatients]`, `[Bed Occupancy %]`.
- **Chart 3 — Bed Occupancy % by Department (Clustered Bar Chart):**
  - Y-axis: `DimDepartment[department]`
  - X-axis: `[Bed Occupancy %]`
  - Analytics pane -> Add **Constant Line** at `0.85` (85% high-utilization warning threshold).
  - Conditional formatting on bars: `< 60%` Soft Blue, `60%–80%` Teal/Green, `> 80%` Amber/Red.
- **Chart 4 — Top Diagnoses Matrix:**
  - Rows: `Admissions[diagnosis_description]`, `Admissions[department]`
  - Values: `[Total Admissions]`, `[Avg Length of Stay (Days)]`, `[Same-Day Discharge %]`

---

### Page 2: Data Quality & Operational Exceptions

- **KPI Cards:** `Quarantined Overlap Rows`, `Bed Conflict Admissions`, `Same-Day Discharges`, `Active Inpatients`
- **Table 1:** `DataQualityReport` (`check_name`, `severity`, `affected_records`, `resolution_applied`)
- **Table 2:** Filtered `Admissions` table showing rows where `data_quality_flag <> "VALID"` so operations teams can inspect overlapping bed bookings, active stays, and imputed missing discharge dates.
