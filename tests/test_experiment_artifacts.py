import csv
import json
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SCALE_ROOT = REPOSITORY_ROOT / "results" / "verification_reduction"
REAL_ROOT = REPOSITORY_ROOT / "results" / "verification_real_cases"
AUDIT_FILES = ("behavior.rpst", "specification.mcrl2", "reduction.json")


class ExperimentArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scale_report = json.loads(
            (SCALE_ROOT / "verification_reduction_results.json").read_text(
                encoding="utf-8"
            )
        )
        with (SCALE_ROOT / "verification_reduction_summary.csv").open(
            encoding="utf-8-sig", newline=""
        ) as stream:
            cls.scale_csv = {
                row["scale_id"]: row for row in csv.DictReader(stream)
            }
        cls.real_report = json.loads(
            (REAL_ROOT / "real_case_results.json").read_text(encoding="utf-8")
        )
        cls.qingdao_report = json.loads(
            (REAL_ROOT / "qingdao_port_resource_limited.json").read_text(
                encoding="utf-8"
            )
        )

    def test_scale_design_and_all_recorded_results(self):
        design = self.scale_report["design"]
        self.assertEqual(design["warmups_per_scale"], 2)
        self.assertEqual(design["measured_repetitions_per_scale"], 20)
        self.assertEqual(len(self.scale_report["scales"]), 6)
        expected_types = {
            "responded_existence",
            "coexistence",
            "response",
            "precedence",
            "succession",
        }

        for scale in self.scale_report["scales"]:
            self.assertEqual(set(scale["constraint_types"]), expected_types)
            self.assertEqual(scale["constraints"], 10)
            self.assertEqual(len(scale["batch_full_runs"]), 20)
            self.assertEqual(len(scale["batch_reduced_runs"]), 20)
            self.assertEqual(len(scale["single_full_runs"]), 20)
            self.assertEqual(len(scale["single_reduced_runs"]), 20)
            self.assertEqual(scale["checks_per_method"], 200)
            self.assertEqual(scale["full_reduced_agreements"], 200)
            self.assertEqual(scale["expected_matches_full"], 200)
            self.assertEqual(scale["expected_matches_reduced"], 200)
            self.assertEqual(scale["full_model"]["lts_status"], "completed")

            full = [
                item
                for run in scale["batch_full_runs"]
                for item in run["properties"]
            ]
            reduced = [
                item
                for run in scale["batch_reduced_runs"]
                for item in run["properties"]
            ]
            self.assertTrue(all(item["matched"] for item in full + reduced))
            self.assertEqual(
                [(item["constraint_id"], item["actual"]) for item in full],
                [(item["constraint_id"], item["actual"]) for item in reduced],
            )

    def test_scale_csv_matches_json_summary(self):
        compared = (
            "checks_per_method",
            "full_reduced_agreements",
            "full_mean_batch_seconds",
            "reduced_mean_batch_seconds",
            "batch_speedup",
            "full_mean_single_property_seconds",
            "reduced_mean_single_property_seconds",
            "single_property_speedup",
            "activity_reduction_percent",
            "lps_summand_reduction_percent",
            "pbes_size_reduction_percent",
        )
        json_keys = {
            "full_mean_batch_seconds": lambda scale: scale["batch"]["full_seconds"]["mean"],
            "reduced_mean_batch_seconds": lambda scale: scale["batch"]["reduced_seconds"]["mean"],
            "batch_speedup": lambda scale: scale["batch"]["ratio_of_means_speedup"],
            "full_mean_single_property_seconds": lambda scale: scale["single_property"]["full_seconds"]["mean"],
            "reduced_mean_single_property_seconds": lambda scale: scale["single_property"]["reduced_seconds"]["mean"],
            "single_property_speedup": lambda scale: scale["single_property"]["ratio_of_means_speedup"],
        }
        for scale in self.scale_report["scales"]:
            row = self.scale_csv[scale["scale_id"]]
            for key in compared:
                expected = json_keys[key](scale) if key in json_keys else scale[key]
                self.assertAlmostEqual(float(row[key]), float(expected), places=12)

    def test_every_scale_constraint_has_an_auditable_reduced_model(self):
        for scale in self.scale_report["scales"]:
            for item in scale["per_constraint"]:
                model_dir = (
                    SCALE_ROOT
                    / "reduced_models"
                    / scale["scale_id"]
                    / item["constraint_id"]
                )
                for filename in AUDIT_FILES:
                    self.assertTrue((model_dir / filename).is_file())

    def test_uniform_real_case_results(self):
        design = self.real_report["design"]
        self.assertEqual(design["warmups_per_case"], 2)
        self.assertEqual(design["measured_repetitions_per_case"], 20)
        self.assertEqual(len(self.real_report["cases"]), 8)
        self.assertEqual(
            sum(case["checks_per_method"] for case in self.real_report["cases"]),
            560,
        )
        self.assertEqual(
            sum(case["agreements"] for case in self.real_report["cases"]),
            560,
        )
        for case in self.real_report["cases"]:
            self.assertEqual(len(case["full_runs"]), 20)
            self.assertEqual(len(case["reduced_runs"]), 20)
            for item in case["per_property"]:
                model_dir = (
                    REAL_ROOT
                    / "reduced_models"
                    / case["case_id"]
                    / item["constraint_id"]
                )
                for filename in AUDIT_FILES:
                    self.assertTrue((model_dir / filename).is_file())

    def test_qingdao_resource_limited_results(self):
        report = self.qingdao_report
        self.assertEqual(report["pbes_tool_timeout_seconds_per_property"], 180.0)
        self.assertEqual(report["full_completed"], 9)
        self.assertEqual(report["reduced_completed"], 9)
        self.assertEqual(report["completed_agreements"], 9)
        self.assertTrue(all(row["agreement"] is True for row in report["comparisons"]))
        for definition in report["constraints"]:
            model_dir = (
                REAL_ROOT
                / "reduced_models"
                / "qingdao_port"
                / definition["constraint_id"]
            )
            for filename in AUDIT_FILES:
                self.assertTrue((model_dir / filename).is_file())


if __name__ == "__main__":
    unittest.main()
