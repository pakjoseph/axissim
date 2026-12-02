#!/usr/bin/env python3
"""Verify accepted M6.3d/M8.0 evidence and build deterministic case-study assets."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
CASE_DIR = ROOT / "docs/research/architecture-case-study"
M6_BUNDLE = CASE_DIR / "evidence/m6.3d-final"
M8_BUNDLE = ROOT / "experiments/weight_residency_break_even/results/m8.0-3c76beb"
DERIVED_PATH = CASE_DIR / "case-study-data.json"
MANIFEST_PATH = CASE_DIR / "derived-artifact-manifest.json"
FIGURE_DIR = CASE_DIR / "figures"
FIGURE_PATHS = {
    "traffic": FIGURE_DIR / "weight-residency-traffic.svg",
    "break_even": FIGURE_DIR / "sram-break-even-budget.svg",
}
M8_INPUT_PATHS = {
    "mnist12_profiled.conf": ROOT / "configs/workloads/mnist12_profiled.conf",
    "external/architecture.conf": ROOT / "configs/baseline/architecture.conf",
    "external/implementation.conf": ROOT / "configs/baseline/implementation.conf",
    "external/energy.conf": ROOT / "configs/baseline/energy.conf",
    "external/mnist12_profile.json": ROOT / "reference_data/workloads/mnist12_profile.json",
    "external/mnist12_baseline.json": ROOT / "configs/mappings/mnist12_baseline.json",
    "external/mnist12_persistent_weights.json": ROOT / "configs/mappings/mnist12_persistent_weights.json",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read JSON artifact {path.relative_to(ROOT)}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object in {path.relative_to(ROOT)}")
    return value


def verify_m8_bundle() -> tuple[dict, dict, dict]:
    sums_path = M8_BUNDLE / "SHA256SUMS.txt"
    expected: dict[str, str] = {}
    for line_no, line in enumerate(sums_path.read_text(encoding="utf-8").splitlines(), 1):
        match = re.fullmatch(r"([0-9a-f]{64})  ([^\r\n]+)", line)
        if not match:
            raise ValueError(f"invalid M8.0 SHA256SUMS line {line_no}")
        digest, relative = match.groups()
        relpath = PurePosixPath(relative)
        if relpath.is_absolute() or ".." in relpath.parts or "\\" in relative or relative in expected:
            raise ValueError(f"unsafe or duplicate M8.0 artifact path: {relative!r}")
        expected[relative] = digest

    actual: set[str] = set()
    for path in M8_BUNDLE.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink is not allowed in M8.0 evidence: {path.relative_to(M8_BUNDLE)}")
        if path.is_file() and path != sums_path:
            actual.add(path.relative_to(M8_BUNDLE).as_posix())
    if actual != set(expected):
        raise ValueError(f"M8.0 artifact inventory mismatch: missing={sorted(set(expected)-actual)}, extra={sorted(actual-set(expected))}")
    for relative, expected_digest in expected.items():
        path = M8_BUNDLE / PurePosixPath(relative)
        if sha256_file(path) != expected_digest:
            raise ValueError(f"M8.0 artifact hash mismatch: {relative}")

    manifest = read_json(M8_BUNDLE / "manifest.json")
    study = read_json(M8_BUNDLE / "study.json")
    if study.get("manifest_sha256") != sha256_file(M8_BUNDLE / "manifest.json"):
        raise ValueError("M8.0 study.json does not bind the verified manifest.json")
    if study.get("study_status") != "complete":
        raise ValueError("M8.0 study is not complete")
    run_provenance = {
        "no_residency": read_json(M8_BUNDLE / "runs/base_no_residency.json.provenance.json"),
        "persistent_residency": read_json(M8_BUNDLE / "runs/base_persistent_residency.json.provenance.json"),
    }
    for arm, record in run_provenance.items():
        provenance = record.get("provenance", {})
        if provenance.get("input_verification", {}).get("status") != "exact_bytes_captured_and_used":
            raise ValueError(f"M8.0 {arm} input bytes were not recorded as captured and used")
        for config_input in provenance.get("configuration_files", []):
            relative = config_input.get("path")
            source_path = M8_INPUT_PATHS.get(relative)
            if source_path is None or config_input.get("status") != "hashed":
                raise ValueError(f"unmapped or unhashed M8.0 configuration input: {relative!r}")
            if sha256_file(source_path) != config_input.get("sha256"):
                raise ValueError(f"repository input no longer matches M8.0 provenance: {relative}")
    return manifest, study, run_provenance


def verify_m6_bundle() -> tuple[dict, dict, dict]:
    runner = ROOT / "experiments/run_matrix_mapping_study.py"
    result = subprocess.run(
        [sys.executable, str(runner), "verify", "--bundle", str(M6_BUNDLE)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"M6.3d bundle verification failed: {result.stdout}{result.stderr}".strip())
    manifest = read_json(M6_BUNDLE / "manifest.json")
    summary = read_json(M6_BUNDLE / "summary.json")
    provenance = read_json(M6_BUNDLE / "provenance.json")
    if summary.get("study_status") != "complete" or summary.get("counts", {}).get("complete") != 24:
        raise ValueError("M6.3d bundle does not contain 24 complete paired requests")
    if summary.get("counts", {}).get("failed") != 0 or summary.get("counts", {}).get("partial") != 0:
        raise ValueError("M6.3d contains failed or partial rows")
    return manifest, summary, provenance


def _metric_row(row: dict, shape: dict) -> dict:
    arms = {}
    for mapping in ("rvv", "matrix"):
        metric = row["metrics"][mapping]
        traffic = metric["logical_traffic"]
        serialized = metric["serialized_backing_store"]
        arms[mapping] = {
            "compute_cycles": metric["compute_cycles_per_unit"],
            "logical_bytes": {
                "a_read": traffic["read_a_bytes_per_unit"],
                "b_read": traffic["read_b_bytes_per_unit"],
                "c_write": traffic["write_c_bytes_per_unit"],
                "total": traffic["total_bytes_per_unit"],
            },
            "serialized_cycles": {
                "read": serialized["read_cycles_per_unit"],
                "compute": serialized["compute_cycles_per_unit"],
                "write": serialized["write_cycles_per_unit"],
                "total": serialized["total_cycles_per_unit"],
            },
        }
    return {
        "shape_id": shape["shape_id"],
        "dimensions_m_n_k": [shape["m"], shape["n"], shape["k"]],
        "tile_m_n_k": [shape["tile_m"], shape["tile_n"], shape["tile_k"]],
        "matrix_local_capacity_bytes": shape["local_capacity_bytes"],
        "capacity_level": row["capacity_level_id"],
        "mac_slots_per_cycle": row["capacity_assumption"]["mac_slots_per_cycle"],
        "sensitivity_case_id": row["sensitivity_case_id"],
        "arms": arms,
    }


def build_data() -> dict:
    m6_manifest, m6_summary, m6_provenance = verify_m6_bundle()
    m8_manifest, m8_study, m8_provenance_file = verify_m8_bundle()

    shape_by_id = {shape["shape_id"]: shape for shape in m6_manifest["shapes"]}
    primary_sensitivity = "bw_1e9_bytes_per_second_setup_0"
    primary_rows = [
        _metric_row(row, shape_by_id[row["shape_id"]])
        for row in m6_summary["rows"]
        if row["sensitivity_case_id"] == primary_sensitivity
    ]
    primary_rows.sort(key=lambda row: (row["shape_id"], row["capacity_level"]))
    partial_p8 = []
    for row in m6_summary["rows"]:
        if row["shape_id"] == "partial" and row["capacity_level_id"] == "p8":
            pair = _metric_row(row, shape_by_id["partial"])
            partial_p8.append(pair)
    partial_p8.sort(key=lambda row: row["sensitivity_case_id"])

    if len(primary_rows) != 6 or len(partial_p8) != 4:
        raise ValueError("M6.3d selected-row population does not match the approved matrix")
    if any(hypothesis.get("status") != "criterion_met" for hypothesis in m6_summary.get("hypotheses", [])):
        raise ValueError("M6.3d summary does not report all preregistered model criteria as met")

    base_case = next(case for case in m8_study["cases"] if case["case_id"] == "base")
    comparison = base_case["comparison"]
    no = comparison["no_residency"]
    resident = comparison["persistent_residency"]
    frames = m8_study["workload"]["frames"]
    saved_bytes = no["total_logical_dram_bytes"] - resident["total_logical_dram_bytes"]
    steady_saved = no["steady_frame_logical_bytes"] - resident["steady_frame_logical_bytes"]
    first_frame = no["first_frame_logical_bytes"]
    if first_frame != resident["first_frame_logical_bytes"]:
        raise ValueError("M8.0 first-frame traffic differs between paired arms")
    if saved_bytes != steady_saved * (frames - 1):
        raise ValueError("M8.0 total traffic reduction does not reconcile with later-frame accounting")
    if saved_bytes != m8_manifest["acceptance_invariants"]["expected_total_transfer_bytes_saved"]:
        raise ValueError("M8.0 traffic reduction differs from the declared acceptance invariant")
    if steady_saved != m8_manifest["acceptance_invariants"]["expected_steady_frame_bytes_saved"]:
        raise ValueError("M8.0 steady-state traffic reduction differs from the declared invariant")

    dram_pj = Decimal(str(base_case["dram_byte_pj"]))
    dma_pj = Decimal(str(base_case["dma_byte_pj"]))
    expected_dram_pj = Decimal(saved_bytes) * dram_pj
    expected_dma_pj = Decimal(saved_bytes) * dma_pj
    expected_total_pj = expected_dram_pj + expected_dma_pj
    recorded_total_pj = Decimal(comparison["maximum_additional_unpriced_sram_energy_pj_over_observation"])
    if expected_dram_pj != Decimal(comparison["dram_dynamic_energy_saved_pj"]):
        raise ValueError("M8.0 DRAM energy arithmetic does not match the saved artifact")
    if expected_dma_pj != Decimal(comparison["dma_dynamic_energy_saved_pj"]):
        raise ValueError("M8.0 DMA energy arithmetic does not match the saved artifact")
    if expected_total_pj != recorded_total_pj or expected_total_pj != Decimal(comparison["modeled_it_energy_saved_pj"]):
        raise ValueError("M8.0 break-even arithmetic does not match the saved artifact")

    capacity = m8_study["architecture_controls"]
    negative = m8_study["capacity_negative_control"]
    if capacity["weight_sram_capacity_bytes"] < capacity["expected_persistent_weight_bytes"]:
        raise ValueError("M8.0 accepted capacity is below the declared resident-weight requirement")
    if negative["status"] != "rejected_as_expected" or negative["configured_capacity_bytes"] >= negative["required_capacity_bytes"]:
        raise ValueError("M8.0 insufficient-capacity negative control did not reject as expected")

    sensitivity = []
    for case in m8_study["cases"]:
        item = case["comparison"]
        break_even_total_pj = Decimal(item["maximum_additional_unpriced_sram_energy_pj_over_observation"])
        break_even_per_frame_pj = Decimal(item["maximum_additional_unpriced_sram_energy_pj_per_completed_frame"])
        sensitivity.append({
            "case_id": case["case_id"],
            "dram_byte_pj": case["dram_byte_pj"],
            "dma_byte_pj": case["dma_byte_pj"],
            "break_even_total_uj": str(break_even_total_pj / Decimal(1_000_000)),
            "break_even_per_completed_frame_uj": str(break_even_per_frame_pj / Decimal(1_000_000)),
        })

    m8_provenance = m8_provenance_file["no_residency"]["provenance"]
    m8_persistent_provenance = m8_provenance_file["persistent_residency"]["provenance"]
    m8_build = m8_provenance["build"]
    return {
        "schema_id": "axissim.architecture-case-study-data",
        "schema_version": 1,
        "m6_3d": {
            "study_label": m6_summary["study_label"],
            "study_run_id": m6_summary["study_run_id"],
            "manifest_id": m6_summary["rows"][0]["manifest_id"],
            "manifest_input_sha256": m6_provenance["manifest_input_sha256"],
            "source_revision": m6_provenance["source_revision"],
            "runner_source_sha256": m6_provenance["runner_source_sha256"],
            "cpp_executable_sha256": m6_provenance["executable_sha256"],
            "cpp_source_revision": m6_provenance["cpp_simulator_identity"]["source_revision"],
            "cpp_compiler_id": m6_provenance["cpp_simulator_identity"]["compiler_id"],
            "cpp_compiler_version": m6_provenance["cpp_simulator_identity"]["compiler_version"],
            "cpp_build_configuration": m6_provenance["cpp_simulator_identity"]["build_configuration_id"],
            "canonical_artifact_manifest_sha256": sha256_file(M6_BUNDLE / "canonical-artifact-manifest.json"),
            "canonical_artifact_count": len(read_json(M6_BUNDLE / "canonical-artifact-manifest.json")["artifacts"]),
            "complete_pairs": m6_summary["counts"]["complete"],
            "sensitivity_cases": m6_summary["sensitivity_cases"],
            "hypotheses": [
                {"id": item["hypothesis_id"], "status": item["status"], "completed_comparisons": item["completed_comparisons"]}
                for item in m6_summary["hypotheses"]
            ],
            "primary_sensitivity_id": primary_sensitivity,
            "primary_rows": primary_rows,
            "partial_p8_rows": partial_p8,
            "m6_3c_reference": m6_summary["baseline_reference"],
        },
        "m8_0": {
            "study_id": m8_study["study_id"],
            "source_revision": m8_study["provenance"]["source_revisions"][0],
            "executable_sha256": m8_study["provenance"]["executable_sha256s"][0],
            "compiler_id": m8_build["compiler_id"],
            "compiler_version": m8_build["compiler_version"],
            "platform": m8_build["platform"],
            "manifest_sha256": sha256_file(M8_BUNDLE / "manifest.json"),
            "study_artifact_sha256": sha256_file(M8_BUNDLE / "study.json"),
            "checksum_manifest_sha256": sha256_file(M8_BUNDLE / "SHA256SUMS.txt"),
            "configuration_input_hashes": {
                "no_residency": m8_provenance["configuration_files"],
                "persistent_residency": m8_persistent_provenance["configuration_files"],
            },
            "workload": m8_study["workload"],
            "architecture_controls": m8_study["architecture_controls"],
            "static_power_overrides_w": m8_manifest["static_power_overrides_w"],
            "configured_model_parameters": {
                key: m8_provenance["configuration"][key]
                for key in (
                    "npu_macs", "npu_frequency_ghz", "npu_tile_m", "npu_tile_n", "npu_tile_k",
                    "rvv_lanes", "rvv_vlen_bits", "rvv_sew_bits", "dram_bandwidth_gbps",
                    "dma_double_buffering", "dma_setup_us", "sram_capacity_bytes",
                    "dram_byte_pj", "dma_byte_pj", "npu_mac_pj", "vector_op_pj",
                )
            },
            "base_pair": {
                "first_frame_logical_bytes": first_frame,
                "no_residency_steady_unit_bytes": no["steady_frame_logical_bytes"],
                "resident_steady_unit_bytes": resident["steady_frame_logical_bytes"],
                "no_residency_total_logical_bytes": no["total_logical_dram_bytes"],
                "resident_total_logical_bytes": resident["total_logical_dram_bytes"],
                "steady_unit_bytes_saved": steady_saved,
                "total_logical_bytes_saved": saved_bytes,
                "no_residency_frames_completed": no["frames_completed"],
                "resident_frames_completed": resident["frames_completed"],
                "no_residency_makespan_us": no["makespan_us"],
                "resident_makespan_us": resident["makespan_us"],
                "no_residency_mean_latency_us": no["mean_latency_us"],
                "resident_mean_latency_us": resident["mean_latency_us"],
                "no_residency_p99_latency_us": no["p99_latency_us"],
                "resident_p99_latency_us": resident["p99_latency_us"],
                "no_residency_deadline_misses": no["deadline_misses"],
                "resident_deadline_misses": resident["deadline_misses"],
                "dram_energy_saved_pj": str(expected_dram_pj),
                "dma_energy_saved_pj": str(expected_dma_pj),
                "break_even_total_pj": str(recorded_total_pj),
                "break_even_total_uj": str(recorded_total_pj / Decimal(1_000_000)),
                "break_even_per_frame_uj": str(recorded_total_pj / Decimal(1_000_000) / Decimal(frames)),
                "sensitivity": sensitivity,
                "capacity_negative_control": negative,
                "capacity_positive": capacity["weight_sram_capacity_bytes"],
                "resident_weight_bytes": capacity["expected_persistent_weight_bytes"],
                "energy_calculation": {
                    "saved_logical_bytes": saved_bytes,
                    "dram_coefficient_pj_per_byte": str(dram_pj),
                    "dma_coefficient_pj_per_byte": str(dma_pj),
                    "total_pj": str(expected_total_pj),
                },
            },
        },
    }


def _svg_text(x: float, y: float, text: str, *, size: int = 15, fill: str = "#24323a", anchor: str = "middle", weight: str = "400", extra: str = "") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,Helvetica,sans-serif" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" {extra}>{html.escape(str(text))}</text>'


def _svg_start(title: str, description: str, metadata: dict, width: int = 1040, height: int = 620) -> list[str]:
    metadata_text = html.escape(json.dumps(metadata, sort_keys=True, separators=(",", ":")), quote=False)
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<title>{html.escape(title)}</title>',
        f'<desc>{html.escape(description)}</desc>',
        f'<metadata id="case-study-data">{metadata_text}</metadata>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]


def traffic_svg(data: dict) -> bytes:
    m8 = data["m8_0"]
    pair = m8["base_pair"]
    values = [
        {"series": "No persistent residency", "label": "No residency", "first": pair["first_frame_logical_bytes"], "steady": pair["no_residency_steady_unit_bytes"], "color": "#315a72"},
        {"series": "Persistent residency", "label": "Persistent", "first": pair["first_frame_logical_bytes"], "steady": pair["resident_steady_unit_bytes"], "color": "#2a806f"},
    ]
    metadata = {
        "source_m8_manifest_sha256": m8["manifest_sha256"],
        "source_study_json_sha256": m8["study_artifact_sha256"],
        "figure": "logical traffic by first and steady-state accounting unit",
        "unit": "bytes per modeled work unit",
        "values": values,
    }
    out = _svg_start(
        "Weight residency and logical traffic",
        "First-frame and steady-state per-unit logical DRAM payload ledgers for the M8.0 MNIST-12 finite run.",
        metadata,
    )
    out += [
        _svg_text(520, 42, "Weight residency reduces modeled logical traffic", size=24, weight="700"),
        _svg_text(520, 72, "M8.0 MNIST-12 · 30-frame finite run · 13,600 B resident weight set", size=15, fill="#51626c"),
    ]
    left, right, top, bottom = 115, 995, 155, 430
    max_value = 320_000
    for tick in (0, 80_000, 160_000, 240_000, 320_000):
        y = bottom - (tick / max_value) * (bottom - top)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#dce3e7" stroke-width="1"/>')
        out.append(_svg_text(left - 12, y + 5, f"{tick:,}", size=13, fill="#64737b", anchor="end"))
    out.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="#63737c" stroke-width="1.5"/>')
    out.append(f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#63737c" stroke-width="1.5"/>')
    out.append(_svg_text(32, (top + bottom) / 2, "Logical DRAM payload (bytes)", size=14, fill="#40545f", extra=f'transform="rotate(-90 32 {(top + bottom) / 2:.1f})"'))
    centers = [(350, "First-frame ledger"), (750, "Steady-state per-unit ledger")]
    for series_index, series in enumerate(values):
        for group_index, (center, _) in enumerate(centers):
            value = series["first"] if group_index == 0 else series["steady"]
            x = center + (series_index * 124) - 124
            bar_width = 94
            y = bottom - (value / max_value) * (bottom - top)
            height = bottom - y
            attr = f'data-series="{html.escape(series["series"])}" data-value="{value}" data-category="{group_index}"'
            out.append(f'<rect x="{x}" y="{y:.1f}" width="{bar_width}" height="{height:.1f}" rx="3" fill="{series["color"]}" {attr}/>')
            out.append(_svg_text(x + bar_width / 2, y - 9, f"{value:,}", size=14, weight="700", fill=series["color"]))
    for center, label in centers:
        out.append(_svg_text(center, bottom + 30, label, size=15, weight="600"))
    out.append('<rect x="305" y="493" width="16" height="16" rx="2" fill="#315a72"/>')
    out.append(_svg_text(331, 507, "No persistent residency", size=14, anchor="start"))
    out.append('<rect x="560" y="493" width="16" height="16" rx="2" fill="#2a806f"/>')
    out.append(_svg_text(586, 507, "Persistent residency", size=14, anchor="start"))
    out.append(_svg_text(520, 545, f"30-frame logical total: {pair['no_residency_total_logical_bytes']:,} B → {pair['resident_total_logical_bytes']:,} B ({pair['total_logical_bytes_saved']:,} B lower)", size=15, weight="600"))
    out.append(_svg_text(520, 578, "Steady-state is a C++ aggregate per-unit ledger, not a frame-indexed physical transfer trace.", size=13, fill="#596a73"))
    out.append("</svg>")
    return ("\n".join(out) + "\n").encode("utf-8")


def budget_svg(data: dict) -> bytes:
    m8 = data["m8_0"]
    pair = m8["base_pair"]
    cases = pair["sensitivity"]
    labels = {
        "base": "Base",
        "dram_half": "DRAM 0.5×",
        "dram_double": "DRAM 2×",
        "dma_half": "DMA 0.5×",
        "dma_double": "DMA 2×",
    }
    values = [
        {"case_id": item["case_id"], "label": labels[item["case_id"]], "value_uj": str(Decimal(item["break_even_total_uj"]))}
        for item in cases
    ]
    metadata = {
        "source_m8_manifest_sha256": m8["manifest_sha256"],
        "source_study_json_sha256": m8["study_artifact_sha256"],
        "figure": "maximum additional unpriced SRAM energy budget under coefficient sensitivity",
        "unit": "microjoules per 30-frame modeled observation",
        "values": values,
    }
    out = _svg_start(
        "Break-even additional unpriced SRAM energy budget",
        "Arithmetic coefficient sensitivity of the M8.0 incremental unpriced SRAM energy threshold; values are not measured SRAM energy or statistical uncertainty.",
        metadata,
    )
    out += [
        _svg_text(520, 42, "Break-even budget for unpriced residency costs", size=24, weight="700"),
        _svg_text(520, 72, "Declared coefficient sensitivity · finite 30-frame run · arithmetic only", size=15, fill="#51626c"),
    ]
    left, right, top, bottom = 105, 1000, 155, 430
    max_value = 14.0
    for tick in (0, 2, 4, 6, 8, 10, 12, 14):
        y = bottom - (tick / max_value) * (bottom - top)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#dce3e7" stroke-width="1"/>')
        out.append(_svg_text(left - 12, y + 5, f"{tick}", size=13, fill="#64737b", anchor="end"))
    out.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="#63737c" stroke-width="1.5"/>')
    out.append(f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#63737c" stroke-width="1.5"/>')
    out.append(_svg_text(28, (top + bottom) / 2, "Maximum incremental unpriced SRAM energy (µJ)", size=14, fill="#40545f", extra=f'transform="rotate(-90 28 {(top + bottom) / 2:.1f})"'))
    xs = [190, 365, 540, 715, 890]
    for index, item in enumerate(values):
        value = float(Decimal(item["value_uj"]))
        x = xs[index] - 49
        y = bottom - (value / max_value) * (bottom - top)
        h = bottom - y
        color = "#315a72" if item["case_id"] == "base" else "#6b8795"
        out.append(f'<rect x="{x}" y="{y:.1f}" width="98" height="{h:.1f}" rx="3" fill="{color}" data-case="{item["case_id"]}" data-value="{item["value_uj"]}"/>')
        out.append(_svg_text(xs[index], y - 9, f"{value:.4f}", size=14, weight="700", fill="#315a72"))
        out.append(_svg_text(xs[index], bottom + 29, item["label"], size=14, weight="600"))
    out.append(_svg_text(520, 520, f"Base: {pair['break_even_total_uj']} µJ total · {pair['break_even_per_frame_uj']} µJ per completed frame on average", size=15, weight="600"))
    out.append(_svg_text(520, 554, "The threshold covers all missing residency-related costs; no SRAM access or leakage cost is modeled.", size=13, fill="#596a73"))
    out.append(_svg_text(520, 580, "Sensitivity points are not measured coefficients or empirical uncertainty bounds.", size=13, fill="#596a73"))
    out.append("</svg>")
    return ("\n".join(out) + "\n").encode("utf-8")


def build_outputs() -> dict[Path, bytes]:
    data = build_data()
    data_bytes = json_bytes(data)
    outputs: dict[Path, bytes] = {
        DERIVED_PATH: data_bytes,
        FIGURE_PATHS["traffic"]: traffic_svg(data),
        FIGURE_PATHS["break_even"]: budget_svg(data),
    }
    input_records = [
        {
            "path": "evidence/m6.3d-final/canonical-artifact-manifest.json",
            "sha256": data["m6_3d"]["canonical_artifact_manifest_sha256"],
            "role": "M6.3d canonical artifact inventory; verified with the existing M6 runner",
        },
        {
            "path": "../../../experiments/weight_residency_break_even/results/m8.0-3c76beb/SHA256SUMS.txt",
            "sha256": data["m8_0"]["checksum_manifest_sha256"],
            "role": "M8.0 artifact inventory",
        },
        {
            "path": "../../../experiments/weight_residency_break_even/results/m8.0-3c76beb/manifest.json",
            "sha256": data["m8_0"]["manifest_sha256"],
            "role": "M8.0 study manifest",
        },
        {
            "path": "../../../experiments/weight_residency_break_even/results/m8.0-3c76beb/study.json",
            "sha256": data["m8_0"]["study_artifact_sha256"],
            "role": "M8.0 canonical results and provenance summary",
        },
    ]
    output_records = [
        {"path": path.relative_to(CASE_DIR).as_posix(), "sha256": sha256_bytes(content), "size_bytes": len(content)}
        for path, content in outputs.items()
    ]
    output_records.sort(key=lambda record: record["path"])

    # Bind every payload file in the case-study package, including the report
    # and the copied M6.3d review-stage evidence. The manifest cannot hash
    # itself; its own SHA-256 is recorded by the acceptance/PR evidence.
    package_paths: set[Path] = set(outputs)
    for path in CASE_DIR.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink is not allowed in case-study package: {path.relative_to(CASE_DIR)}")
        if path.is_file() and path != MANIFEST_PATH:
            package_paths.add(path)
    package_paths.discard(MANIFEST_PATH)
    package_records = []
    for path in sorted(package_paths, key=lambda item: item.relative_to(CASE_DIR).as_posix()):
        content = outputs.get(path)
        if content is None:
            content = path.read_bytes()
        package_records.append({
            "path": path.relative_to(CASE_DIR).as_posix(),
            "sha256": sha256_bytes(content),
            "size_bytes": len(content),
        })

    manifest = {
        "schema_id": "axissim.architecture-case-study.derived-artifacts",
        "schema_version": 2,
        "m6_3d_study_run_id": data["m6_3d"]["study_run_id"],
        "m6_3d_canonical_manifest_sha256": data["m6_3d"]["canonical_artifact_manifest_sha256"],
        "m8_0_study_id": data["m8_0"]["study_id"],
        "m8_0_manifest_sha256": data["m8_0"]["manifest_sha256"],
        "inputs": input_records,
        "outputs": output_records,
        "package_files": package_records,
    }
    outputs[MANIFEST_PATH] = json_bytes(manifest)
    return outputs


def write_outputs(outputs: dict[Path, bytes]) -> None:
    for path, content in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def check_outputs(outputs: dict[Path, bytes]) -> None:
    problems = []
    for path, expected in outputs.items():
        if not path.is_file():
            problems.append(f"missing generated artifact: {path.relative_to(ROOT)}")
        elif path.read_bytes() != expected:
            problems.append(f"stale or modified generated artifact: {path.relative_to(ROOT)}")
    if problems:
        raise ValueError("\n".join(problems))


def verify_package_files() -> None:
    manifest = read_json(MANIFEST_PATH)
    records = manifest.get("package_files")
    if not isinstance(records, list):
        raise ValueError("derived manifest has no complete package file inventory")
    expected: dict[str, str] = {}
    for record in records:
        relative = record.get("path")
        digest = record.get("sha256")
        relpath = PurePosixPath(relative) if isinstance(relative, str) else None
        if (
            relpath is None
            or relpath.is_absolute()
            or ".." in relpath.parts
            or "\\" in relative
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or relative in expected
        ):
            raise ValueError(f"invalid or duplicate case-study package file record: {record!r}")
        expected[relative] = digest

    actual: set[str] = set()
    for path in CASE_DIR.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink is not allowed in case-study package: {path.relative_to(CASE_DIR)}")
        if path.is_file() and path != MANIFEST_PATH:
            actual.add(path.relative_to(CASE_DIR).as_posix())
    if actual != set(expected):
        raise ValueError(
            f"case-study package inventory mismatch: missing={sorted(set(expected)-actual)}, "
            f"extra={sorted(actual-set(expected))}"
        )
    for relative, digest in expected.items():
        if sha256_file(CASE_DIR / PurePosixPath(relative)) != digest:
            raise ValueError(f"case-study package hash mismatch: {relative}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="regenerate derived JSON, two SVG figures, and their manifest")
    mode.add_argument("--check", action="store_true", help="verify source bundles and byte-check derived artifacts (default)")
    args = parser.parse_args()
    try:
        outputs = build_outputs()
        if args.write:
            write_outputs(outputs)
            print(f"Wrote {len(outputs)} deterministic case-study artifacts.")
        else:
            check_outputs(outputs)
            verify_package_files()
            print("M6.3d and M8.0 evidence verified; derived data and figures match canonical inputs.")
    except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
        print(f"case-study verification failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
