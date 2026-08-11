"""Verify must-response and may-response on one XOR collaboration example."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from condec import formula_for_constraint, trace_satisfies  # noqa: E402
from main import create_folder_and_file, generate_mcrl2  # noqa: E402
from scripts.benchmark_verification_scale import (  # noqa: E402
    extract_collaboration_behavior,
    require_tools,
)


def may_response_formula(source: str, target: str) -> str:
    """Every reachable post-source state has at least one path to target.

    The outer box keeps the usual response quantification over every source
    occurrence.  The inner diamond changes only the continuation modality:
    target need not occur on every continuation, but it must remain reachable
    on at least one continuation.
    """
    return f"[true*.{source}]<true*.{target}>true"


def run_command(command: list[str]) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode:
        raise RuntimeError(
            f"command failed: {subprocess.list2cmdline(command)}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return completed


def check_formula(
    lps_path: Path,
    formula_path: Path,
    pbes_path: Path,
) -> dict[str, Any]:
    started = time.perf_counter()
    run_command(
        [
            "lps2pbes",
            "-c",
            str(lps_path),
            "-f",
            str(formula_path),
            str(pbes_path),
        ]
    )
    conversion_seconds = time.perf_counter() - started
    started = time.perf_counter()
    solved = run_command(["pbes2bool", str(pbes_path)])
    solving_seconds = time.perf_counter() - started
    value = solved.stdout.strip().lower()
    if value not in {"true", "false"}:
        raise RuntimeError(f"unexpected pbes2bool result: {solved.stdout!r}")
    return {
        "value": value == "true",
        "lps2pbes_seconds": conversion_seconds,
        "pbes2bool_seconds": solving_seconds,
        "total_property_seconds": conversion_seconds + solving_seconds,
        "pbes_bytes": pbes_path.stat().st_size,
    }


def maximal_traces_from_aut(aut_path: Path) -> tuple[list[list[str]], dict[str, int]]:
    """Enumerate the complete traces of this finite, acyclic demonstration LTS."""
    lines = aut_path.read_text(encoding="utf-8").splitlines()
    header = re.fullmatch(r"des\s*\((\d+),(\d+),(\d+)\)\s*", lines[0])
    if header is None:
        raise RuntimeError(f"unexpected AUT header: {lines[0]!r}")
    initial, transition_count, state_count = map(int, header.groups())
    transition = re.compile(r'^\((\d+),"(.*)",(\d+)\)$')
    outgoing: dict[int, list[tuple[str, int]]] = {}
    for line in lines[1:]:
        match = transition.fullmatch(line.strip())
        if match is None:
            raise RuntimeError(f"unexpected AUT transition: {line!r}")
        source, label, target = int(match.group(1)), match.group(2), int(match.group(3))
        outgoing.setdefault(source, []).append((label, target))

    traces: list[list[str]] = []
    pending: list[tuple[int, list[str], frozenset[int]]] = [
        (initial, [], frozenset({initial}))
    ]
    while pending:
        state, prefix, visited = pending.pop()
        next_steps = outgoing.get(state, [])
        if not next_steps:
            traces.append(prefix)
            continue
        for label, target in reversed(next_steps):
            if target in visited:
                raise RuntimeError("the demonstration LTS unexpectedly contains a cycle")
            pending.append((target, prefix + [label], visited | {target}))
    return traces, {"states": state_count, "transitions": transition_count}


def run_demo(bpmn_path: Path, output_dir: Path) -> dict[str, Any]:
    split_dir = output_dir / "split_bpmn"
    if split_dir.exists():
        shutil.rmtree(split_dir)
    split_dir.mkdir(parents=True)

    behavior, constraints = extract_collaboration_behavior(bpmn_path, split_dir)
    if constraints != [("Send_request", "Approve_request", "response")]:
        raise RuntimeError(f"unexpected constraints: {constraints!r}")

    source, target, _ = constraints[0]
    specification = generate_mcrl2(behavior.input_text())
    project_dir = output_dir / "model"
    spec_path, _ = create_folder_and_file(project_dir, specification)
    lps_path = project_dir / "model.lps"
    run_command(["mcrl22lps", str(spec_path), str(lps_path)])
    aut_path = project_dir / "model.aut"
    run_command(["lps2lts", "-oaut", str(lps_path), str(aut_path)])
    maximal_traces, lts = maximal_traces_from_aut(aut_path)

    formulae = {
        "must_response": formula_for_constraint("response", source, target),
        "may_response": may_response_formula(source, target),
    }
    checks: dict[str, Any] = {}
    for name, formula in formulae.items():
        formula_path = project_dir / f"{name}.mcf"
        pbes_path = project_dir / f"{name}.pbes"
        formula_path.write_text(formula + "\n", encoding="utf-8")
        checks[name] = {
            "formula": formula,
            **check_formula(lps_path, formula_path, pbes_path),
        }

    expected_traces = [
        ["Prepare_request", source, "Receive_request", target],
        ["Prepare_request", source, "Receive_request", "Reject_request"],
    ]
    if {tuple(trace) for trace in maximal_traces} != {
        tuple(trace) for trace in expected_traces
    }:
        raise RuntimeError(f"unexpected maximal LTS traces: {maximal_traces!r}")
    trace_records = [
        {
            "branch": "approve" if target in trace else "reject",
            "trace": trace,
            "ordinary_response_trace_satisfied": trace_satisfies(
                "response", source, target, trace
            ),
        }
        for trace in maximal_traces
    ]
    report = {
        "example": "cross-participant response after an exclusive gateway",
        "bpmn": str(bpmn_path),
        "participants": list(behavior.participant_trees),
        "participant_process_trees": {
            participant: tree
            for participant, tree in (
                line.removeprefix("RPST for ").split(": ", 1)
                for line in behavior.input_text().splitlines()
                if line.startswith("RPST for ")
            )
        },
        "message_flows": 1,
        "lts": lts,
        "constraint": {
            "type": "response",
            "source": source,
            "target": target,
        },
        "semantics": {
            "must_response": "每次 A 后，所有最大后续执行都必须最终发生 B",
            "may_response": "每次 A 后，至少存在一条后续执行能够最终发生 B",
        },
        "checks": checks,
        "maximal_model_traces": trace_records,
        "expected": {"must_response": False, "may_response": True},
    }
    report["matched_expected"] = all(
        checks[name]["value"] == expected
        for name, expected in report["expected"].items()
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "verification_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bpmn",
        type=Path,
        default=REPOSITORY_ROOT
        / "experiments"
        / "possible_response_example"
        / "collaboration.bpmn",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPOSITORY_ROOT / "results" / "possible_response_example",
    )
    return parser.parse_args()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args()
    require_tools()
    report = run_demo(args.bpmn, args.output_dir)
    print("排他网关响应约束示例")
    print(f"  必然响应: {report['checks']['must_response']['value']}")
    print(f"  可能响应: {report['checks']['may_response']['value']}")
    print(f"  与预期一致: {report['matched_expected']}")
    if not report["matched_expected"]:
        raise RuntimeError("model-checking results did not match the expected XOR case")


if __name__ == "__main__":
    main()
