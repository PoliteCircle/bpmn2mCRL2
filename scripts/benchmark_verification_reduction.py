"""Paired benchmark of full and property-directed collaboration verification."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import psutil


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
BENCHMARK_TEMP_ROOT = REPOSITORY_ROOT / "tmp" / "benchmark_work"

import pm4py  # noqa: E402

from condec import formula_for_constraint, normalise_constraint_type  # noqa: E402
from main import create_folder_and_file, generate_mcrl2  # noqa: E402
from property_reduction import ReductionResult, reduce_for_property  # noqa: E402
from scripts.benchmark_verification_scale import (  # noqa: E402
    extract_collaboration_behavior,
    require_tools,
    run_command,
)


AUT_HEADER = re.compile(r"des\s*\(\s*\d+\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
INFO_INTEGER = re.compile(r"^([^:]+):\s*(\d+)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class ProfiledCommand:
    stdout: str
    stderr: str
    elapsed_seconds: float
    peak_rss_bytes: int


class ToolTimeout(RuntimeError):
    pass


def _process_tree_rss(process: psutil.Process) -> int:
    total = 0
    try:
        descendants = process.children(recursive=True)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        descendants = []
    for item in (process, *descendants):
        try:
            total += item.memory_info().rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return total


def run_profiled(
    command: list[str],
    *,
    cwd: Path | None = None,
    timeout_seconds: float | None = None,
) -> ProfiledCommand:
    """Run a tool while sampling the RSS of it and all descendants."""
    started = time.perf_counter()
    BENCHMARK_TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["TEMP"] = str(BENCHMARK_TEMP_ROOT)
    environment["TMP"] = str(BENCHMARK_TEMP_ROOT)
    child = subprocess.Popen(
        command,
        cwd=cwd,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    process = psutil.Process(child.pid)
    peak = _process_tree_rss(process)
    while True:
        peak = max(peak, _process_tree_rss(process))
        try:
            stdout, stderr = child.communicate(timeout=0.01)
            break
        except subprocess.TimeoutExpired:
            if timeout_seconds is None or time.perf_counter() - started <= timeout_seconds:
                continue
            for descendant in process.children(recursive=True):
                try:
                    descendant.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            child.kill()
            child.communicate()
            raise ToolTimeout(
                f"tool exceeded {timeout_seconds:.1f}s: {subprocess.list2cmdline(command)}"
            )
    elapsed = time.perf_counter() - started
    if child.returncode:
        raise RuntimeError(
            f"Command failed ({child.returncode}): {subprocess.list2cmdline(command)}\n"
            f"stdout:\n{stdout}\nstderr:\n{stderr}"
        )
    return ProfiledCommand(stdout, stderr, elapsed, peak)


def _parse_info(output: str) -> dict[str, int]:
    return {key.strip().lower().replace(" ", "_"): int(value) for key, value in INFO_INTEGER.findall(output)}


def lps_metrics(path: Path) -> dict[str, int]:
    values = _parse_info(run_command(["lpsinfo", str(path)]).stdout)
    return {
        "lps_summands": values["number_of_summands"],
        "lps_tau_summands": values["number_of_tau-summands"],
        "lps_process_parameters": values["number_of_process_parameters"],
        "lps_declared_actions": values["number_of_declared_action_labels"],
        "lps_used_actions": values["number_of_used_actions"],
        "lps_used_multi_actions": values["number_of_used_multi-actions"],
    }


def pbes_metrics(path: Path) -> dict[str, int]:
    values = _parse_info(run_command(["pbesinfo", str(path)]).stdout)
    return {
        "pbes_equations": values["number_of_equations"],
        "pbes_mu_equations": values["number_of_mu's"],
        "pbes_nu_equations": values["number_of_nu's"],
        "pbes_block_nesting_depth": values["block_nesting_depth"],
    }


def state_space_metrics(
    lps_path: Path,
    output_path: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    try:
        profiled = run_profiled(
            ["lps2lts", "-oaut", str(lps_path), str(output_path)],
            timeout_seconds=timeout_seconds,
        )
    except ToolTimeout:
        return {"lts_status": "timeout", "lts_timeout_seconds": timeout_seconds}
    with output_path.open("r", encoding="utf-8", errors="replace") as stream:
        header = stream.readline().strip()
    match = AUT_HEADER.fullmatch(header)
    if match is None:
        raise RuntimeError(f"cannot parse AUT header: {header!r}")
    return {
        "lts_status": "completed",
        "lts_transitions": int(match.group(1)),
        "lts_states": int(match.group(2)),
        "lts_generation_seconds": profiled.elapsed_seconds,
        "lts_peak_rss_bytes": profiled.peak_rss_bytes,
    }


def check_constraint(
    lps_path: Path,
    constraint_type: str,
    source: str,
    target: str,
    output_prefix: Path,
) -> tuple[bool, dict[str, Any], Path]:
    formula_path = output_prefix.with_suffix(".mcf")
    pbes_path = output_prefix.with_suffix(".pbes")
    formula_path.write_text(
        formula_for_constraint(constraint_type, source, target), encoding="utf-8"
    )
    conversion = run_profiled(
        ["lps2pbes", "-c", str(lps_path), "-f", str(formula_path), str(pbes_path)]
    )
    solving = run_profiled(["pbes2bool", str(pbes_path)])
    result = solving.stdout.strip().lower()
    if result not in {"true", "false"}:
        raise RuntimeError(f"unexpected pbes2bool output: {solving.stdout!r}")
    return (
        result == "true",
        {
            "lps2pbes_seconds": conversion.elapsed_seconds,
            "pbes2bool_seconds": solving.elapsed_seconds,
            "model_check_seconds": conversion.elapsed_seconds + solving.elapsed_seconds,
            "model_check_peak_rss_bytes": max(
                conversion.peak_rss_bytes, solving.peak_rss_bytes
            ),
            "pbes_bytes": pbes_path.stat().st_size,
        },
        pbes_path,
    )


def _definition_key(item: dict[str, Any]) -> tuple[str, str, str]:
    return (
        item["source"],
        item["target"],
        normalise_constraint_type(item["constraint_type"]),
    )


def _definitions(metadata: dict[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
    return {_definition_key(item): item for item in metadata["constraints"]}


def _selected_constraints(
    parsed: Iterable[tuple[str, str, str]],
    definitions: dict[tuple[str, str, str], dict[str, Any]],
    selected_ids: set[str] | None,
) -> list[tuple[str, str, str, dict[str, Any]]]:
    result = []
    for source, target, constraint_type in parsed:
        key = (source, target, normalise_constraint_type(constraint_type))
        if key not in definitions:
            raise RuntimeError(f"parsed constraint missing from metadata: {key}")
        definition = definitions[key]
        if selected_ids is None or definition["constraint_id"] in selected_ids:
            result.append((source, target, key[2], definition))
    if selected_ids is not None and {item[3]["constraint_id"] for item in result} != selected_ids:
        raise RuntimeError(f"selected constraints were not all parsed: {selected_ids}")
    return result


def _property_row(
    definition: dict[str, Any],
    actual: bool,
    measurements: dict[str, Any],
) -> dict[str, Any]:
    expected = definition.get("expected")
    return {
        "constraint_id": definition["constraint_id"],
        "constraint_type": definition["constraint_type"],
        "locality": definition.get("locality", "unspecified"),
        "source": definition["source"],
        "target": definition["target"],
        "expected": expected,
        "actual": actual,
        "matched": actual == expected if isinstance(expected, bool) else None,
        **measurements,
    }


def run_full_path(
    case_dir: Path,
    work_dir: Path,
    metadata: dict[str, Any],
    *,
    selected_ids: set[str] | None = None,
    collect_metrics: bool = False,
    collect_state_space: bool = False,
    state_timeout_seconds: float = 60.0,
) -> dict[str, Any]:
    total_started = time.perf_counter()
    extraction_started = time.perf_counter()
    split_dir = work_dir / "split"
    split_dir.mkdir(parents=True)
    behavior, parsed = extract_collaboration_behavior(
        case_dir / "collaboration.bpmn", split_dir
    )
    extraction_seconds = time.perf_counter() - extraction_started
    definitions = _definitions(metadata)
    selected = _selected_constraints(parsed, definitions, selected_ids)

    construction_started = time.perf_counter()
    specification = generate_mcrl2(behavior.input_text())
    project_dir = work_dir / "mcrl2"
    spec_path, _ = create_folder_and_file(project_dir, specification)
    construction_seconds = time.perf_counter() - construction_started
    lps_path = project_dir / "full.lps"
    linearization = run_profiled(["mcrl22lps", str(spec_path), str(lps_path)])

    rows: list[dict[str, Any]] = []
    pbes_paths: list[tuple[dict[str, Any], Path]] = []
    for index, (source, target, kind, definition) in enumerate(selected, 1):
        actual, measurement, pbes_path = check_constraint(
            lps_path, kind, source, target, project_dir / f"property_{index:02d}"
        )
        row = _property_row(definition, actual, measurement)
        rows.append(row)
        pbes_paths.append((row, pbes_path))

    total_seconds = time.perf_counter() - total_started
    model = {
        **behavior.metrics().as_dict(),
        "mcrl2_bytes": spec_path.stat().st_size,
        "lps_bytes": lps_path.stat().st_size,
    }
    if collect_metrics:
        model.update(lps_metrics(lps_path))
        for row, path in pbes_paths:
            row.update(pbes_metrics(path))
    if collect_state_space:
        model.update(
            state_space_metrics(
                lps_path, project_dir / "full.aut", state_timeout_seconds
            )
        )
    return {
        "extraction_seconds": extraction_seconds,
        "construction_seconds": construction_seconds,
        "linearization_seconds": linearization.elapsed_seconds,
        "property_seconds": sum(row["model_check_seconds"] for row in rows),
        "total_seconds": total_seconds,
        "peak_tool_rss_bytes": max(
            [linearization.peak_rss_bytes]
            + [row["model_check_peak_rss_bytes"] for row in rows]
        ),
        "model": model,
        "properties": rows,
    }


def export_reduced_model(
    export_root: Path,
    scale_id: str,
    definition: dict[str, Any],
    reduction: ReductionResult,
    specification: str,
) -> None:
    model_dir = export_root / scale_id / definition["constraint_id"]
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "behavior.rpst").write_text(
        reduction.behavior.input_text(), encoding="utf-8"
    )
    (model_dir / "specification.mcrl2").write_text(specification, encoding="utf-8")
    audit = {
        "constraint_id": definition["constraint_id"],
        "constraint_type": definition["constraint_type"],
        "source": definition["source"],
        "target": definition["target"],
        "property_alphabet": list(reduction.property_actions),
        "metrics": reduction.behavior.metrics().as_dict(),
        "retained_actions": [
            {
                "participant": action.participant,
                "activity": action.label,
                "reasons": list(reduction.retention_reasons[action]),
            }
            for action in sorted(reduction.retained_actions)
        ],
        "localized_senders": [
            {"participant": action.participant, "activity": action.label}
            for action in sorted(reduction.localized_senders)
        ],
        "retained_message_flows": [
            {
                "source": flow.source.label,
                "source_participant": flow.source.participant,
                "target": flow.target.label,
                "target_participant": flow.target.participant,
            }
            for flow in reduction.behavior.message_flows
        ],
    }
    (model_dir / "reduction.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def run_reduced_path(
    case_dir: Path,
    work_dir: Path,
    metadata: dict[str, Any],
    *,
    selected_ids: set[str] | None = None,
    collect_metrics: bool = False,
    collect_state_space: bool = False,
    state_timeout_seconds: float = 60.0,
    export_root: Path | None = None,
) -> dict[str, Any]:
    total_started = time.perf_counter()
    extraction_started = time.perf_counter()
    split_dir = work_dir / "split"
    split_dir.mkdir(parents=True)
    behavior, parsed = extract_collaboration_behavior(
        case_dir / "collaboration.bpmn", split_dir
    )
    extraction_seconds = time.perf_counter() - extraction_started
    selected = _selected_constraints(parsed, _definitions(metadata), selected_ids)

    rows: list[dict[str, Any]] = []
    reduction_seconds = 0.0
    construction_seconds = 0.0
    linearization_seconds = 0.0
    state_jobs: list[tuple[dict[str, Any], Path, Path]] = []
    for index, (source, target, kind, definition) in enumerate(selected, 1):
        started = time.perf_counter()
        reduction = reduce_for_property(behavior, [source, target])
        current_reduction = time.perf_counter() - started
        reduction_seconds += current_reduction

        started = time.perf_counter()
        specification = generate_mcrl2(reduction.behavior.input_text())
        project_dir = work_dir / f"property_{index:02d}"
        spec_path, _ = create_folder_and_file(project_dir, specification)
        current_construction = time.perf_counter() - started
        construction_seconds += current_construction

        lps_path = project_dir / "reduced.lps"
        linearization = run_profiled(["mcrl22lps", str(spec_path), str(lps_path)])
        linearization_seconds += linearization.elapsed_seconds
        actual, measurement, pbes_path = check_constraint(
            lps_path, kind, source, target, project_dir / "property"
        )
        model = {
            **reduction.behavior.metrics().as_dict(),
            "mcrl2_bytes": spec_path.stat().st_size,
            "lps_bytes": lps_path.stat().st_size,
        }
        if collect_metrics:
            model.update(lps_metrics(lps_path))
            measurement.update(pbes_metrics(pbes_path))
        row = _property_row(
            definition,
            actual,
            {
                **measurement,
                "reduction_seconds": current_reduction,
                "construction_seconds": current_construction,
                "linearization_seconds": linearization.elapsed_seconds,
                "peak_tool_rss_bytes": max(
                    linearization.peak_rss_bytes,
                    measurement["model_check_peak_rss_bytes"],
                ),
                "model": model,
            },
        )
        rows.append(row)
        if collect_state_space:
            state_jobs.append((row, lps_path, project_dir / "reduced.aut"))
        if export_root is not None:
            export_reduced_model(
                export_root, metadata["scale_id"], definition, reduction, specification
            )

    total_seconds = time.perf_counter() - total_started
    for row, lps_path, aut_path in state_jobs:
        row["model"].update(
            state_space_metrics(lps_path, aut_path, state_timeout_seconds)
        )
    return {
        "extraction_seconds": extraction_seconds,
        "reduction_seconds": reduction_seconds,
        "construction_seconds": construction_seconds,
        "linearization_seconds": linearization_seconds,
        "property_seconds": sum(row["model_check_seconds"] for row in rows),
        "total_seconds": total_seconds,
        "peak_tool_rss_bytes": max(row["peak_tool_rss_bytes"] for row in rows),
        "properties": rows,
    }


def nearest_rank(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(probability * len(ordered)) - 1))
    return ordered[index]


def _t_critical_95(degrees_of_freedom: int) -> float:
    values = {
        1: 12.706,
        2: 4.303,
        3: 3.182,
        4: 2.776,
        5: 2.571,
        6: 2.447,
        7: 2.365,
        8: 2.306,
        9: 2.262,
        10: 2.228,
        11: 2.201,
        12: 2.179,
        13: 2.160,
        14: 2.145,
        15: 2.131,
        16: 2.120,
        17: 2.110,
        18: 2.101,
        19: 2.093,
        20: 2.086,
        25: 2.060,
        30: 2.042,
    }
    eligible = [key for key in values if key <= degrees_of_freedom]
    return values[max(eligible)] if eligible else 1.96


def descriptive_statistics(values: list[float]) -> dict[str, float]:
    mean = statistics.fmean(values)
    deviation = statistics.stdev(values) if len(values) > 1 else 0.0
    half_width = (
        _t_critical_95(len(values) - 1) * deviation / math.sqrt(len(values))
        if len(values) > 1
        else 0.0
    )
    return {
        "mean": mean,
        "median": statistics.median(values),
        "p95": nearest_rank(values, 0.95),
        "standard_deviation": deviation,
        "coefficient_of_variation": deviation / mean if mean else 0.0,
        "ci95_low": mean - half_width,
        "ci95_high": mean + half_width,
    }


def _mean_property_model(rows: list[dict[str, Any]], metric: str) -> float | None:
    values = [row["model"].get(metric) for row in rows]
    numeric = [float(value) for value in values if isinstance(value, (int, float))]
    return statistics.fmean(numeric) if numeric else None


def _paired_summary(full: list[dict[str, Any]], reduced: list[dict[str, Any]]) -> dict[str, Any]:
    full_times = [run["total_seconds"] for run in full]
    reduced_times = [run["total_seconds"] for run in reduced]
    differences = [left - right for left, right in zip(full_times, reduced_times)]
    ratios = [left / right for left, right in zip(full_times, reduced_times)]
    return {
        "full_seconds": descriptive_statistics(full_times),
        "reduced_seconds": descriptive_statistics(reduced_times),
        "paired_difference_seconds": descriptive_statistics(differences),
        "paired_speedup": descriptive_statistics(ratios),
        "ratio_of_means_speedup": statistics.fmean(full_times)
        / statistics.fmean(reduced_times),
        "full_peak_tool_rss_bytes": descriptive_statistics(
            [float(run["peak_tool_rss_bytes"]) for run in full]
        ),
        "reduced_peak_tool_rss_bytes": descriptive_statistics(
            [float(run["peak_tool_rss_bytes"]) for run in reduced]
        ),
    }


def summarize_scale(
    metadata: dict[str, Any],
    batch_full: list[dict[str, Any]],
    batch_reduced: list[dict[str, Any]],
    single_full: list[dict[str, Any]],
    single_reduced: list[dict[str, Any]],
) -> dict[str, Any]:
    full_properties = [row for run in batch_full for row in run["properties"]]
    reduced_properties = [row for run in batch_reduced for row in run["properties"]]
    for full, reduced in zip(full_properties, reduced_properties):
        if full["constraint_id"] != reduced["constraint_id"] or full["actual"] != reduced["actual"]:
            raise RuntimeError("full and reduced verification results differ")
    first_full_model = batch_full[0]["model"]
    first_reduced_rows = batch_reduced[0]["properties"]

    per_constraint = []
    for definition in metadata["constraints"]:
        constraint_id = definition["constraint_id"]
        full_rows = [row for row in full_properties if row["constraint_id"] == constraint_id]
        reduced_rows = [row for row in reduced_properties if row["constraint_id"] == constraint_id]
        per_constraint.append(
            {
                **definition,
                "actual": full_rows[0]["actual"],
                "agreement_checks": sum(
                    left["actual"] == right["actual"]
                    for left, right in zip(full_rows, reduced_rows)
                ),
                "full_model_check_seconds": descriptive_statistics(
                    [row["model_check_seconds"] for row in full_rows]
                ),
                "reduced_model_check_seconds": descriptive_statistics(
                    [row["model_check_seconds"] for row in reduced_rows]
                ),
                "reduced_activities": first_reduced_rows[
                    next(
                        index
                        for index, row in enumerate(first_reduced_rows)
                        if row["constraint_id"] == constraint_id
                    )
                ]["model"]["activities"],
                "reduced_message_flows": next(
                    row["model"]["message_flows"]
                    for row in first_reduced_rows
                    if row["constraint_id"] == constraint_id
                ),
            }
        )

    model_metrics = (
        "participants",
        "activities",
        "message_flows",
        "parallel_structures",
        "choice_structures",
        "initial_processes",
        "mcrl2_bytes",
        "lps_bytes",
        "lps_summands",
        "lps_process_parameters",
    )
    reduced_mean = {
        metric: _mean_property_model(first_reduced_rows, metric) for metric in model_metrics
    }
    pbes_full_bytes = statistics.fmean(row["pbes_bytes"] for row in batch_full[0]["properties"])
    pbes_reduced_bytes = statistics.fmean(row["pbes_bytes"] for row in first_reduced_rows)
    result = {
        **{
            key: metadata[key]
            for key in (
                "scale_id",
                "participants",
                "message_flows",
                "parallel_blocks",
                "xor_blocks",
                "chain_links",
                "transactions",
            )
        },
        "constraints": len(metadata["constraints"]),
        "constraint_types": metadata["constraint_types"],
        "locality_classes": metadata["locality_classes"],
        "checks_per_method": len(full_properties),
        "full_reduced_agreements": sum(
            left["actual"] == right["actual"]
            for left, right in zip(full_properties, reduced_properties)
        ),
        "expected_matches_full": sum(row["matched"] is True for row in full_properties),
        "expected_matches_reduced": sum(
            row["matched"] is True for row in reduced_properties
        ),
        "batch": _paired_summary(batch_full, batch_reduced),
        "single_property": _paired_summary(single_full, single_reduced),
        "full_model": first_full_model,
        "reduced_model_mean": reduced_mean,
        "participant_reduction_percent": 100.0
        * (1.0 - reduced_mean["participants"] / first_full_model["participants"]),
        "activity_reduction_percent": 100.0
        * (1.0 - reduced_mean["activities"] / first_full_model["activities"]),
        "message_reduction_percent": 100.0
        * (1.0 - reduced_mean["message_flows"] / first_full_model["message_flows"]),
        "lps_summand_reduction_percent": 100.0
        * (1.0 - reduced_mean["lps_summands"] / first_full_model["lps_summands"]),
        "pbes_size_reduction_percent": 100.0
        * (1.0 - pbes_reduced_bytes / pbes_full_bytes),
        "full_mean_pbes_bytes": pbes_full_bytes,
        "reduced_mean_pbes_bytes": pbes_reduced_bytes,
        "per_constraint": per_constraint,
        "batch_full_runs": batch_full,
        "batch_reduced_runs": batch_reduced,
        "single_full_runs": single_full,
        "single_reduced_runs": single_reduced,
    }
    return result


def _balanced_orders(repetitions: int, randomizer: random.Random) -> list[bool]:
    orders = [True] * ((repetitions + 1) // 2) + [False] * (repetitions // 2)
    randomizer.shuffle(orders)
    return orders


def _run_pair(
    case_dir: Path,
    metadata: dict[str, Any],
    full_first: bool,
    *,
    selected_ids: set[str] | None,
    collect_metrics: bool,
    collect_state_space: bool,
    state_timeout_seconds: float,
    export_root: Path | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    BENCHMARK_TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f"paired_{metadata['scale_id']}_", dir=BENCHMARK_TEMP_ROOT
    ) as temporary:
        root = Path(temporary)

        def full() -> dict[str, Any]:
            return run_full_path(
                case_dir,
                root / "full",
                metadata,
                selected_ids=selected_ids,
                collect_metrics=collect_metrics,
                collect_state_space=collect_state_space,
                state_timeout_seconds=state_timeout_seconds,
            )

        def reduced() -> dict[str, Any]:
            return run_reduced_path(
                case_dir,
                root / "reduced",
                metadata,
                selected_ids=selected_ids,
                collect_metrics=collect_metrics,
                collect_state_space=collect_state_space,
                state_timeout_seconds=state_timeout_seconds,
                export_root=export_root,
            )

        if full_first:
            return full(), reduced()
        reduced_result = reduced()
        return full(), reduced_result


def run_scale(
    case_dir: Path,
    repetitions: int,
    warmups: int,
    random_seed: int,
    state_timeout_seconds: float,
    export_root: Path,
) -> dict[str, Any]:
    metadata = json.loads((case_dir / "constraints.json").read_text(encoding="utf-8"))
    randomizer = random.Random(random_seed)
    for warmup in range(warmups):
        _run_pair(
            case_dir,
            metadata,
            full_first=bool(warmup % 2),
            selected_ids=None,
            collect_metrics=False,
            collect_state_space=False,
            state_timeout_seconds=state_timeout_seconds,
            export_root=None,
        )

    batch_full: list[dict[str, Any]] = []
    batch_reduced: list[dict[str, Any]] = []
    for repetition, full_first in enumerate(
        _balanced_orders(repetitions, randomizer), 1
    ):
        full, reduced = _run_pair(
            case_dir,
            metadata,
            full_first,
            selected_ids=None,
            collect_metrics=repetition == 1,
            collect_state_space=repetition == 1,
            state_timeout_seconds=state_timeout_seconds,
            export_root=export_root if repetition == 1 else None,
        )
        full["repetition"] = repetition
        reduced["repetition"] = repetition
        full["execution_order"] = "full_first" if full_first else "reduced_first"
        reduced["execution_order"] = full["execution_order"]
        batch_full.append(full)
        batch_reduced.append(reduced)

    representative = {"C09_succession_positive"}
    single_full: list[dict[str, Any]] = []
    single_reduced: list[dict[str, Any]] = []
    for repetition, full_first in enumerate(
        _balanced_orders(repetitions, randomizer), 1
    ):
        full, reduced = _run_pair(
            case_dir,
            metadata,
            full_first,
            selected_ids=representative,
            collect_metrics=False,
            collect_state_space=False,
            state_timeout_seconds=state_timeout_seconds,
            export_root=None,
        )
        full["repetition"] = repetition
        reduced["repetition"] = repetition
        full["execution_order"] = "full_first" if full_first else "reduced_first"
        reduced["execution_order"] = full["execution_order"]
        single_full.append(full)
        single_reduced.append(reduced)

    return summarize_scale(
        metadata, batch_full, batch_reduced, single_full, single_reduced
    )


def _flatten_scale(scale: dict[str, Any]) -> dict[str, Any]:
    return {
        "scale_id": scale["scale_id"],
        "participants": scale["participants"],
        "message_flows": scale["message_flows"],
        "parallel_blocks": scale["parallel_blocks"],
        "xor_blocks": scale["xor_blocks"],
        "chain_links": scale["chain_links"],
        "constraints": scale["constraints"],
        "checks_per_method": scale["checks_per_method"],
        "full_reduced_agreements": scale["full_reduced_agreements"],
        "expected_matches_full": scale["expected_matches_full"],
        "expected_matches_reduced": scale["expected_matches_reduced"],
        "full_mean_batch_seconds": scale["batch"]["full_seconds"]["mean"],
        "reduced_mean_batch_seconds": scale["batch"]["reduced_seconds"]["mean"],
        "batch_speedup": scale["batch"]["ratio_of_means_speedup"],
        "batch_paired_delta_ci95_low": scale["batch"]["paired_difference_seconds"]["ci95_low"],
        "batch_paired_delta_ci95_high": scale["batch"]["paired_difference_seconds"]["ci95_high"],
        "full_mean_single_property_seconds": scale["single_property"]["full_seconds"]["mean"],
        "reduced_mean_single_property_seconds": scale["single_property"]["reduced_seconds"]["mean"],
        "single_property_speedup": scale["single_property"]["ratio_of_means_speedup"],
        "full_mean_peak_tool_rss_mb": scale["batch"]["full_peak_tool_rss_bytes"]["mean"] / 1024**2,
        "reduced_mean_peak_tool_rss_mb": scale["batch"]["reduced_peak_tool_rss_bytes"]["mean"] / 1024**2,
        "participant_reduction_percent": scale["participant_reduction_percent"],
        "activity_reduction_percent": scale["activity_reduction_percent"],
        "message_reduction_percent": scale["message_reduction_percent"],
        "lps_summand_reduction_percent": scale["lps_summand_reduction_percent"],
        "pbes_size_reduction_percent": scale["pbes_size_reduction_percent"],
        "full_lts_status": scale["full_model"].get("lts_status"),
        "full_lts_states": scale["full_model"].get("lts_states"),
        "full_lts_transitions": scale["full_model"].get("lts_transitions"),
    }


def write_results(
    scales: list[dict[str, Any]],
    output_dir: Path,
    repetitions: int,
    warmups: int,
    random_seed: int,
    state_timeout_seconds: float,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "experiment": "paired full-model versus property-directed verification",
        "timing_scope": "end-to-end extraction, reduction where applicable, specification construction, linearization, PBES construction and solving",
        "memory_scope": "peak RSS sampled for each external mCRL2 tool process tree; Python/PM4Py RSS is not included",
        "design": {
            "warmups_per_scale": warmups,
            "measured_repetitions_per_scale": repetitions,
            "paired_balanced_random_order": True,
            "random_seed": random_seed,
            "single_property_constraint_id": "C09_succession_positive",
            "state_space_timeout_seconds_per_model": state_timeout_seconds,
            "confidence_interval": "two-sided 95% Student t interval",
        },
        "platform": platform.platform(),
        "processor": platform.processor(),
        "python_version": sys.version,
        "pm4py_version": pm4py.__version__,
        "psutil_version": psutil.__version__,
        "mcrl2_version": run_command(["mcrl22lps", "--version"]).stdout.splitlines()[0],
        "scales": scales,
    }
    (output_dir / "verification_reduction_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    summary_rows = [_flatten_scale(scale) for scale in scales]
    with (output_dir / "verification_reduction_summary.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary_rows[0]))
        writer.writeheader()
        writer.writerows(summary_rows)

    property_rows = []
    for scale in scales:
        for row in scale["per_constraint"]:
            property_rows.append(
                {
                    "scale_id": scale["scale_id"],
                    "constraint_id": row["constraint_id"],
                    "constraint_type": row["constraint_type"],
                    "locality": row["locality"],
                    "expected": row["expected"],
                    "actual": row["actual"],
                    "agreement_checks": row["agreement_checks"],
                    "full_mean_model_check_seconds": row["full_model_check_seconds"]["mean"],
                    "reduced_mean_model_check_seconds": row["reduced_model_check_seconds"]["mean"],
                    "reduced_activities": row["reduced_activities"],
                    "reduced_message_flows": row["reduced_message_flows"],
                }
            )
    with (output_dir / "verification_reduction_by_property.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(property_rows[0]))
        writer.writeheader()
        writer.writerows(property_rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--random-seed", type=int, default=20260810)
    parser.add_argument("--state-timeout-seconds", type=float, default=60.0)
    parser.add_argument(
        "--benchmark-root",
        type=Path,
        default=REPOSITORY_ROOT / "experiments" / "verification_scale",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPOSITORY_ROOT / "results" / "verification_reduction",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.repetitions < 2:
        raise ValueError("--repetitions must be at least 2 for interval estimation")
    if args.warmups < 0 or args.state_timeout_seconds <= 0:
        raise ValueError("warmups must be non-negative and state timeout positive")
    require_tools()
    manifest = json.loads((args.benchmark_root / "manifest.json").read_text(encoding="utf-8"))
    export_root = args.output_dir / "reduced_models"
    if export_root.exists():
        shutil.rmtree(export_root)
    scales = []
    for index, model in enumerate(manifest["models"]):
        result = run_scale(
            args.benchmark_root / model["scale_id"],
            args.repetitions,
            args.warmups,
            args.random_seed + index,
            args.state_timeout_seconds,
            export_root,
        )
        scales.append(result)
        print(
            f"{result['scale_id']}: agreement={result['full_reduced_agreements']}/"
            f"{result['checks_per_method']}, activities=-{result['activity_reduction_percent']:.1f}%, "
            f"single={result['single_property']['ratio_of_means_speedup']:.2f}x, "
            f"batch={result['batch']['ratio_of_means_speedup']:.2f}x"
        )
    write_results(
        scales,
        args.output_dir,
        args.repetitions,
        args.warmups,
        args.random_seed,
        args.state_timeout_seconds,
    )


if __name__ == "__main__":
    main()
