"""Validation tests for the generated Power BI Project (PBIP / TMDL / PBIR)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import unittest
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
POWERBI_DIR = PROJECT_ROOT / "powerbi"
PBIP_FILE = POWERBI_DIR / "HospitalAdmissionsDashboard.pbip"
SM_DIR = POWERBI_DIR / "HospitalAdmissionsDashboard.SemanticModel"
RPT_DIR = POWERBI_DIR / "HospitalAdmissionsDashboard.Report"


class TestPowerBIProject(unittest.TestCase):
    def test_all_pbip_json_files_valid(self) -> None:
        self.assertTrue(PBIP_FILE.exists())
        pbip = json.loads(PBIP_FILE.read_text(encoding="utf-8"))
        self.assertEqual(pbip["artifacts"][0]["report"]["path"], "HospitalAdmissionsDashboard.Report")

        json_files = [
            PBIP_FILE,
            SM_DIR / "definition.pbism",
            RPT_DIR / "definition.pbir",
            RPT_DIR / "definition" / "version.json",
            RPT_DIR / "definition" / "report.json",
            RPT_DIR / "definition" / "pages" / "pages.json",
            RPT_DIR / "StaticResources" / "RegisteredResources" / "HealthcareNavyTheme.json",
        ]
        json_files.extend((RPT_DIR / "definition" / "pages").rglob("*.json"))
        self.assertGreaterEqual(len(json_files), 15)

        for jf in json_files:
            data = json.loads(jf.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, f"Expected JSON object in {jf}")

    def test_all_six_processed_csvs_referenced_and_untouched(self) -> None:
        expected_csvs = {
            "hospital_admissions_cleaned.csv",
            "hospital_beds_cleaned.csv",
            "daily_bed_occupancy.csv",
            "department_kpis.csv",
            "monthly_admissions_kpis.csv",
            "data_quality_report.csv",
        }
        actual_csvs = {p.name for p in PROCESSED_DIR.glob("*.csv")}
        self.assertEqual(actual_csvs, expected_csvs)

        tmdl_texts = [
            p.read_text(encoding="utf-8")
            for p in (SM_DIR / "definition" / "tables").glob("*.tmdl")
        ]
        combined_tmdl = "\n".join(tmdl_texts)
        for csv_name in expected_csvs:
            self.assertIn(csv_name, combined_tmdl, f"{csv_name} missing from TMDL partitions")

    def test_visual_bindings_and_16_9_non_overlapping_layout(self) -> None:
        # Parse all columns and measures from TMDL table files
        entities: dict[str, set[str]] = {}
        for tmdl_path in (SM_DIR / "definition" / "tables").glob("*.tmdl"):
            table_name = tmdl_path.stem
            content = tmdl_path.read_text(encoding="utf-8")
            cols = set(re.findall(r"^\tcolumn\s+'?([^\r\n']+)'?$", content, re.MULTILINE))
            measures = set(re.findall(r"^\tmeasure\s+'([^']+)'\s*=", content, re.MULTILINE))
            entities[table_name] = cols | measures

        # Check page dimensions = 1280 x 720 (16:9)
        page_files = list((RPT_DIR / "definition" / "pages").glob("*/page.json"))
        self.assertEqual(len(page_files), 1)
        page = json.loads(page_files[0].read_text(encoding="utf-8"))
        self.assertEqual(page["width"], 1280)
        self.assertEqual(page["height"], 720)

        # Check all visuals fit within 1280x720, do not overlap, and bind valid fields
        visual_files = list((RPT_DIR / "definition" / "pages").glob("*/visuals/*/visual.json"))
        self.assertEqual(len(visual_files), 11)

        boxes: list[tuple[str, float, float, float, float]] = []
        used_entities: set[str] = set()
        for vf in visual_files:
            v = json.loads(vf.read_text(encoding="utf-8"))
            pos = v["position"]
            x, y, w, h = pos["x"], pos["y"], pos["width"], pos["height"]
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x + w, 1280)
            self.assertLessEqual(y + h, 720)
            boxes.append((v["visual"]["visualType"], x, y, x + w, y + h))

            # Validate every Column / Measure binding in queryState
            qs = v["visual"].get("query", {}).get("queryState", {})
            for role_obj in qs.values():
                for proj in role_obj.get("projections", []):
                    field = proj["field"]
                    if "Column" in field:
                        ent = field["Column"]["Expression"]["SourceRef"]["Entity"]
                        prop = field["Column"]["Property"]
                    else:
                        ent = field["Measure"]["Expression"]["SourceRef"]["Entity"]
                        prop = field["Measure"]["Property"]
                    used_entities.add(ent)
                    self.assertIn(ent, entities, f"Unknown entity {ent} in {vf}")
                    self.assertIn(prop, entities[ent], f"Unknown field {ent}.{prop} in {vf}")

        # Verify every visual table is bound to actual data
        for required_entity in ("Admissions", "HospitalBeds", "DailyOccupancy", "DepartmentKPIs", "MonthlyKPIs", "DataQualityReport"):
            self.assertIn(required_entity, used_entities)

        # Verify pairwise non-overlap of bounding boxes
        for i in range(len(boxes)):
            t1, x1, y1, r1, b1 = boxes[i]
            for j in range(i + 1, len(boxes)):
                t2, x2, y2, r2, b2 = boxes[j]
                overlaps = (x1 < r2) and (r1 > x2) and (y1 < b2) and (b1 > y2)
                self.assertFalse(overlaps, f"Visual overlap detected between {t1} and {t2}")

    def test_relationship_referential_integrity_against_csvs(self) -> None:
        adm = pd.read_csv(PROCESSED_DIR / "hospital_admissions_cleaned.csv")
        beds = pd.read_csv(PROCESSED_DIR / "hospital_beds_cleaned.csv")
        daily = pd.read_csv(PROCESSED_DIR / "daily_bed_occupancy.csv")
        dept = pd.read_csv(PROCESSED_DIR / "department_kpis.csv")
        monthly = pd.read_csv(PROCESSED_DIR / "monthly_admissions_kpis.csv")
        dq = pd.read_csv(PROCESSED_DIR / "data_quality_report.csv")

        # Dimension keys must be 100% unique
        self.assertTrue(dept["department"].is_unique)
        self.assertTrue(monthly["year_month"].is_unique)
        self.assertTrue(beds["bed_id"].is_unique)

        # Fact foreign keys must match dimension keys
        self.assertTrue(set(adm["department"]).issubset(set(dept["department"])))
        self.assertTrue(set(daily["department"]).issubset(set(dept["department"])))
        self.assertTrue(set(beds["department"]).issubset(set(dept["department"])))
        self.assertTrue(set(adm["bed_id"]).issubset(set(beds["bed_id"])))
        self.assertTrue(set(adm["admission_month"]).issubset(set(monthly["year_month"])))
        self.assertTrue(set(daily["year_month"]).issubset(set(monthly["year_month"])))

        # Verify actual computed KPI figures match expected values
        valid_adm = adm[adm["exclude_from_kpi"] == 0]
        discharged = valid_adm[valid_adm["stay_status"] == "Discharged"]
        self.assertEqual(len(valid_adm), 1794)
        self.assertAlmostEqual(discharged["los_days"].mean(), 3.79, places=2)
        occ_pct = (daily["occupied_beds"].sum() / daily["total_beds"].sum()) * 100
        self.assertAlmostEqual(occ_pct, 55.37, places=2)
        self.assertEqual(int((beds["is_active"] == 1).sum()), 34)
        self.assertEqual(int(dq["affected_records"].sum()), 187)


if __name__ == "__main__":
    unittest.main(verbosity=2)
