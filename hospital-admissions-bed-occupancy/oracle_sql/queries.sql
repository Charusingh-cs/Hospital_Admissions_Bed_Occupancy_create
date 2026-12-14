-- =============================================================================
-- Hospital Admissions and Bed Occupancy Dashboard
-- File: oracle_sql/queries.sql
-- Purpose: Core analytical queries for KPI verification and hospital insights
-- =============================================================================

-- 1. Executive Hospital KPI Summary
SELECT
    COUNT(*)                                                      AS TOTAL_VALID_ADMISSIONS,
    COUNT(DISTINCT PATIENT_ID)                                    AS UNIQUE_PATIENTS,
    SUM(CASE WHEN STAY_STATUS = 'Active' THEN 1 ELSE 0 END)       AS ACTIVE_INPATIENTS,
    SUM(IS_SAME_DAY_DISCHARGE)                                    AS SAME_DAY_DISCHARGES,
    ROUND(AVG(CASE WHEN STAY_STATUS = 'Discharged' THEN LOS_DAYS END), 2)
                                                                  AS OVERALL_AVG_LOS_DAYS,
    (SELECT ROUND(AVG(HOSPITAL_OCCUPANCY_PCT), 2) FROM VW_DAILY_OCCUPANCY_SUMMARY)
                                                                  AS OVERALL_BED_OCCUPANCY_PCT
FROM VW_ADMISSIONS_KPI_VALID;

-- 2. Admissions and Average Length of Stay (ALOS) by Department
SELECT
    DEPARTMENT_NAME,
    TOTAL_BEDS,
    TOTAL_ADMISSIONS,
    ACTIVE_INPATIENTS,
    AVG_LOS_DAYS,
    AVG_EFFECTIVE_BED_DAYS,
    TOTAL_EFFECTIVE_BED_DAYS
FROM VW_DEPARTMENT_KPIS
ORDER BY TOTAL_ADMISSIONS DESC;

-- 3. Bed Occupancy Percentage by Department (Average & Peak)
SELECT
    DEPARTMENT_NAME,
    TOTAL_BEDS,
    AVG_DAILY_OCCUPIED_BEDS,
    AVG_BED_OCCUPANCY_PCT,
    PEAK_BED_OCCUPANCY_PCT
FROM VW_DEPARTMENT_KPIS
ORDER BY AVG_BED_OCCUPANCY_PCT DESC;

-- 4. Monthly Admissions Trend & Monthly Bed Occupancy Percentage
SELECT
    YEAR_MONTH,
    MONTH_NAME,
    TOTAL_ADMISSIONS,
    EMERGENCY_ADMISSIONS,
    ELECTIVE_ADMISSIONS,
    URGENT_ADMISSIONS,
    AVG_LOS_DAYS,
    AVG_BED_OCCUPANCY_PCT
FROM VW_MONTHLY_ADMISSIONS
ORDER BY YEAR_MONTH;

-- 5. Same-Day Discharge Analysis by Department
SELECT
    DEPARTMENT_NAME,
    TOTAL_ADMISSIONS,
    SAME_DAY_DISCHARGES,
    SAME_DAY_DISCHARGE_PCT
FROM VW_DEPARTMENT_KPIS
ORDER BY SAME_DAY_DISCHARGE_PCT DESC;

-- 6. Currently Admitted Patients (Missing Discharge Date / Active Inpatients)
SELECT
    ADMISSION_ID,
    PATIENT_ID,
    DEPARTMENT_NAME,
    WARD_NAME,
    BED_ID,
    ADMISSION_DATE,
    EFFECTIVE_DISCHARGE_DATE AS SNAPSHOT_DATE,
    LOS_DAYS                 AS CURRENT_LOS_DAYS,
    DIAGNOSIS_DESCRIPTION
FROM FACT_ADMISSIONS
WHERE STAY_STATUS = 'Active'
ORDER BY DEPARTMENT_NAME, ADMISSION_DATE;

-- 7. Data Quality Audit Summary (Overlaps, Imputed Missing Discharges, Date Errors)
SELECT
    DATA_QUALITY_FLAG,
    STAY_STATUS,
    EXCLUDE_FROM_KPI,
    COUNT(*) AS RECORD_COUNT
FROM FACT_ADMISSIONS
GROUP BY DATA_QUALITY_FLAG, STAY_STATUS, EXCLUDE_FROM_KPI
ORDER BY RECORD_COUNT DESC;

-- 8. Top 10 Diagnoses by Admission Volume and ALOS
SELECT *
FROM (
    SELECT
        DIAGNOSIS_CODE,
        DIAGNOSIS_DESCRIPTION,
        DEPARTMENT_NAME,
        COUNT(*) AS ADMISSION_COUNT,
        ROUND(AVG(CASE WHEN STAY_STATUS = 'Discharged' THEN LOS_DAYS END), 2) AS AVG_LOS_DAYS
    FROM VW_ADMISSIONS_KPI_VALID
    GROUP BY DIAGNOSIS_CODE, DIAGNOSIS_DESCRIPTION, DEPARTMENT_NAME
    ORDER BY ADMISSION_COUNT DESC
)
WHERE ROWNUM <= 10;
