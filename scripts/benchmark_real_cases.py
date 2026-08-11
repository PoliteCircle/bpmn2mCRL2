"""Run paired full/reduced verification on eight repeatable thesis cases."""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import tempfile
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from scripts.benchmark_verification_reduction import (  # noqa: E402
    BENCHMARK_TEMP_ROOT,
    _balanced_orders,
    _run_pair,
    descriptive_statistics,
)
from scripts.benchmark_verification_scale import (  # noqa: E402
    extract_collaboration_behavior,
    require_tools,
)


EXCLUDED_DIRECTORIES = {"verification_scale", "qingdao_port"}


def discover_cases(experiment_root: Path) -> list[Path]:
    return [
        case
        for case in sorted(experiment_root.iterdir())
        if case.is_dir()
        and case.name not in EXCLUDED_DIRECTORIES
        and (case / "collaboration.bpmn").exists()
    ]


def build_metadata(case_dir: Path) -> dict[str, Any]:
    BENCHMARK_TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f"metadata_{case_dir.name}_", dir=BENCHMARK_TEMP_ROOT
    ) as temporary:
        behavior, constraints = extract_collaboration_behavior(
            case_dir / "collaboration.bpmn", Path(temporary)
        )
    locations = {
        action.label: action.participant for action in behavior.action_occurrences()
    }
    definitions = []
    for index, (source, target, constraint_type) in enumerate(constraints, 1):
        definitions.append(
            {
                "constraint_id": f"R{index:02d}",
                "constraint_type": constraint_type,
                "source": source,
                "target": target,
                "locality": (
                    "intra_participant"
                    if locations[source] == locations[target]
                    else "cross_participant"
                ),
                "expected": None,
                "description": "论文案例中原有的业务约束",
            }
        )
    return {
        "scale_id": case_dir.name,
        "case_id": case_dir.name,
        "constraints": definitions,
    }


