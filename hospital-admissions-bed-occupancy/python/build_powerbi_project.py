"""Generate a Power BI Project (.pbip) using TMDL + PBIR from the 6 processed CSVs.

This script reads the existing CSV schemas in data/processed/ (without modifying
or deleting any CSV file) and generates:
  - powerbi/HospitalAdmissionsDashboard.pbip
  - powerbi/HospitalAdmissionsDashboard.SemanticModel/ (TMDL model + M queries)
  - powerbi/HospitalAdmissionsDashboard.Report/        (PBIR 16:9 report + theme)
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
POWERBI_DIR = PROJECT_ROOT / "powerbi"

PBIP_NAME = "HospitalAdmissionsDashboard"
SM_DIR = POWERBI_DIR / f"{PBIP_NAME}.SemanticModel"
RPT_DIR = POWERBI_DIR / f"{PBIP_NAME}.Report"

# Deterministic UUID namespace so regenerated PBIP artifacts stay diff-friendly
_NS = uuid.UUID("a3f7d2b0-9c41-4e8b-a1d5-202612150001")


def _uid(key: str) -> str:
    return str(uuid.uuid5(_NS, key))


def _hex20(key: str) -> str:
    return uuid.uuid5(_NS, key).hex[:20]


def _csv_path_str(filename: str) -> str:
    return str((PROCESSED_DIR / filename).resolve())


def _m_csv_source(filename: str, columns_meta: list[tuple[str, str]]) -> str:
    """Build a Power Query M expression that loads a processed CSV cleanly."""
    path_escaped = _csv_path_str(filename).replace('"', '""')
    col_count = len(columns_meta)
    type_pairs = ", ".join(f'{{"{col}", {mtype}}}' for col, mtype in columns_meta)
    lines = [
        "\t\t\t\tlet",
        f'\t\t\t\t    Source = Csv.Document(File.Contents("{path_escaped}"), [Delimiter=",", Columns={col_count}, Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
        '\t\t\t\t    PromotedHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),',
        f'\t\t\t\t    ChangedType = Table.TransformColumnTypes(PromotedHeaders, {{{type_pairs}}}, "en-US")',
        "\t\t\t\tin",
        "\t\t\t\t    ChangedType",
    ]
    return "\n".join(lines)


def _format_tmdl_column(
    name: str,
    tmdl_type: str,
    summarize_by: str = "none",
    format_string: str | None = None,
    sort_by: str | None = None,
    is_date: bool = False,
) -> str:
    col_ref = f"'{name}'" if " " in name else name
    parts = [
        f"\tcolumn {col_ref}",
        f"\t\tdataType: {tmdl_type}",
    ]
    if format_string:
        parts.append(f"\t\tformatString: {format_string}")
    parts.extend(
        [
            f"\t\tlineageTag: {_uid('col:' + name + ':' + tmdl_type)}",
            f"\t\tsummarizeBy: {summarize_by}",
            f"\t\tsourceColumn: {name}",
        ]
    )
    if sort_by:
        parts.append(f"\t\tsortByColumn: {sort_by}")
    if is_date:
        parts.append("")
        parts.append("\t\tannotation UnderlyingDateTimeDataType = Date")
    parts.append("")
    return "\n".join(parts)


def _format_tmdl_measure(
    table_name: str,
    measure_name: str,
    dax_expr: str,
    format_string: str,
) -> str:
    return "\n".join(
        [
            f"\tmeasure '{measure_name}' = {dax_expr}",
            f"\t\tformatString: {format_string}",
            f"\t\tlineageTag: {_uid('measure:' + table_name + ':' + measure_name)}",
            "",
        ]
    )


def build_semantic_model() -> None:
    """Create the TMDL semantic model referencing all 6 processed CSV files."""
    def_dir = SM_DIR / "definition"
    tables_dir = def_dir / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)

    # Verify all 6 source CSVs exist before writing model
    expected_csvs = [
        "hospital_admissions_cleaned.csv",
        "hospital_beds_cleaned.csv",
        "daily_bed_occupancy.csv",
        "department_kpis.csv",
        "monthly_admissions_kpis.csv",
        "data_quality_report.csv",
    ]
    for csv_name in expected_csvs:
        if not (PROCESSED_DIR / csv_name).exists():
            raise FileNotFoundError(f"Missing required CSV: {PROCESSED_DIR / csv_name}")

    # 1. definition.pbism
    (SM_DIR / "definition.pbism").write_text(
        json.dumps(
            {
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
                "version": "4.2",
                "settings": {},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 2. database.tmdl
    (def_dir / "database.tmdl").write_text(
        "database\n\tcompatibilityLevel: 1567\n",
        encoding="utf-8",
    )

    # 3. model.tmdl
    table_names = [
        "Admissions",
        "HospitalBeds",
        "DailyOccupancy",
        "DepartmentKPIs",
        "MonthlyKPIs",
        "DataQualityReport",
    ]
    model_lines = [
        "model Model",
        "\tculture: en-US",
        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tsourceQueryCulture: en-US",
        "\tdataAccessOptions",
        "\t\tlegacyRedirects",
        "\t\treturnErrorValuesAsNull",
        "",
        f'\tannotation PBI_QueryOrder = {json.dumps(table_names)}',
        "\tannotation __PBI_TimeIntelligenceEnabled = 0",
        "",
    ]
    for tbl in table_names:
        model_lines.append(f"ref table {tbl}")
    model_lines.append("")
    (def_dir / "model.tmdl").write_text("\n".join(model_lines), encoding="utf-8")

    # 4. relationships.tmdl (clean star-schema with no ambiguous diamond paths)
    rels = [
        ("Admissions.department", "DepartmentKPIs.department", True),
        ("DailyOccupancy.department", "DepartmentKPIs.department", True),
        ("HospitalBeds.department", "DepartmentKPIs.department", True),
        ("Admissions.bed_id", "HospitalBeds.bed_id", False),
        ("Admissions.admission_month", "MonthlyKPIs.year_month", True),
        ("DailyOccupancy.year_month", "MonthlyKPIs.year_month", True),
    ]
    rel_lines: list[str] = []
    for from_col, to_col, is_active in rels:
        rel_lines.append(f"relationship {_uid('rel:' + from_col + '->' + to_col)}")
        rel_lines.append(f"\tfromColumn: {from_col}")
        rel_lines.append(f"\ttoColumn: {to_col}")
        if not is_active:
            rel_lines.append("\tisActive: false")
        rel_lines.append("")
    (def_dir / "relationships.tmdl").write_text("\n".join(rel_lines), encoding="utf-8")

    # 5. Table definitions (all 6 processed CSV files)
    # 5a. Admissions (hospital_admissions_cleaned.csv)
    adm_cols = [
        ("admission_id", "string", "text", "none", None, None, False),
        ("patient_id", "string", "text", "none", None, None, False),
        ("patient_age", "int64", "Int64.Type", "none", "0", None, False),
        ("patient_gender", "string", "text", "none", None, None, False),
        ("admission_date", "dateTime", "type date", "none", "yyyy-mm-dd", None, True),
        ("discharge_date", "dateTime", "type date", "none", "yyyy-mm-dd", None, True),
        ("department", "string", "text", "none", None, None, False),
        ("ward_name", "string", "text", "none", None, None, False),
        ("bed_id", "string", "text", "none", None, None, False),
        ("bed_type", "string", "text", "none", None, None, False),
        ("diagnosis_code", "string", "text", "none", None, None, False),
        ("diagnosis_description", "string", "text", "none", None, None, False),
        ("admission_type", "string", "text", "none", None, None, False),
        ("discharge_status", "string", "text", "none", None, None, False),
        ("is_missing_discharge", "int64", "Int64.Type", "sum", "0", None, False),
        ("stay_status", "string", "text", "none", None, None, False),
        ("effective_discharge_date", "dateTime", "type date", "none", "yyyy-mm-dd", None, True),
        ("is_same_day_discharge", "int64", "Int64.Type", "sum", "0", None, False),
        ("los_days", "double", "type number", "average", "0.00", None, False),
        ("effective_bed_days", "double", "type number", "sum", "0.00", None, False),
        ("has_patient_overlap", "int64", "Int64.Type", "sum", "0", None, False),
        ("has_bed_overlap", "int64", "Int64.Type", "sum", "0", None, False),
        ("exclude_from_kpi", "int64", "Int64.Type", "sum", "0", None, False),
        ("data_quality_flag", "string", "text", "none", None, None, False),
        ("overlap_resolution_action", "string", "text", "none", None, None, False),
        ("admission_year", "int64", "Int64.Type", "none", "0", None, False),
        ("admission_month_num", "int64", "Int64.Type", "none", "0", None, False),
        ("admission_month", "string", "text", "none", None, None, False),
        ("admission_month_name", "string", "text", "none", None, "admission_month", False),
        ("admission_quarter", "string", "text", "none", None, None, False),
    ]
    adm_measures = [
        (
            "Total Admissions",
            'CALCULATE(COUNTROWS(Admissions), Admissions[exclude_from_kpi] = 0)',
            "#,0",
        ),
        (
            "Average Length of Stay",
            'CALCULATE(AVERAGE(Admissions[los_days]), Admissions[exclude_from_kpi] = 0, Admissions[stay_status] = "Discharged")',
            '0.00 "days"',
        ),
        (
            "Active Inpatients",
            'CALCULATE(COUNTROWS(Admissions), Admissions[exclude_from_kpi] = 0, Admissions[stay_status] = "Active")',
            "#,0",
        ),
        (
            "Same-Day Discharges",
            'CALCULATE(COUNTROWS(Admissions), Admissions[exclude_from_kpi] = 0, Admissions[is_same_day_discharge] = 1)',
            "#,0",
        ),
    ]
    _write_table_tmdl(
        tables_dir / "Admissions.tmdl",
        "Admissions",
        "hospital_admissions_cleaned.csv",
        adm_cols,
        adm_measures,
    )

    # 5b. HospitalBeds (hospital_beds_cleaned.csv)
    beds_cols = [
        ("bed_id", "string", "text", "none", None, None, False),
        ("department", "string", "text", "none", None, None, False),
        ("ward_name", "string", "text", "none", None, None, False),
        ("bed_type", "string", "text", "none", None, None, False),
        ("is_active", "int64", "Int64.Type", "sum", "0", None, False),
    ]
    beds_measures = [
        (
            "Total Beds",
            "CALCULATE(COUNTROWS(HospitalBeds), HospitalBeds[is_active] = 1)",
            "#,0",
        ),
    ]
    _write_table_tmdl(
        tables_dir / "HospitalBeds.tmdl",
        "HospitalBeds",
        "hospital_beds_cleaned.csv",
        beds_cols,
        beds_measures,
    )

    # 5c. DailyOccupancy (daily_bed_occupancy.csv)
    daily_cols = [
        ("occupancy_date", "dateTime", "type date", "none", "yyyy-mm-dd", None, True),
        ("department", "string", "text", "none", None, None, False),
        ("occupied_beds", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("bed_assignments", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("total_beds", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("available_beds", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("bed_occupancy_pct", "double", "type number", "average", "0.00", None, False),
        ("year_month", "string", "text", "none", None, None, False),
        ("month_name", "string", "text", "none", None, "year_month", False),
    ]
    daily_measures = [
        (
            "Bed Occupancy Percentage",
            "DIVIDE(SUM(DailyOccupancy[occupied_beds]), SUM(DailyOccupancy[total_beds]), 0)",
            "0.0%",
        ),
        (
            "Avg Occupied Beds",
            "AVERAGE(DailyOccupancy[occupied_beds])",
            "0.0",
        ),
    ]
    _write_table_tmdl(
        tables_dir / "DailyOccupancy.tmdl",
        "DailyOccupancy",
        "daily_bed_occupancy.csv",
        daily_cols,
        daily_measures,
    )

    # 5d. DepartmentKPIs (department_kpis.csv)
    dept_cols = [
        ("department", "string", "text", "none", None, None, False),
        ("total_admissions", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("unique_patients", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("active_inpatients", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("same_day_discharges", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("total_effective_bed_days", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("completed_discharges", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("avg_los_days", "double", "type number", "average", "0.00", None, False),
        ("median_los_days", "double", "type number", "average", "0.0", None, False),
        ("avg_effective_bed_days", "double", "type number", "average", "0.00", None, False),
        ("total_beds", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("avg_daily_occupied_beds", "double", "type number", "average", "0.00", None, False),
        ("avg_bed_occupancy_pct", "double", "type number", "average", "0.00", None, False),
        ("peak_bed_occupancy_pct", "double", "type number", "max", "0.00", None, False),
        ("same_day_discharge_pct", "double", "type number", "average", "0.00", None, False),
    ]
    _write_table_tmdl(
        tables_dir / "DepartmentKPIs.tmdl",
        "DepartmentKPIs",
        "department_kpis.csv",
        dept_cols,
        [],
    )

    # 5e. MonthlyKPIs (monthly_admissions_kpis.csv)
    monthly_cols = [
        ("year_month", "string", "text", "none", None, None, False),
        ("month_name", "string", "text", "none", None, "year_month", False),
        ("total_admissions", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("emergency_admissions", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("elective_admissions", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("urgent_admissions", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("observation_admissions", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("same_day_discharges", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("avg_los_days", "double", "type number", "average", "0.00", None, False),
        ("avg_effective_bed_days", "double", "type number", "average", "0.00", None, False),
        ("avg_bed_occupancy_pct", "double", "type number", "average", "0.00", None, False),
        ("avg_daily_occupied_beds", "double", "type number", "average", "0.00", None, False),
    ]
    _write_table_tmdl(
        tables_dir / "MonthlyKPIs.tmdl",
        "MonthlyKPIs",
        "monthly_admissions_kpis.csv",
        monthly_cols,
        [],
    )

    # 5f. DataQualityReport (data_quality_report.csv)
    dq_cols = [
        ("check_name", "string", "text", "none", None, None, False),
        ("severity", "string", "text", "none", None, None, False),
        ("affected_records", "int64", "Int64.Type", "sum", "#,0", None, False),
        ("resolution_applied", "string", "text", "none", None, None, False),
        ("sample_admission_ids", "string", "text", "none", None, None, False),
    ]
    dq_measures = [
        (
            "Affected Records Count",
            "SUM(DataQualityReport[affected_records])",
            "#,0",
        ),
    ]
    _write_table_tmdl(
        tables_dir / "DataQualityReport.tmdl",
        "DataQualityReport",
        "data_quality_report.csv",
        dq_cols,
        dq_measures,
    )


def _write_table_tmdl(
    out_path: Path,
    table_name: str,
    csv_filename: str,
    cols_spec: list[tuple[str, str, str, str, str | None, str | None, bool]],
    measures_spec: list[tuple[str, str, str]],
) -> None:
    lines = [
        f"table {table_name}",
        f"\tlineageTag: {_uid('table:' + table_name)}",
        "",
    ]
    for m_name, m_expr, m_fmt in measures_spec:
        lines.append(_format_tmdl_measure(table_name, m_name, m_expr, m_fmt))

    for col_name, tmdl_type, _m_type, summ, fmt, sort_by, is_date in cols_spec:
        lines.append(
            _format_tmdl_column(
                name=col_name,
                tmdl_type=tmdl_type,
                summarize_by=summ,
                format_string=fmt,
                sort_by=sort_by,
                is_date=is_date,
            )
        )

    m_cols = [(c[0], c[2]) for c in cols_spec]
    lines.extend(
        [
            f"\tpartition {table_name} = m",
            "\t\tmode: import",
            "\t\tsource =",
            _m_csv_source(csv_filename, m_cols),
            "",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")


def _lit(val: str) -> dict:
    return {"expr": {"Literal": {"Value": val}}}


def _col_field(entity: str, prop: str) -> dict:
    return {
        "field": {
            "Column": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": prop,
            }
        },
        "queryRef": f"{entity}.{prop}",
        "nativeQueryRef": prop,
    }


def _meas_field(entity: str, prop: str) -> dict:
    return {
        "field": {
            "Measure": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": prop,
            }
        },
        "queryRef": f"{entity}.{prop}",
        "nativeQueryRef": prop,
    }


def _container_style(
    title_text: str | None = None,
    bg_hex: str = "#FFFFFF",
    border_hex: str = "#CFE2F3",
    title_color: str = "#0B2545",
    title_size: str = "11D",
) -> dict:
    vco: dict = {
        "background": [
            {
                "properties": {
                    "show": _lit("true"),
                    "color": {"solid": {"color": _lit(f"'{bg_hex}'")}},
                    "transparency": _lit("0D"),
                }
            }
        ],
        "border": [
            {
                "properties": {
                    "show": _lit("true"),
                    "color": {"solid": {"color": _lit(f"'{border_hex}'")}},
                    "radius": _lit("8D"),
                    "width": _lit("1D"),
                }
            }
        ],
    }
    if title_text is not None:
        vco["title"] = [
            {
                "properties": {
                    "show": _lit("true"),
                    "text": _lit(f"'{title_text}'"),
                    "fontColor": {"solid": {"color": _lit(f"'{title_color}'")}},
                    "fontSize": _lit(title_size),
                    "fontFamily": _lit("'Segoe UI Semibold'"),
                    "alignment": _lit("'left'"),
                }
            }
        ]
    else:
        vco["title"] = [{"properties": {"show": _lit("false")}}]
    return vco


def build_healthcare_theme() -> dict:
    """Create a cohesive navy-blue and light-blue healthcare Power BI theme."""
    return {
        "name": "Healthcare Navy & Light Blue",
        "dataColors": [
            "#0B2545",
            "#1E56A0",
            "#2A7DE1",
            "#5FA8D3",
            "#8ECAE6",
            "#134074",
            "#0284C7",
            "#BAE6FD",
        ],
        "background": "#FFFFFF",
        "foreground": "#0B2545",
        "tableAccent": "#1E56A0",
        "good": "#1E88E5",
        "neutral": "#64B5F6",
        "bad": "#0B2545",
        "textClasses": {
            "title": {
                "fontFace": "Segoe UI Semibold",
                "fontSize": 12,
                "color": "#0B2545",
            },
            "header": {
                "fontFace": "Segoe UI Semibold",
                "fontSize": 11,
                "color": "#0B2545",
            },
            "callout": {
                "fontFace": "Segoe UI Bold",
                "fontSize": 26,
                "color": "#0B2545",
            },
            "label": {
                "fontFace": "Segoe UI",
                "fontSize": 10,
                "color": "#335C81",
            },
        },
        "visualStyles": {
            "*": {
                "*": {
                    "background": [
                        {
                            "show": True,
                            "color": {"solid": {"color": "#FFFFFF"}},
                            "transparency": 0,
                        }
                    ],
                    "border": [
                        {
                            "show": True,
                            "color": {"solid": {"color": "#CFE2F3"}},
                            "radius": 8,
                        }
                    ],
                }
            },
            "page": {
                "*": {
                    "background": [
                        {
                            "color": {"solid": {"color": "#EAF2FA"}},
                            "transparency": 0,
                        }
                    ]
                }
            },
        },
    }


def _write_visual(
    visuals_dir: Path,
    vis_key: str,
    x: float,
    y: float,
    w: float,
    h: float,
    z: int,
    visual_body: dict,
) -> None:
    vis_id = _hex20(vis_key)
    vis_dir = visuals_dir / vis_id
    vis_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.4.0/schema.json",
        "name": vis_id,
        "position": {
            "x": x,
            "y": y,
            "z": z,
            "height": h,
            "width": w,
            "tabOrder": z,
        },
        "visual": visual_body,
    }
    (vis_dir / "visual.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def build_report() -> None:
    """Create the PBIR report folder, custom theme, 16:9 page, and all visuals."""
    def_dir = RPT_DIR / "definition"
    pages_dir = def_dir / "pages"
    page_id = _hex20("page:overview")
    page_dir = pages_dir / page_id
    visuals_dir = page_dir / "visuals"
    reg_res_dir = RPT_DIR / "StaticResources" / "RegisteredResources"

    visuals_dir.mkdir(parents=True, exist_ok=True)
    reg_res_dir.mkdir(parents=True, exist_ok=True)

    # 1. definition.pbir
    (RPT_DIR / "definition.pbir").write_text(
        json.dumps(
            {
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json",
                "version": "4.0",
                "datasetReference": {
                    "byPath": {
                        "path": f"../{PBIP_NAME}.SemanticModel",
                    }
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 2. definition/version.json
    (def_dir / "version.json").write_text(
        json.dumps(
            {
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
                "version": "2.0.0",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 3. Custom Healthcare Theme JSON
    theme_filename = "HealthcareNavyTheme.json"
    (reg_res_dir / theme_filename).write_text(
        json.dumps(build_healthcare_theme(), indent=2) + "\n",
        encoding="utf-8",
    )

    # 4. definition/report.json
    (def_dir / "report.json").write_text(
        json.dumps(
            {
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.0.0/schema.json",
                "themeCollection": {
                    "baseTheme": {
                        "name": "CY24SU10",
                        "reportVersionAtImport": {
                            "visual": "2.1.0",
                            "report": "3.0.0",
                            "page": "2.0.0",
                        },
                        "type": "SharedResources",
                    },
                    "customTheme": {
                        "name": theme_filename,
                        "reportVersionAtImport": {
                            "visual": "2.1.0",
                            "report": "3.0.0",
                            "page": "2.0.0",
                        },
                        "type": "RegisteredResources",
                    },
                },
                "resourcePackages": [
                    {
                        "name": "SharedResources",
                        "type": "SharedResources",
                        "items": [
                            {
                                "name": "CY24SU10",
                                "path": "BaseThemes/CY24SU10.json",
                                "type": "BaseTheme",
                            }
                        ],
                    },
                    {
                        "name": "RegisteredResources",
                        "type": "RegisteredResources",
                        "items": [
                            {
                                "name": theme_filename,
                                "path": theme_filename,
                                "type": "CustomTheme",
                            }
                        ],
                    },
                ],
                "settings": {
                    "useStylableVisualContainerHeader": True,
                    "defaultDrillFilterOtherVisuals": True,
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 5. definition/pages/pages.json
    (pages_dir / "pages.json").write_text(
        json.dumps(
            {
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json",
                "pageOrder": [page_id],
                "activePageName": page_id,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 6. definition/pages/<pageId>/page.json (16:9 widescreen 1280 x 720)
    (page_dir / "page.json").write_text(
        json.dumps(
            {
                "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.0.0/schema.json",
                "name": page_id,
                "displayName": "Hospital Executive Dashboard",
                "displayOption": "FitToPage",
                "height": 720,
                "width": 1280,
                "objects": {
                    "background": [
                        {
                            "properties": {
                                "color": {"solid": {"color": _lit("'#EAF2FA'")}},
                                "transparency": _lit("0D"),
                            }
                        }
                    ]
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # =========================================================================
    # Visuals on 1280 x 720 16:9 Canvas (all bound to real processed CSV tables)
    # =========================================================================

    # Header Banner Textbox (x=16, y=12, w=760, h=64)
    _write_visual(
        visuals_dir,
        "header_banner",
        x=16,
        y=12,
        w=760,
        h=64,
        z=100,
        visual_body={
            "visualType": "textbox",
            "objects": {
                "general": [
                    {
                        "properties": {
                            "paragraphs": [
                                {
                                    "textRuns": [
                                        {
                                            "value": "Hospital Admissions & Bed Occupancy Dashboard",
                                            "textStyle": {
                                                "fontFamily": "Segoe UI Semibold",
                                                "fontSize": "18pt",
                                                "fontWeight": "bold",
                                                "color": "#FFFFFF",
                                            },
                                        }
                                    ],
                                    "horizontalTextAlignment": "left",
                                },
                                {
                                    "textRuns": [
                                        {
                                            "value": "Clinical Capacity, Length of Stay & Data Quality Monitoring (Dec 2025 - Nov 2026)",
                                            "textStyle": {
                                                "fontFamily": "Segoe UI",
                                                "fontSize": "9.5pt",
                                                "color": "#BDE0FE",
                                            },
                                        }
                                    ],
                                    "horizontalTextAlignment": "left",
                                },
                            ]
                        }
                    }
                ]
            },
            "visualContainerObjects": _container_style(
                title_text=None,
                bg_hex="#0B2545",
                border_hex="#0B2545",
            ),
        },
    )

    # Slicer 1: Department (x=788, y=12, w=236, h=64)
    _write_visual(
        visuals_dir,
        "slicer_department",
        x=788,
        y=12,
        w=236,
        h=64,
        z=200,
        visual_body={
            "visualType": "slicer",
            "query": {
                "queryState": {
                    "Values": {
                        "projections": [
                            {**_col_field("DepartmentKPIs", "department"), "active": True}
                        ]
                    }
                }
            },
            "objects": {
                "data": [
                    {
                        "properties": {
                            "mode": _lit("'Dropdown'"),
                        }
                    }
                ],
                "header": [
                    {
                        "properties": {
                            "show": _lit("true"),
                            "text": _lit("'Department'"),
                            "fontColor": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("9.5D"),
                            "fontFamily": _lit("'Segoe UI Semibold'"),
                        }
                    }
                ],
            },
            "visualContainerObjects": _container_style(
                title_text=None,
                bg_hex="#FFFFFF",
                border_hex="#8ECAE6",
            ),
        },
    )

    # Slicer 2: Month (x=1036, y=12, w=228, h=64)
    _write_visual(
        visuals_dir,
        "slicer_month",
        x=1036,
        y=12,
        w=228,
        h=64,
        z=300,
        visual_body={
            "visualType": "slicer",
            "query": {
                "queryState": {
                    "Values": {
                        "projections": [
                            {**_col_field("MonthlyKPIs", "month_name"), "active": True}
                        ]
                    }
                }
            },
            "objects": {
                "data": [
                    {
                        "properties": {
                            "mode": _lit("'Dropdown'"),
                        }
                    }
                ],
                "header": [
                    {
                        "properties": {
                            "show": _lit("true"),
                            "text": _lit("'Admission Month'"),
                            "fontColor": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("9.5D"),
                            "fontFamily": _lit("'Segoe UI Semibold'"),
                        }
                    }
                ],
            },
            "visualContainerObjects": _container_style(
                title_text=None,
                bg_hex="#FFFFFF",
                border_hex="#8ECAE6",
            ),
        },
    )

    # Row 1: 4 KPI Cards (y=88, h=104)
    kpis = [
        ("kpi_total_admissions", 16, 301, "Admissions", "Total Admissions", "Total Admissions", "#0B2545"),
        ("kpi_alos", 331, 301, "Admissions", "Average Length of Stay", "Average Length of Stay", "#134074"),
        ("kpi_occupancy", 646, 301, "DailyOccupancy", "Bed Occupancy Percentage", "Bed Occupancy %", "#1E56A0"),
        ("kpi_total_beds", 961, 303, "HospitalBeds", "Total Beds", "Total Hospital Beds", "#0284C7"),
    ]
    for idx, (vis_key, x_pos, width, entity, measure_name, card_title, accent_hex) in enumerate(kpis):
        _write_visual(
            visuals_dir,
            vis_key,
            x=x_pos,
            y=88,
            w=width,
            h=104,
            z=400 + idx * 100,
            visual_body={
                "visualType": "card",
                "query": {
                    "queryState": {
                        "Values": {
                            "projections": [_meas_field(entity, measure_name)]
                        }
                    }
                },
                "objects": {
                    "labels": [
                        {
                            "properties": {
                                "color": {"solid": {"color": _lit(f"'{accent_hex}'")}},
                                "fontSize": _lit("26D"),
                                "fontFamily": _lit("'Segoe UI Bold'"),
                            }
                        }
                    ],
                    "categoryLabels": [
                        {
                            "properties": {
                                "show": _lit("false"),
                            }
                        }
                    ],
                },
                "visualContainerObjects": _container_style(
                    title_text=card_title,
                    bg_hex="#FFFFFF",
                    border_hex="#8ECAE6",
                    title_color="#335C81",
                    title_size="10D",
                ),
            },
        )

    # Row 2 Left: Department-wise Bed Occupancy Bar Chart (x=16, y=204, w=616, h=242)
    _write_visual(
        visuals_dir,
        "chart_dept_occupancy",
        x=16,
        y=204,
        w=616,
        h=242,
        z=800,
        visual_body={
            "visualType": "barChart",
            "query": {
                "queryState": {
                    "Category": {
                        "projections": [
                            {**_col_field("DepartmentKPIs", "department"), "active": True}
                        ]
                    },
                    "Y": {
                        "projections": [
                            _meas_field("DailyOccupancy", "Bed Occupancy Percentage")
                        ]
                    },
                },
                "sortDefinition": {
                    "sort": [
                        {
                            "field": _meas_field("DailyOccupancy", "Bed Occupancy Percentage")["field"],
                            "direction": "Descending",
                        }
                    ]
                },
            },
            "objects": {
                "dataPoint": [
                    {
                        "properties": {
                            "fill": {"solid": {"color": _lit("'#134074'")}},
                        }
                    }
                ],
                "labels": [
                    {
                        "properties": {
                            "show": _lit("true"),
                            "color": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("9D"),
                        }
                    }
                ],
                "categoryAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("9.5D"),
                        }
                    }
                ],
                "valueAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#4A6FA5'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
            },
            "visualContainerObjects": _container_style(
                title_text="Department-wise Bed Occupancy (%)",
                bg_hex="#FFFFFF",
                border_hex="#CFE2F3",
            ),
        },
    )

    # Row 2 Right: Monthly Admissions Column Chart (x=648, y=204, w=616, h=242)
    _write_visual(
        visuals_dir,
        "chart_monthly_admissions",
        x=648,
        y=204,
        w=616,
        h=242,
        z=900,
        visual_body={
            "visualType": "clusteredColumnChart",
            "query": {
                "queryState": {
                    "Category": {
                        "projections": [
                            {**_col_field("MonthlyKPIs", "month_name"), "active": True}
                        ]
                    },
                    "Y": {
                        "projections": [
                            _meas_field("Admissions", "Total Admissions")
                        ]
                    },
                },
                "sortDefinition": {
                    "sort": [
                        {
                            "field": _col_field("MonthlyKPIs", "month_name")["field"],
                            "direction": "Ascending",
                        }
                    ]
                },
            },
            "objects": {
                "dataPoint": [
                    {
                        "properties": {
                            "fill": {"solid": {"color": _lit("'#2A7DE1'")}},
                        }
                    }
                ],
                "labels": [
                    {
                        "properties": {
                            "show": _lit("true"),
                            "color": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
                "categoryAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
                "valueAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#4A6FA5'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
            },
            "visualContainerObjects": _container_style(
                title_text="Monthly Admissions Volume",
                bg_hex="#FFFFFF",
                border_hex="#CFE2F3",
            ),
        },
    )

    # Row 3 Left: Daily Bed Occupancy Line Chart (x=16, y=458, w=616, h=246)
    _write_visual(
        visuals_dir,
        "chart_daily_occupancy",
        x=16,
        y=458,
        w=616,
        h=246,
        z=1000,
        visual_body={
            "visualType": "lineChart",
            "query": {
                "queryState": {
                    "Category": {
                        "projections": [
                            {**_col_field("DailyOccupancy", "occupancy_date"), "active": True}
                        ]
                    },
                    "Y": {
                        "projections": [
                            _meas_field("DailyOccupancy", "Bed Occupancy Percentage")
                        ]
                    },
                },
                "sortDefinition": {
                    "sort": [
                        {
                            "field": _col_field("DailyOccupancy", "occupancy_date")["field"],
                            "direction": "Ascending",
                        }
                    ]
                },
            },
            "objects": {
                "dataPoint": [
                    {
                        "properties": {
                            "fill": {"solid": {"color": _lit("'#0B2545'")}},
                        }
                    }
                ],
                "lineStyles": [
                    {
                        "properties": {
                            "strokeWidth": _lit("2D"),
                        }
                    }
                ],
                "categoryAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
                "valueAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#4A6FA5'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
            },
            "visualContainerObjects": _container_style(
                title_text="Daily Bed Occupancy Trend (%)",
                bg_hex="#FFFFFF",
                border_hex="#CFE2F3",
            ),
        },
    )

    # Row 3 Right: Data Quality Issues Bar Chart (x=648, y=458, w=616, h=246)
    _write_visual(
        visuals_dir,
        "chart_data_quality",
        x=648,
        y=458,
        w=616,
        h=246,
        z=1100,
        visual_body={
            "visualType": "barChart",
            "query": {
                "queryState": {
                    "Category": {
                        "projections": [
                            {**_col_field("DataQualityReport", "check_name"), "active": True}
                        ]
                    },
                    "Y": {
                        "projections": [
                            _meas_field("DataQualityReport", "Affected Records Count")
                        ]
                    },
                },
                "sortDefinition": {
                    "sort": [
                        {
                            "field": _meas_field("DataQualityReport", "Affected Records Count")["field"],
                            "direction": "Descending",
                        }
                    ]
                },
            },
            "objects": {
                "dataPoint": [
                    {
                        "properties": {
                            "fill": {"solid": {"color": _lit("'#5FA8D3'")}},
                        }
                    }
                ],
                "labels": [
                    {
                        "properties": {
                            "show": _lit("true"),
                            "color": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("9D"),
                        }
                    }
                ],
                "categoryAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#0B2545'")}},
                            "fontSize": _lit("8.5D"),
                            "maxMarginFactor": _lit("45D"),
                        }
                    }
                ],
                "valueAxis": [
                    {
                        "properties": {
                            "showAxisTitle": _lit("false"),
                            "labelColor": {"solid": {"color": _lit("'#4A6FA5'")}},
                            "fontSize": _lit("8.5D"),
                        }
                    }
                ],
            },
            "visualContainerObjects": _container_style(
                title_text="Data Quality Issues Detected (Record Count)",
                bg_hex="#FFFFFF",
                border_hex="#CFE2F3",
            ),
        },
    )


def build_pbip_entrypoint() -> None:
    """Create the root .pbip entry-point file."""
    POWERBI_DIR.mkdir(parents=True, exist_ok=True)
    pbip_payload = {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0",
        "artifacts": [
            {
                "report": {
                    "path": f"{PBIP_NAME}.Report",
                }
            }
        ],
        "settings": {
            "enableAutoRecovery": True,
        },
    }
    (POWERBI_DIR / f"{PBIP_NAME}.pbip").write_text(
        json.dumps(pbip_payload, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    build_semantic_model()
    build_report()
    build_pbip_entrypoint()
    print(f"Generated Power BI Project -> {POWERBI_DIR / (PBIP_NAME + '.pbip')}")


if __name__ == "__main__":
    main()
