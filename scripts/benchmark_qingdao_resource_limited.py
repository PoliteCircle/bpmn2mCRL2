"""Resource-limited full/reduced verification of the large qingdao_port case."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from condec import formula_for_constraint  # noqa: E402
from main import create_folder_and_file, generate_mcrl2  # noqa: E402
from property_reduction import reduce_for_property  # noqa: E402
from scripts.benchmark_real_cases import build_metadata  # noqa: E402
from scripts.benchmark_verification_reduction import (  # noqa: E402
    BENCHMARK_TEMP_ROOT,
    ToolTimeout,
    export_reduced_model,
    lps_metrics,
    pbes_metrics,
    run_profiled,
)
from scripts.benchmark_verification_scale import (  # noqa: E402
    extract_collaboration_behavior,
    require_tools,
)


def limited_check(
    lps_path: Path,
    definition: dict[str, Any],
    output_prefix: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    formula_path = output_prefix.with_suffix(".mcf")
    pbes_path = output_prefix.with_suffix(".pbes")
    formula_path.write_text(
        formula_for_constraint(
            definition["constraint_type"],
            definition["source"],
            definition["target"],
        ),
        encoding="utf-8",
    )
    try:
        conversion = run_profiled(
            [
                "lps2pbes",
                "-c",
                str(lps_path),
                "-f",
                str(formula_path),
                str(pbes_path),
            ],
            timeout_seconds=timeout_seconds,
        )
    except ToolTimeout:
        return {
            "status": "lps2pbes_timeout",
            "timeout_seconds": timeout_seconds,
        }
    try:
        solving = run_profiled(
            ["pbes2bool", str(pbes_path)], timeout_seconds=timeout_seconds
        )
    except ToolTimeout:
        return {
            "status": "pbes2bool_timeout",
            "timeout_seconds": timeout_seconds,
            "lps2pbes_seconds": conversion.elapsed_seconds,
            "pbes_bytes": pbes_path.stat().st_size,
            **pbes_metrics(pbes_path),
        }
    value = solving.stdout.strip().lower()
    if value not in {"true", "false"}:
        raise RuntimeError(f"unexpected pbes2bool output: {solving.stdout!r}")
    return {
        "status": "completed",
        "actual": value == "true",
        "lps2pbes_seconds": conversion.elapsed_seconds,
        "pbes2bool_seconds": solving.elapsed_seconds,
        "model_check_seconds": conversion.elapsed_seconds + solving.elapsed_seconds,
        "peak_tool_rss_bytes": max(
            conversion.peak_rss_bytes, solving.peak_rss_bytes
        ),
        "pbes_bytes": pbes_path.stat().st_size,
        **pbes_metrics(pbes_path),
    }


def write_checkpoint(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def run_experiment(
    case_dir: Path,
    output_dir: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    metadata = build_metadata(case_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output_dir / "qingdao_port_resource_limited.json"
    report = (
        json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint_path.exists()
        else {
            "experiment": "resource-limited qingdao_port verification",
            "case_id": "qingdao_port",
            "pbes_tool_timeout_seconds_per_property": timeout_seconds,
            "constraints": metadata["constraints"],
            "full": {"properties": []},
            "reduced": {"properties": []},
        }
    )
    if report["pbes_tool_timeout_seconds_per_property"] != timeout_seconds:
        raise RuntimeError(
            "existing qingdao checkpoint uses a different timeout; "
            "use a fresh output directory for a different resource limit"
        )

    BENCHMARK_TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    work_dir = BENCHMARK_TEMP_ROOT / "qingdao_resource"
    work_dir.mkdir(parents=True, exist_ok=True)
    split_dir = work_dir / "split"
    if split_dir.exists():
        shutil.rmtree(split_dir)
    split_dir.mkdir()
    extraction_started = time.perf_counter()
    behavior, _ = extract_collaboration_behavior(
        case_dir / "collaboration.bpmn", split_dir
    )
    extraction_seconds = time.perf_counter() - extraction_started

    full_project = work_dir / "full"
    specification = generate_mcrl2(behavior.input_text())
    full_spec, _ = create_folder_and_file(full_project, specification)
    full_lps = full_project / "full.lps"
    linearization = run_profiled(
        ["mcrl22lps", str(full_spec), str(full_lps)],
        timeout_seconds=timeout_seconds,
    )
    report["full"].update(
        {
            "extraction_seconds": extraction_seconds,
            "linearization_seconds": linearization.elapsed_seconds,
            "linearization_peak_rss_bytes": linearization.peak_rss_bytes,
            "model": {
                **behavior.metrics().as_dict(),
                "mcrl2_bytes": full_spec.stat().st_size,
                "lps_bytes": full_lps.stat().st_size,
                **lps_metrics(full_lps),
            },
        }
    )
    existing_full = {
        row["constraint_id"] for row in report["full"].get("properties", [])
    }
    for definition in metadata["constraints"]:
        if definition["constraint_id"] in existing_full:
            continue
        result = limited_check(
            full_lps,
            definition,
            full_project / definition["constraint_id"],
            timeout_seconds,
        )
        report["full"]["properties"].append({**definition, **result})
        write_checkpoint(checkpoint_path, report)
        print(
            f"full {definition['constraint_id']}: {result['status']}"
            + (f"={result['actual']}" if result["status"] == "completed" else ""),
            flush=True,
        )

    existing_reduced = {
        row["constraint_id"] for row in report["reduced"].get("properties", [])
    }
    export_root = output_dir / "reduced_models"
    for index, definition in enumerate(metadata["constraints"], 1):
        if definition["constraint_id"] in existing_reduced:
            continue
        reduction_started = time.perf_counter()
        reduction = reduce_for_property(
            behavior, [definition["source"], definition["target"]]
        )
        reduction_seconds = time.perf_counter() - reduction_started
        reduced_specification = generate_mcrl2(reduction.behavior.input_text())
        project = work_dir / f"reduced_{index:02d}"
        spec_path, _ = create_folder_and_file(project, reduced_specification)
        lps_path = project / "reduced.lps"
        reduced_linearization = run_profiled(
            ["mcrl22lps", str(spec_path), str(lps_path)],
            timeout_seconds=timeout_seconds,
        )
        result = limited_check(
            lps_path, definition, project / "property", timeout_seconds
        )
        row = {
            **definition,
            "reduction_seconds": reduction_seconds,
            "linearization_seconds": reduced_linearization.elapsed_seconds,
            "model": {
                **reduction.behavior.metrics().as_dict(),
                "mcrl2_bytes": spec_path.stat().st_size,
                "lps_bytes": lps_path.stat().st_size,
                **lps_metrics(lps_path),
            },
            **result,
        }
        report["reduced"]["properties"].append(row)
        export_reduced_model(
            export_root,
            "qingdao_port",
            definition,
            reduction,
            reduced_specification,
        )
        write_checkpoint(checkpoint_path, report)
        print(
            f"reduced {definition['constraint_id']}: {result['status']}"
            + (f"={result['actual']}" if result["status"] == "completed" else ""),
            flush=True,
        )

    full_by_id = {row["constraint_id"]: row for row in report["full"]["properties"]}
    reduced_by_id = {
        row["constraint_id"]: row for row in report["reduced"]["properties"]
    }
    comparisons = []
    for definition in metadata["constraints"]:
        full = full_by_id[definition["constraint_id"]]
        reduced = reduced_by_id[definition["constraint_id"]]
        comparisons.append(
            {
                "constraint_id": definition["constraint_id"],
                "full_status": full["status"],
                "reduced_status": reduced["status"],
                "full_actual": full.get("actual"),
                "reduced_actual": reduced.get("actual"),
                "agreement": (
                    full.get("actual") == reduced.get("actual")
                    if full["status"] == reduced["status"] == "completed"
                    else None
                ),
            }
        )
    report["comparisons"] = comparisons
    report["full_completed"] = sum(
        row["status"] == "completed" for row in report["full"]["properties"]
    )
    report["reduced_completed"] = sum(
        row["status"] == "completed" for row in report["reduced"]["properties"]
    )
    report["completed_agreements"] = sum(
        row["agreement"] is True for row in comparisons
    )
    write_checkpoint(checkpoint_path, report)

    with (output_dir / "qingdao_port_resource_limited.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(comparisons[0]))
        writer.writeheader()
        writer.writerows(comparisons)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout-seconds", type=float, default=180.0)
    parser.add_argument(
        "--case-dir",
        type=Path,
        default=REPOSITORY_ROOT / "experiments" / "qingdao_port",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPOSITORY_ROOT / "results" / "verification_real_cases",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.timeout_seconds <= 0:
        raise ValueError("timeout must be positive")
    require_tools()
    report = run_experiment(args.case_dir, args.output_dir, args.timeout_seconds)
    print(
        f"qingdao_port: full={report['full_completed']}/9, "
        f"reduced={report['reduced_completed']}/9, "
        f"agreements={report['completed_agreements']}",
        flush=True,
    )


if __name__ == "__main__":
    main()
