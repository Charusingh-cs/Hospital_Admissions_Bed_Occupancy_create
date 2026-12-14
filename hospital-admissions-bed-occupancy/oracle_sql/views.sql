-- =============================================================================
-- Hospital Admissions and Bed Occupancy Dashboard
-- File: oracle_sql/views.sql
-- Purpose: Reusable analytical views for reporting and BI tools
-- =============================================================================

-- 1. Enriched, KPI-valid Admissions View
CREATE OR REPLACE VIEW VW_ADMISSIONS_KPI_VALID AS
SELECT
    a.ADMISSION_ID,
    a.PATIENT_ID,
    a.PATIENT_AGE,
    a.PATIENT_GENDER,
    a.ADMISSION_DATE,
    a.DISCHARGE_DATE,
    a.EFFECTIVE_DISCHARGE_DATE,
    TO_NUMBER(TO_CHAR(a.ADMISSION_DATE, 'YYYY'))       AS ADMISSION_YEAR,
    TO_CHAR(a.ADMISSION_DATE, 'YYYY-MM')               AS ADMISSION_MONTH,
    TO_CHAR(a.ADMISSION_DATE, 'Mon YYYY')              AS ADMISSION_MONTH_NAME,
    TO_CHAR(a.ADMISSION_DATE, 'YYYY-"Q"Q')             AS ADMISSION_QUARTER,
    a.DEPARTMENT_NAME,
    a.WARD_NAME,
    a.BED_ID,
    a.BED_TYPE,
    a.DIAGNOSIS_CODE,
    a.DIAGNOSIS_DESCRIPTION,
    a.ADMISSION_TYPE,
    a.DISCHARGE_STATUS,
    a.STAY_STATUS,
    a.LOS_DAYS,
    a.EFFECTIVE_BED_DAYS,
    a.IS_SAME_DAY_DISCHARGE,
    a.IS_MISSING_DISCHARGE,
    a.HAS_BED_OVERLAP,
    a.DATA_QUALITY_FLAG
FROM FACT_ADMISSIONS a
WHERE a.EXCLUDE_FROM_KPI = 0;

-- 2. Department KPI Summary View (Admissions, ALOS, Bed Occupancy %)
CREATE OR REPLACE VIEW VW_DEPARTMENT_KPIS AS
WITH adm_agg AS (
    SELECT
        DEPARTMENT_NAME,
        COUNT(*)                                                      AS TOTAL_ADMISSIONS,
        COUNT(DISTINCT PATIENT_ID)                                    AS UNIQUE_PATIENTS,
        SUM(CASE WHEN STAY_STATUS = 'Active' THEN 1 ELSE 0 END)       AS ACTIVE_INPATIENTS,
        SUM(IS_SAME_DAY_DISCHARGE)                                    AS SAME_DAY_DISCHARGES,
        ROUND(AVG(CASE WHEN STAY_STATUS = 'Discharged' THEN LOS_DAYS END), 2)
                                                                      AS AVG_LOS_DAYS,
        ROUND(AVG(CASE WHEN STAY_STATUS = 'Discharged' THEN EFFECTIVE_BED_DAYS END), 2)
                                                                      AS AVG_EFFECTIVE_BED_DAYS,
        SUM(EFFECTIVE_BED_DAYS)                                       AS TOTAL_EFFECTIVE_BED_DAYS
    FROM VW_ADMISSIONS_KPI_VALID
    GROUP BY DEPARTMENT_NAME
),
occ_agg AS (
    SELECT
        DEPARTMENT_NAME,
        ROUND(AVG(OCCUPIED_BEDS), 2)     AS AVG_DAILY_OCCUPIED_BEDS,
        ROUND(AVG(BED_OCCUPANCY_PCT), 2) AS AVG_BED_OCCUPANCY_PCT,
        MAX(BED_OCCUPANCY_PCT)           AS PEAK_BED_OCCUPANCY_PCT
    FROM FACT_DAILY_OCCUPANCY
    GROUP BY DEPARTMENT_NAME
)
SELECT
    d.DEPARTMENT_NAME,
    d.TOTAL_BEDS,
    NVL(a.TOTAL_ADMISSIONS, 0)                                         AS TOTAL_ADMISSIONS,
    NVL(a.UNIQUE_PATIENTS, 0)                                          AS UNIQUE_PATIENTS,
    NVL(a.ACTIVE_INPATIENTS, 0)                                        AS ACTIVE_INPATIENTS,
    NVL(a.SAME_DAY_DISCHARGES, 0)                                      AS SAME_DAY_DISCHARGES,
    ROUND(NVL(a.SAME_DAY_DISCHARGES, 0) * 100.0 / NULLIF(a.TOTAL_ADMISSIONS, 0), 2)
                                                                       AS SAME_DAY_DISCHARGE_PCT,
    a.AVG_LOS_DAYS,
    a.AVG_EFFECTIVE_BED_DAYS,
    NVL(a.TOTAL_EFFECTIVE_BED_DAYS, 0)                                 AS TOTAL_EFFECTIVE_BED_DAYS,
    NVL(o.AVG_DAILY_OCCUPIED_BEDS, 0)                                  AS AVG_DAILY_OCCUPIED_BEDS,
    NVL(o.AVG_BED_OCCUPANCY_PCT, 0)                                    AS AVG_BED_OCCUPANCY_PCT,
    NVL(o.PEAK_BED_OCCUPANCY_PCT, 0)                                   AS PEAK_BED_OCCUPANCY_PCT
