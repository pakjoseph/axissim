#!/usr/bin/env python3
"""Independent integrity and arithmetic checks for the M10.0 case study."""

from __future__ import annotations

import importlib.util
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("architecture_case_study", ROOT / "tools/build_architecture_case_study.py")
CASE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(CASE)
CASE_DIR = ROOT / "docs/research/architecture-case-study"
M8_DIR = ROOT / "experiments/weight_residency_break_even/results/m8.0-3c76beb"


class ArchitectureCaseStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = json.loads((CASE_DIR / "case-study-data.json").read_text(encoding="utf-8"))

    def test_saved_evidence_and_derived_artifacts_verify(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools/build_architecture_case_study.py"), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_complete_package_manifest_hashes_every_other_file(self) -> None:
        manifest = json.loads((CASE_DIR / "derived-artifact-manifest.json").read_text(encoding="utf-8"))
        records = manifest["package_files"]
        self.assertEqual(len(records), 67)
        expected_paths = {
            path.relative_to(CASE_DIR).as_posix()
            for path in CASE_DIR.rglob("*")
            if path.is_file() and path != CASE_DIR / "derived-artifact-manifest.json"
        }
        self.assertEqual({record["path"] for record in records}, expected_paths)
        for record in records:
            path = CASE_DIR / record["path"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), record["sha256"], record["path"])
            self.assertEqual(path.stat().st_size, record["size_bytes"], record["path"])

    def test_changed_m8_configuration_input_is_rejected(self) -> None:
        original = CASE.M8_INPUT_PATHS["mnist12_profiled.conf"]
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            changed = Path(temporary) / "mnist12_profiled.conf"
            changed.write_bytes(original.read_bytes() + b"\n# intentional test mutation\n")
            with patch.dict(CASE.M8_INPUT_PATHS, {"mnist12_profiled.conf": changed}):
                with self.assertRaisesRegex(ValueError, "repository input no longer matches"):
                    CASE.verify_m8_bundle()

    def test_missing_or_stale_generated_artifacts_are_rejected_without_rewrite(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            path = Path(temporary) / "figure.svg"
            with self.assertRaisesRegex(ValueError, "missing generated artifact"):
                CASE.check_outputs({path: b"expected svg"})

            path.write_bytes(b"stale svg")
            with self.assertRaisesRegex(ValueError, "stale or modified generated artifact"):
                CASE.check_outputs({path: b"expected svg"})
            self.assertEqual(path.read_bytes(), b"stale svg")

    def test_independent_m8_traffic_and_energy_arithmetic(self) -> None:
        study = json.loads((M8_DIR / "study.json").read_text(encoding="utf-8"))
        manifest = json.loads((M8_DIR / "manifest.json").read_text(encoding="utf-8"))
        pair = next(item["comparison"] for item in study["cases"] if item["case_id"] == "base")
        no = pair["no_residency"]
        resident = pair["persistent_residency"]
        frames = manifest["workload"]["frames"]

        self.assertEqual(no["frames_completed"], 30)
        self.assertEqual(resident["frames_completed"], 30)
        self.assertEqual(no["first_frame_logical_bytes"], 290176)
        self.assertEqual(resident["first_frame_logical_bytes"], 290176)
        saved_total = no["total_logical_dram_bytes"] - resident["total_logical_dram_bytes"]
        saved_per_later_frame = no["steady_frame_logical_bytes"] - resident["steady_frame_logical_bytes"]
        self.assertEqual(saved_per_later_frame, 13600)
        self.assertEqual(saved_total, saved_per_later_frame * (frames - 1))
        self.assertEqual(saved_total, 394400)

        dram_pj = Decimal(manifest["energy_sensitivity"]["base_dram_byte_pj"])
        dma_pj = Decimal(manifest["energy_sensitivity"]["base_dma_byte_pj"])
        modeled_saved_pj = Decimal(saved_total) * (dram_pj + dma_pj)
        self.assertEqual(modeled_saved_pj, Decimal("6507600"))
        self.assertEqual(modeled_saved_pj / Decimal(1_000_000), Decimal("6.5076"))
        self.assertEqual(modeled_saved_pj / Decimal(1_000_000) / Decimal(frames), Decimal("0.21692"))

        derived = {item["case_id"]: item for item in self.data["m8_0"]["base_pair"]["sensitivity"]}
        for case in study["cases"]:
            expected_uj = Decimal(saved_total) * (Decimal(case["dram_byte_pj"]) + Decimal(case["dma_byte_pj"])) / Decimal(1_000_000)
            expected_per_frame_uj = expected_uj / Decimal(frames)
            reported = case["comparison"]["maximum_additional_unpriced_sram_energy_pj_over_observation"]
            self.assertEqual(Decimal(reported) / Decimal(1_000_000), expected_uj)
            self.assertEqual(Decimal(derived[case["case_id"]]["break_even_total_uj"]), expected_uj)
            self.assertEqual(Decimal(derived[case["case_id"]]["break_even_per_completed_frame_uj"]), expected_per_frame_uj)

    def test_capacity_negative_control_is_rejected(self) -> None:
        study = json.loads((M8_DIR / "study.json").read_text(encoding="utf-8"))
        control = study["capacity_negative_control"]
        self.assertEqual(control["status"], "rejected_as_expected")
        self.assertEqual(control["configured_capacity_bytes"], 8192)
        self.assertEqual(control["required_capacity_bytes"], 13600)
        self.assertEqual(control["process_return_code"], 1)
        self.assertFalse(control["result_json_emitted"])
        self.assertFalse(control["trace_csv_emitted"])

    def test_m6_partial_p8_cycle_breakdown_matches_saved_cpp_records(self) -> None:
        source_summary = json.loads((CASE_DIR / "evidence/m6.3d-final/summary.json").read_text(encoding="utf-8"))
        rows = self.data["m6_3d"]["partial_p8_rows"]
        expected = {
            "bw_1e9_bytes_per_second_setup_0": {"rvv": (72, 6, 60, 138), "matrix": (64, 8, 60, 132)},
            "bw_64e9_bytes_per_second_setup_0": {"rvv": (2, 6, 1, 9), "matrix": (1, 8, 1, 10)},
            "bw_1e9_bytes_per_second_setup_1": {"rvv": (84, 6, 63, 153), "matrix": (72, 8, 64, 144)},
            "bw_64e9_bytes_per_second_setup_1": {"rvv": (14, 6, 4, 24), "matrix": (9, 8, 5, 22)},
        }
        self.assertEqual(len(rows), 4)
        source_rows = {
            row["sensitivity_case_id"]: row
            for row in source_summary["rows"]
            if row["shape_id"] == "partial" and row["capacity_level_id"] == "p8"
        }
        self.assertEqual(set(source_rows), set(expected))
        for row in rows:
            for mapping, values in expected[row["sensitivity_case_id"]].items():
                cycles = row["arms"][mapping]["serialized_cycles"]
                self.assertEqual((cycles["read"], cycles["compute"], cycles["write"], cycles["total"]), values)
                self.assertEqual(cycles["total"], sum(values[:3]))
                source_cycles = source_rows[row["sensitivity_case_id"]]["metrics"][mapping]["serialized_backing_store"]
                self.assertEqual(
                    (
                        source_cycles["read_cycles_per_unit"],
                        source_cycles["compute_cycles_per_unit"],
                        source_cycles["write_cycles_per_unit"],
                        source_cycles["total_cycles_per_unit"],
                    ),
                    values,
                )

    def test_embedded_m6_cycle_figure_matches_saved_cpp_summary(self) -> None:
        """The copied accepted SVG's component labels must match its source rows."""
        source_summary = json.loads((CASE_DIR / "evidence/m6.3d-final/summary.json").read_text(encoding="utf-8"))
        svg_path = CASE_DIR / "evidence/m6.3d-final/plots/serialized-cycle-breakdown.svg"
        root = ET.parse(svg_path).getroot()
        ns = {"svg": "http://www.w3.org/2000/svg"}

        outlines = []
        for rect in root.findall(".//svg:rect", ns):
            if rect.attrib.get("fill") == "none":
                outlines.append(tuple(float(rect.attrib[key]) for key in ("x", "y", "width", "height")))
        self.assertEqual(len(outlines), 6)

        headers: dict[tuple[float, float], tuple[str, str]] = {}
        for text in root.findall(".//svg:text", ns):
            match = re.fullmatch(r"(tiny|aligned|partial) / (P4|P8)", "".join(text.itertext()).strip())
            if not match:
                continue
            x, y = float(text.attrib["x"]), float(text.attrib["y"])
            outline = next(
                (box for box in outlines if box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]),
                None,
            )
            self.assertIsNotNone(outline)
            headers[(outline[0], outline[1])] = (match.group(1), match.group(2).lower())
        self.assertEqual(len(headers), 6)

        rows = source_summary["rows"]
        figure: dict[tuple[str, str], Counter[str]] = {key: Counter() for key in headers.values()}
        for rect in root.findall(".//svg:rect", ns):
            title = rect.find("svg:title", ns)
            if title is None:
                continue
            x = float(rect.attrib["x"]) + float(rect.attrib["width"]) / 2
            y = float(rect.attrib["y"]) + float(rect.attrib["height"]) / 2
            outline = next(
                (box for box in outlines if box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]),
                None,
            )
            self.assertIsNotNone(outline)
            figure[headers[(outline[0], outline[1])]][title.text or ""] += 1

        expected_by_panel: dict[tuple[str, str], Counter[str]] = {key: Counter() for key in headers.values()}
        for row in rows:
            key = (row["shape_id"], row["capacity_level_id"])
            expected = expected_by_panel[key]
            for mapping in ("rvv", "matrix"):
                serial = row["metrics"][mapping]["serialized_backing_store"]
                for component, field in (("read", "read_cycles_per_unit"), ("compute", "compute_cycles_per_unit"), ("write", "write_cycles_per_unit")):
                    expected[f"{mapping} {component}: {serial[field]} cycles"] += 1
        self.assertEqual(len(rows), 24)
        for key, expected in expected_by_panel.items():
            self.assertEqual(figure[key], expected, f"M6.3d figure mismatch for {key}")

    def test_m6_primary_table_matches_hand_checked_cases(self) -> None:
        expected = {
            ("tiny", "p4"): {"rvv": (52, 6, 58), "matrix": (40, 3, 43)},
            ("tiny", "p8"): {"rvv": (52, 6, 58), "matrix": (40, 3, 43)},
            ("aligned", "p4"): {"rvv": (224, 16, 240), "matrix": (192, 16, 208)},
            ("aligned", "p8"): {"rvv": (224, 16, 240), "matrix": (192, 16, 208)},
            ("partial", "p4"): {"rvv": (132, 12, 144), "matrix": (124, 10, 134)},
            ("partial", "p8"): {"rvv": (132, 6, 138), "matrix": (124, 8, 132)},
        }
        rows = {
            (row["shape_id"], row["capacity_level"]): row
            for row in self.data["m6_3d"]["primary_rows"]
        }
        self.assertEqual(set(rows), set(expected))
        report = (CASE_DIR / "M10_0_ARCHITECTURE_CASE_STUDY.md").read_text(encoding="utf-8")
        self.assertIn("| Shape | Compute capacity | RVV bytes; compute / serial cycles | Matrix bytes; compute / serial cycles |", report)
        for key, arms in expected.items():
            row = rows[key]
            displayed = []
            for mapping in ("rvv", "matrix"):
                arm = row["arms"][mapping]
                actual = (
                    arm["logical_bytes"]["total"],
                    arm["compute_cycles"],
                    arm["serialized_cycles"]["total"],
                )
                self.assertEqual(actual, arms[mapping])
                displayed.append(f"{actual[0]} B; {actual[1]} / {actual[2]}")
            shape, capacity = key
            expected_report_row = (
                f"| {shape.title()} | {capacity.upper()} | {displayed[0]} | {displayed[1]} |"
            )
            self.assertIn(expected_report_row, report)

    def test_figures_embed_values_from_derived_canonical_data(self) -> None:
        ns = {"svg": "http://www.w3.org/2000/svg"}
        for filename, key in (("weight-residency-traffic.svg", "traffic"), ("sram-break-even-budget.svg", "break_even")):
            root = ET.parse(CASE_DIR / "figures" / filename).getroot()
            metadata = root.find("svg:metadata[@id='case-study-data']", ns)
            self.assertIsNotNone(metadata)
            embedded = json.loads(metadata.text or "{}")
            self.assertEqual(embedded["source_m8_manifest_sha256"], self.data["m8_0"]["manifest_sha256"])
            self.assertEqual(embedded["source_study_json_sha256"], self.data["m8_0"]["study_artifact_sha256"])
            rects = [node.attrib for node in root.findall(".//svg:rect", ns) if "data-value" in node.attrib]
            if key == "traffic":
                values = [int(node["data-value"]) for node in rects]
                pair = self.data["m8_0"]["base_pair"]
                self.assertEqual(values, [pair["first_frame_logical_bytes"], pair["first_frame_logical_bytes"], pair["no_residency_steady_unit_bytes"], pair["resident_steady_unit_bytes"]])
            else:
                values = {node["data-case"]: Decimal(node["data-value"]) for node in rects}
                expected = {item["case_id"]: Decimal(item["break_even_total_uj"]) for item in self.data["m8_0"]["base_pair"]["sensitivity"]}
                self.assertEqual(values, expected)
                self.assertTrue(all(Decimal(0) < value < Decimal(14) for value in values.values()))

    def test_case_study_links_resolve_and_limitations_are_visible(self) -> None:
        report = (CASE_DIR / "M10_0_ARCHITECTURE_CASE_STUDY.md").read_text(encoding="utf-8")
        self.assertIn("None of the reported cycles or latency values is measured hardware latency", report)
        self.assertIn("not physical memory transactions", report)
        self.assertIn("does not measure SRAM energy", report)
        self.assertIn("M7.2b architecture screening remains NO-GO/deferred", report)
        self.assertIn("The M5 archive's local identity and inventory had been verified previously", report)
        self.assertIn("Independent off-device restoration remains unverified", report)
        self.assertIn("byte-preserving copy of the accepted M6.3d review-stage bundle", report)
        self.assertIn("the original study output remains owner-local", report)
        self.assertIn("Matrix local capacity", report)
        self.assertIn("does not apply that capacity check to the RVV arm", report)
        self.assertIn("proprietary-engine compliance", report)
        self.assertIn("package provenance and release limitations", report)
        self.assertNotIn("shasum -a 256", report)
        local_links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", report)
        for target in local_links:
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", target) or target.startswith("#"):
                continue
            path = target.split("#", 1)[0]
            self.assertTrue((CASE_DIR / path).exists(), f"broken report link: {target}")

    def test_readme_points_to_canonical_case_study(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        target = "docs/research/architecture-case-study/M10_0_ARCHITECTURE_CASE_STUDY.md"
        self.assertIn(f"]({target})", readme)
        self.assertTrue((ROOT / target).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