def run_case(
    case_dir: Path,
    repetitions: int,
    warmups: int,
    random_seed: int,
    state_timeout_seconds: float,
    export_root: Path,
    checkpoint_root: Path,
    collect_state_space: bool,
) -> dict[str, Any]:
    metadata = build_metadata(case_dir)
    randomizer = random.Random(random_seed)
    design = {
        "warmups_per_case": warmups,
        "measured_repetitions_per_case": repetitions,
        "balanced_random_order": True,
        "random_seed": random_seed,
        "state_timeout_seconds_per_model": state_timeout_seconds,
        "collect_state_space": collect_state_space,
    }
    checkpoint_root.mkdir(parents=True, exist_ok=True)
    checkpoint_path = checkpoint_root / f"{case_dir.name}.json"
    checkpoint = (
        json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint_path.exists()
        else {}
    )
    if checkpoint.get("design") not in (None, design):
        raise RuntimeError(
            f"checkpoint design mismatch for {case_dir.name}; "
            "use a fresh output directory for a different experiment design"
        )
    if "result" in checkpoint:
        if "design" not in checkpoint:
            checkpoint["design"] = design
            checkpoint_path.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        return checkpoint["result"]
    full_runs = checkpoint.get("full_runs", [])
    reduced_runs = checkpoint.get("reduced_runs", [])
    if not full_runs:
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

    orders = _balanced_orders(repetitions, randomizer)
    for repetition in range(len(full_runs) + 1, repetitions + 1):
        full_first = orders[repetition - 1]
        full, reduced = _run_pair(
            case_dir,
            metadata,
            full_first,
            selected_ids=None,
            collect_metrics=repetition == 1,
            collect_state_space=collect_state_space and repetition == 1,
            state_timeout_seconds=state_timeout_seconds,
            export_root=export_root if repetition == 1 else None,
        )
        full["repetition"] = repetition
        reduced["repetition"] = repetition
        full_runs.append(full)
        reduced_runs.append(reduced)
        checkpoint_path.write_text(
            json.dumps(
                {
                    "case_id": case_dir.name,
                    "design": design,
                    "repetitions": repetitions,
                    "full_runs": full_runs,
                    "reduced_runs": reduced_runs,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    full_properties = [row for run in full_runs for row in run["properties"]]
    reduced_properties = [row for run in reduced_runs for row in run["properties"]]
    agreements = [
        left["constraint_id"] == right["constraint_id"]
        and left["actual"] == right["actual"]
        for left, right in zip(full_properties, reduced_properties)
    ]
    if not all(agreements):
        raise RuntimeError(f"full/reduced disagreement in {case_dir.name}")
    first_reduced = reduced_runs[0]["properties"]
    full_times = [run["total_seconds"] for run in full_runs]
    reduced_times = [run["total_seconds"] for run in reduced_runs]
    full_model = full_runs[0]["model"]
    mean_reduced_activities = sum(row["model"]["activities"] for row in first_reduced) / len(first_reduced)
    mean_reduced_messages = sum(row["model"]["message_flows"] for row in first_reduced) / len(first_reduced)
    per_property = []
    for definition in metadata["constraints"]:
        constraint_id = definition["constraint_id"]
        actual = next(
            row["actual"] for row in full_runs[0]["properties"] if row["constraint_id"] == constraint_id
        )
        reduced_model = next(
            row["model"] for row in first_reduced if row["constraint_id"] == constraint_id
        )
        per_property.append(
            {
                **definition,
                "actual": actual,
                "reduced_activities": reduced_model["activities"],
                "reduced_message_flows": reduced_model["message_flows"],
            }
        )
    result = {
        "case_id": case_dir.name,
        "constraints": len(metadata["constraints"]),
        "checks_per_method": len(full_properties),
        "agreements": sum(agreements),
        "true_constraints": sum(row["actual"] for row in full_runs[0]["properties"]),
        "false_constraints": sum(not row["actual"] for row in full_runs[0]["properties"]),
        "full_seconds": descriptive_statistics(full_times),
        "reduced_seconds": descriptive_statistics(reduced_times),
        "speedup": sum(full_times) / sum(reduced_times),
        "full_peak_tool_rss_bytes": descriptive_statistics(
            [float(run["peak_tool_rss_bytes"]) for run in full_runs]
        ),
        "reduced_peak_tool_rss_bytes": descriptive_statistics(
            [float(run["peak_tool_rss_bytes"]) for run in reduced_runs]
        ),
        "full_model": full_model,
        "mean_reduced_activities": mean_reduced_activities,
        "mean_reduced_message_flows": mean_reduced_messages,
        "activity_reduction_percent": 100.0
        * (1.0 - mean_reduced_activities / full_model["activities"]),
        "message_reduction_percent": 100.0
        * (1.0 - mean_reduced_messages / full_model["message_flows"]),
        "per_property": per_property,
        "full_runs": full_runs,
        "reduced_runs": reduced_runs,
    }
    checkpoint_path.write_text(
        json.dumps(
            {
                "case_id": case_dir.name,
                "design": design,
                "repetitions": repetitions,
                "full_runs": full_runs,
                "reduced_runs": reduced_runs,
                "result": result,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return result


def write_results(
    cases: list[dict[str, Any]],
    output_dir: Path,
    repetitions: int,
    warmups: int,
    random_seed: int,
    state_timeout_seconds: float,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "experiment": "paired verification on eight repeatable thesis cases",
        "design": {
            "warmups_per_case": warmups,
            "measured_repetitions_per_case": repetitions,
            "balanced_random_order": True,
            "random_seed": random_seed,
            "state_timeout_seconds_per_model": state_timeout_seconds,
        },
        "total_constraints": sum(case["constraints"] for case in cases),
        "total_checks_per_method": sum(case["checks_per_method"] for case in cases),
        "total_agreements": sum(case["agreements"] for case in cases),
        "cases": cases,
    }
    (output_dir / "real_case_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    rows = [
        {
            "case_id": case["case_id"],
            "constraints": case["constraints"],
            "checks_per_method": case["checks_per_method"],
            "agreements": case["agreements"],
            "true_constraints": case["true_constraints"],
            "false_constraints": case["false_constraints"],
            "full_activities": case["full_model"]["activities"],
            "full_message_flows": case["full_model"]["message_flows"],
            "mean_reduced_activities": case["mean_reduced_activities"],
            "mean_reduced_message_flows": case["mean_reduced_message_flows"],
            "activity_reduction_percent": case["activity_reduction_percent"],
            "message_reduction_percent": case["message_reduction_percent"],
            "full_mean_seconds": case["full_seconds"]["mean"],
            "reduced_mean_seconds": case["reduced_seconds"]["mean"],
            "speedup": case["speedup"],
            "full_lts_status": case["full_model"].get("lts_status"),
            "full_lts_states": case["full_model"].get("lts_states"),
        }
        for case in cases
    ]
    with (output_dir / "real_case_summary.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--random-seed", type=int, default=20260810)
    parser.add_argument("--state-timeout-seconds", type=float, default=30.0)
    parser.add_argument(
        "--collect-state-space",
        action="store_true",
        help="optionally materialize LTS files; disabled by default for real cases",
    )
    parser.add_argument(
        "--experiment-root",
        type=Path,
        default=REPOSITORY_ROOT / "experiments",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPOSITORY_ROOT / "results" / "verification_real_cases",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.repetitions < 2 or args.warmups < 0:
        raise ValueError("at least two repetitions and non-negative warmups are required")
    require_tools()
    cases = discover_cases(args.experiment_root)
    if len(cases) != 8:
        raise RuntimeError(f"expected eight repeatable thesis cases, found {len(cases)}")
    export_root = args.output_dir / "reduced_models"
    checkpoint_root = args.output_dir / "checkpoints"
    results = []
    for index, case_dir in enumerate(cases):
        result = run_case(
            case_dir,
            args.repetitions,
            args.warmups,
            args.random_seed + index,
            args.state_timeout_seconds,
            export_root,
            checkpoint_root,
            args.collect_state_space,
        )
        results.append(result)
        print(
            f"{case_dir.name}: agreement={result['agreements']}/"
            f"{result['checks_per_method']}, activities=-"
            f"{result['activity_reduction_percent']:.1f}%, "
            f"speedup={result['speedup']:.2f}x",
            flush=True,
        )
    write_results(
        results,
        args.output_dir,
        args.repetitions,
        args.warmups,
        args.random_seed,
        args.state_timeout_seconds,
    )


if __name__ == "__main__":
    main()
