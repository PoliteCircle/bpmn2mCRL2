"""Run the scalable BPMN-to-mCRL2 collaboration-verification experiment."""

from __future__ import annotations

import argparse
import csv
import json
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

import pm4py  # noqa: E402

from main import (  # noqa: E402
    _sanitize_name,
    create_folder_and_file,
    extract_process_by_id,
    generate_bpmn_for_process,
    generate_mcrl2,
    output_message_flows,
    parse_bpmn,
    parse_input,
)
from condec import formula_for_constraint  # noqa: E402
from property_reduction import (  # noqa: E402
    ActionRef,
    CollaborationBehavior,
    MessageFlow,
)


def run_command(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if completed.returncode:
        quoted = subprocess.list2cmdline(command)
        raise RuntimeError(
            f"Command failed ({completed.returncode}): {quoted}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return completed


def require_tools() -> None:
    missing = [name for name in ("mcrl22lps", "lps2pbes", "pbes2bool", "lps2lts") if shutil.which(name) is None]
    if missing:
        raise RuntimeError(f"Missing mCRL2 tools: {', '.join(missing)}")


def process_tree_expression(bpmn_path: Path) -> str:
    bpmn = pm4py.read_bpmn(str(bpmn_path))
    tree = pm4py.convert_to_process_tree(bpmn)
    return (
        str(tree)
        .replace("->", ".")
        .replace("'", "")
        .replace(" ", "")
        .replace("+", "|")
        .replace("X", "+")
    )


def extract_collaboration_behavior(
    bpmn_path: Path,
    split_dir: Path,
) -> tuple[CollaborationBehavior, list[tuple[str, str, str]]]:
    collaboration, participants, message_flows, processes, bpmndi, constraints, _ = parse_bpmn(str(bpmn_path))
    participant_expressions: dict[str, str] = {}

    for participant in participants:
        process_id = participant.attrib["processRef"]
        process = extract_process_by_id(processes, process_id)
        if process is None:
            raise RuntimeError(f"Missing process {process_id}")
        participant_name = _sanitize_name(participant.attrib.get("name", process_id))
        output_path = split_dir / f"{participant_name}.bpmn"
        generate_bpmn_for_process(collaboration, process, bpmndi, str(output_path))
        participant_expressions[participant_name] = process_tree_expression(output_path)

    parsed_flows, _ = parse_input(output_message_flows(message_flows, processes, participants))
    flow_records = []
    for source, target, source_process, target_process in parsed_flows:
        if source_process is None or target_process is None:
            raise RuntimeError("property reduction requires participant-qualified message endpoints")
        flow_records.append(
            MessageFlow(
                ActionRef(source_process, source),
                ActionRef(target_process, target),
            )
        )
    behavior = CollaborationBehavior.from_rpst(participant_expressions, flow_records)
    return behavior, constraints


def translate_bpmn(bpmn_path: Path, split_dir: Path) -> tuple[str, list[tuple[str, str, str]]]:
    behavior, constraints = extract_collaboration_behavior(bpmn_path, split_dir)

    return generate_mcrl2(behavior.input_text()), constraints


def formula_for_response(source: str, target: str) -> str:
    return formula_for_constraint("response", source, target)


def parse_aut_counterexample(aut_path: Path) -> list[str]:
    """Return a shortest non-tau path to a terminal state in an evidence LTS."""
    header_re = re.compile(r"des\s*\((\d+),")
    transition_re = re.compile(r'^\((\d+),"(.*)",(\d+)\)$')
    lines = aut_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return []
    header = header_re.search(lines[0])
    if header is None:
        return []
    initial = int(header.group(1))
    outgoing: dict[int, list[tuple[str, int]]] = {}
    states = {initial}
    for line in lines[1:]:
        match = transition_re.match(line.strip())
        if match is None:
            continue
        source, label, target = int(match.group(1)), match.group(2), int(match.group(3))
        outgoing.setdefault(source, []).append((label, target))
        states.update((source, target))
    terminals = states - set(outgoing)
    queue: deque[int] = deque([initial])
    previous: dict[int, tuple[int, str] | None] = {initial: None}
    terminal: int | None = initial if initial in terminals else None
    while queue and terminal is None:
        state = queue.popleft()
        for label, target in outgoing.get(state, []):
            if target in previous:
                continue
            previous[target] = (state, label)
            if target in terminals:
                terminal = target
                break
            queue.append(target)
    if terminal is None:
        return []
    labels: list[str] = []
    cursor = terminal
    while previous[cursor] is not None:
        parent, label = previous[cursor]  # type: ignore[misc]
        if label not in {"tau", "Terminate"}:
            labels.append(label)
        cursor = parent
    labels.reverse()
    return labels


def run_scale(case_dir: Path, repetitions: int, capture_counterexample: bool) -> dict[str, Any]:
    metadata = json.loads((case_dir / "constraints.json").read_text(encoding="utf-8"))
    bpmn_path = case_dir / "collaboration.bpmn"
    constraints_by_key = {
        (item["source"], item["target"]): item for item in metadata["constraints"]
    }
    runs: list[dict[str, Any]] = []
    representative_counterexample: dict[str, Any] | None = None

    for repetition in range(1, repetitions + 1):
        with tempfile.TemporaryDirectory(prefix=f"bpmn2mcrl2_{metadata['scale_id']}_") as temporary:
            work_dir = Path(temporary)
            split_dir = work_dir / "split"
            split_dir.mkdir()

            total_start = time.perf_counter()
            translation_start = time.perf_counter()
            specification, parsed_constraints = translate_bpmn(bpmn_path, split_dir)
            translation_seconds = time.perf_counter() - translation_start

            if len(parsed_constraints) != len(metadata["constraints"]):
                raise RuntimeError(
                    f"Expected {len(metadata['constraints'])} constraints, parsed {len(parsed_constraints)}"
                )

            project_dir = work_dir / "mcrl2"
            spec_path, _ = create_folder_and_file(project_dir, specification)
            lps_path = project_dir / "model.lps"
            linearization_start = time.perf_counter()
            run_command(["mcrl22lps", str(spec_path), str(lps_path)])
            linearization_seconds = time.perf_counter() - linearization_start

            property_rows: list[dict[str, Any]] = []
            counterexample_candidate: tuple[dict[str, Any], Path, Path] | None = None
            for property_index, (source, target, constraint_type) in enumerate(parsed_constraints, 1):
                definition = constraints_by_key[(source, target)]
                property_path = project_dir / f"property_{property_index:02d}.mcf"
                pbes_path = project_dir / f"property_{property_index:02d}.pbes"
                evidence_path = project_dir / f"property_{property_index:02d}.evidence.lps"
                property_path.write_text(
                    formula_for_constraint(constraint_type, source, target),
                    encoding="utf-8",
                )

                check_start = time.perf_counter()
                run_command(["lps2pbes", "-c", str(lps_path), "-f", str(property_path), str(pbes_path)])
                bool_process = run_command(
                    [
                        "pbes2bool",
                        f"--evidence-file={evidence_path}",
                        f"--file={lps_path}",
                        str(pbes_path),
                    ]
                )
                model_check_seconds = time.perf_counter() - check_start
                result_text = bool_process.stdout.strip().lower()
                if result_text not in {"true", "false"}:
                    raise RuntimeError(f"Unexpected pbes2bool output: {bool_process.stdout!r}")
                actual = result_text == "true"
                property_rows.append(
                    {
                        "constraint_id": definition["constraint_id"],
                        "source": source,
                        "target": target,
                        "expected": definition["expected"],
                        "actual": actual,
                        "matched": actual == definition["expected"],
                        "model_check_seconds": model_check_seconds,
                    }
                )

                if (
                    capture_counterexample
                    and representative_counterexample is None
                    and counterexample_candidate is None
                    and not actual
                    and evidence_path.exists()
                ):
                    aut_path = project_dir / f"property_{property_index:02d}.evidence.aut"
                    counterexample_candidate = (definition, evidence_path, aut_path)

            total_seconds = time.perf_counter() - total_start
            # Evidence rendering is retained for interpretability, but excluded
            # from the comparable end-to-end verification timing.
            if counterexample_candidate is not None:
                definition, evidence_path, aut_path = counterexample_candidate
                run_command(["lps2lts", "-oaut", str(evidence_path), str(aut_path)])
                representative_counterexample = {
                    "constraint_id": definition["constraint_id"],
                    "source": definition["source"],
                    "target": definition["target"],
                    "actions": parse_aut_counterexample(aut_path),
                }
            runs.append(
                {
                    "repetition": repetition,
                    "translation_seconds": translation_seconds,
                    "linearization_seconds": linearization_seconds,
                    "property_seconds": sum(row["model_check_seconds"] for row in property_rows),
                    "total_seconds": total_seconds,
                    "properties": property_rows,
                }
            )

    all_properties = [row for run in runs for row in run["properties"]]
    totals = [run["total_seconds"] for run in runs]
    sorted_totals = sorted(totals)
    p95_index = max(0, min(len(sorted_totals) - 1, int(0.95 * len(sorted_totals) + 0.999999) - 1))
    return {
        **{key: metadata[key] for key in ("scale_id", "participants", "message_flows", "parallel_blocks", "transactions")},
        "constraints": len(metadata["constraints"]),
        "expected_true": sum(1 for item in metadata["constraints"] if item["expected"]),
        "expected_false": sum(1 for item in metadata["constraints"] if not item["expected"]),
        "checks": len(all_properties),
        "matched": sum(1 for row in all_properties if row["matched"]),
        "mean_seconds": statistics.fmean(totals),
        "p95_seconds": sorted_totals[p95_index],
        "mean_translation_seconds": statistics.fmean(run["translation_seconds"] for run in runs),
        "mean_linearization_seconds": statistics.fmean(run["linearization_seconds"] for run in runs),
        "mean_property_seconds": statistics.fmean(run["property_seconds"] for run in runs),
        "counterexample": representative_counterexample,
        "runs": runs,
    }


def write_results(results: list[dict[str, Any]], output_dir: Path, repetitions: int) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "experiment": "scalable collaboration-process verification",
        "repetitions_per_scale": repetitions,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "python_version": sys.version,
        "pm4py_version": pm4py.__version__,
        "mcrl2_version": run_command(["mcrl22lps", "--version"]).stdout.splitlines()[0],
        "scales": results,
    }
    (output_dir / "verification_scale_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    fieldnames = [
        "scale_id",
        "participants",
        "message_flows",
        "parallel_blocks",
        "constraints",
        "checks",
        "matched",
        "mean_seconds",
        "p95_seconds",
        "mean_translation_seconds",
        "mean_linearization_seconds",
        "mean_property_seconds",
    ]
    with (output_dir / "verification_scale_summary.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument(
        "--benchmark-root",
        type=Path,
        default=REPOSITORY_ROOT / "experiments" / "verification_scale",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPOSITORY_ROOT / "results" / "verification_scale",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.repetitions < 1:
        raise ValueError("--repetitions must be positive")
    require_tools()
    manifest = json.loads((args.benchmark_root / "manifest.json").read_text(encoding="utf-8"))
    results = []
    for index, model in enumerate(manifest["models"]):
        case_dir = args.benchmark_root / model["scale_id"]
        result = run_scale(case_dir, args.repetitions, capture_counterexample=index == 0)
        results.append(result)
        print(
            f"{result['scale_id']}: matched={result['matched']}/{result['checks']}, "
            f"mean={result['mean_seconds']:.4f}s, p95={result['p95_seconds']:.4f}s"
        )
    write_results(results, args.output_dir, args.repetitions)


if __name__ == "__main__":
    main()