FROM DIM_DEPARTMENTS d
LEFT JOIN adm_agg a ON d.DEPARTMENT_NAME = a.DEPARTMENT_NAME
LEFT JOIN occ_agg o ON d.DEPARTMENT_NAME = o.DEPARTMENT_NAME;

-- 3. Monthly Admissions & Occupancy Trend View
CREATE OR REPLACE VIEW VW_MONTHLY_ADMISSIONS AS
WITH monthly_adm AS (
    SELECT
        ADMISSION_MONTH                                                AS YEAR_MONTH,
        ADMISSION_MONTH_NAME                                           AS MONTH_NAME,
        COUNT(*)                                                       AS TOTAL_ADMISSIONS,
        SUM(CASE WHEN ADMISSION_TYPE = 'Emergency' THEN 1 ELSE 0 END)  AS EMERGENCY_ADMISSIONS,
        SUM(CASE WHEN ADMISSION_TYPE = 'Elective' THEN 1 ELSE 0 END)   AS ELECTIVE_ADMISSIONS,
        SUM(CASE WHEN ADMISSION_TYPE = 'Urgent' THEN 1 ELSE 0 END)     AS URGENT_ADMISSIONS,
        SUM(IS_SAME_DAY_DISCHARGE)                                     AS SAME_DAY_DISCHARGES,
        ROUND(AVG(CASE WHEN STAY_STATUS = 'Discharged' THEN LOS_DAYS END), 2)
                                                                       AS AVG_LOS_DAYS
    FROM VW_ADMISSIONS_KPI_VALID
    GROUP BY ADMISSION_MONTH, ADMISSION_MONTH_NAME
),
monthly_occ AS (
    SELECT
        TO_CHAR(OCCUPANCY_DATE, 'YYYY-MM') AS YEAR_MONTH,
        ROUND(AVG(BED_OCCUPANCY_PCT), 2)   AS AVG_BED_OCCUPANCY_PCT
    FROM FACT_DAILY_OCCUPANCY
    GROUP BY TO_CHAR(OCCUPANCY_DATE, 'YYYY-MM')
)
SELECT
    m.YEAR_MONTH,
    m.MONTH_NAME,
    m.TOTAL_ADMISSIONS,
    m.EMERGENCY_ADMISSIONS,
    m.ELECTIVE_ADMISSIONS,
    m.URGENT_ADMISSIONS,
    m.SAME_DAY_DISCHARGES,
    m.AVG_LOS_DAYS,
    NVL(o.AVG_BED_OCCUPANCY_PCT, 0) AS AVG_BED_OCCUPANCY_PCT
FROM monthly_adm m
LEFT JOIN monthly_occ o ON m.YEAR_MONTH = o.YEAR_MONTH;

-- 4. Hospital-Wide Daily Bed Occupancy View
CREATE OR REPLACE VIEW VW_DAILY_OCCUPANCY_SUMMARY AS
SELECT
    OCCUPANCY_DATE,
    TO_CHAR(OCCUPANCY_DATE, 'YYYY-MM')                                 AS YEAR_MONTH,
    SUM(TOTAL_BEDS)                                                    AS HOSPITAL_TOTAL_BEDS,
    SUM(OCCUPIED_BEDS)                                                 AS HOSPITAL_OCCUPIED_BEDS,
    SUM(AVAILABLE_BEDS)                                                AS HOSPITAL_AVAILABLE_BEDS,
    ROUND(SUM(OCCUPIED_BEDS) * 100.0 / NULLIF(SUM(TOTAL_BEDS), 0), 2)  AS HOSPITAL_OCCUPANCY_PCT
FROM FACT_DAILY_OCCUPANCY
GROUP BY OCCUPANCY_DATE;
