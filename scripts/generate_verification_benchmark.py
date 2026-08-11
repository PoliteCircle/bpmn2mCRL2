"""Generate the six multi-dimensional collaboration-verification benchmarks.

The participant/message-flow scales deliberately match the expanded anomaly-
detection experiment.  In addition to raw size, the models vary structured
parallelism, exclusive choice, worker-to-worker message chains and property
locality.  Every model embeds positive and negative controls for all five
ConDec patterns used in Table 5-2 of the thesis.
"""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path


BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL"
CONSTRAINT_NS = "https://example.org/bpmn/constraint"
ET.register_namespace("bpmn", BPMN_NS)
ET.register_namespace("constraint", CONSTRAINT_NS)


def qn(local: str) -> str:
    return f"{{{BPMN_NS}}}{local}"


def cqn(local: str) -> str:
    return f"{{{CONSTRAINT_NS}}}{local}"


@dataclass(frozen=True)
class Scale:
    scale_id: str
    participants: int
    message_flows: int
    parallel_blocks: int
    xor_blocks: int
    chain_links: int


@dataclass(frozen=True)
class Constraint:
    constraint_id: str
    constraint_type: str
    source: str
    target: str
    locality: str
    expected: bool
    description: str


SCALES = (
    Scale("scale_01", 5, 12, 1, 1, 1),
    Scale("scale_02", 7, 20, 2, 2, 2),
    Scale("scale_03", 9, 32, 3, 3, 4),
    Scale("scale_04", 12, 48, 4, 4, 6),
    Scale("scale_05", 16, 72, 5, 5, 8),
    Scale("scale_06", 20, 96, 6, 6, 10),
)


class ProcessBuilder:
    def __init__(self, process: ET.Element, prefix: str) -> None:
        self.process = process
        self.prefix = prefix
        self.flow_index = 0

    def node(self, kind: str, node_id: str, name: str | None = None) -> ET.Element:
        attributes = {"id": node_id}
        if name is not None:
            attributes["name"] = name
        return ET.SubElement(self.process, qn(kind), attributes)

    def flow(self, source: ET.Element, target: ET.Element) -> None:
        self.flow_index += 1
        ET.SubElement(
            self.process,
            qn("sequenceFlow"),
            {
                "id": f"Flow_{self.prefix}_{self.flow_index:04d}",
                "sourceRef": source.attrib["id"],
                "targetRef": target.attrib["id"],
            },
        )


def _transaction_worker(transaction: int, participant_count: int) -> int:
    return 1 + ((transaction - 1) % (participant_count - 1))


def _distributed_positions(first: int, last: int, count: int) -> set[int]:
    if count <= 0:
        return set()
    candidates = list(range(first, last + 1))
    if count >= len(candidates):
        return set(candidates)
    if count == 1:
        return {candidates[0]}
    return {
        candidates[round(index * (len(candidates) - 1) / (count - 1))]
        for index in range(count)
    }


def _parallel_pair_starts(transaction_count: int, block_count: int) -> set[int]:
    candidates = list(range(1, transaction_count, 2))
    if not candidates or block_count <= 0:
        return set()
    if block_count >= len(candidates):
        return set(candidates)
    if block_count == 1:
        return {candidates[0]}
    return {
        candidates[round(index * (len(candidates) - 1) / (block_count - 1))]
        for index in range(block_count)
    }


def _build_constraints(transaction_count: int, first_audit: int) -> list[Constraint]:
    middle = max(2, transaction_count // 2)
    last = transaction_count
    audit = f"Audit_{first_audit:03d}"
    skip = f"Skip_{first_audit:03d}"
    return [
        Constraint(
            "C01_responded_existence_positive",
            "responded_existence",
            audit,
            f"Issue_{last:03d}",
            "choice_sensitive_long_range",
            True,
            "若可选审计发生，则后续末批任务必然被下发。",
        ),
        Constraint(
            "C02_responded_existence_negative",
            "responded_existence",
            "Issue_001",
            audit,
            "choice_sensitive_long_range",
            False,
            "首批任务总会下发，但可选择跳过审计。",
        ),
        Constraint(
            "C03_coexistence_positive",
            "coexistence",
            "Issue_001",
            "Accept_001",
            "intra_participant",
            True,
            "首批下发与首批结果接收共同出现。",
        ),
        Constraint(
            "C04_coexistence_negative",
            "coexistence",
            audit,
            skip,
            "exclusive_choice",
            False,
            "审计与跳过审计位于互斥分支，不能共同出现。",
        ),
        Constraint(
            "C05_response_positive",
            "response",
            f"Issue_{middle:03d}",
            f"Accept_{middle:03d}",
            "intra_participant",
            True,
            "中间批次下发后最终接收处理结果。",
        ),
        Constraint(
            "C06_response_negative",
            "response",
            f"Accept_{middle:03d}",
            f"Issue_{middle:03d}",
            "intra_participant_reverse",
            False,
            "结果接收后不会重新发生同一批次的下发。",
        ),
        Constraint(
            "C07_precedence_positive",
            "precedence",
            "Issue_001",
            "Receive_001",
            "adjacent_message",
            True,
            "参与方接收首批任务前必有协调方下发。",
        ),
        Constraint(
            "C08_precedence_negative",
            "precedence",
            "Receive_001",
            "Issue_001",
            "adjacent_message_reverse",
            False,
            "首批下发不可能以前置接收为条件。",
        ),
        Constraint(
            "C09_succession_positive",
            "succession",
            "Complete_001",
            f"Receive_{last:03d}",
            "cross_participant_long_range",
            True,
            "首批完成先于末批接收，且首批完成后最终进入末批。",
        ),
        Constraint(
            "C10_succession_negative",
            "succession",
            f"Receive_{last:03d}",
            "Complete_001",
            "cross_participant_long_range_reverse",
            False,
            "末批接收与首批完成的后继方向故意颠倒。",
        ),
    ]


def _append_choice(
    builder: ProcessBuilder,
    current: ET.Element,
    position: int,
    tasks: dict[str, ET.Element],
) -> ET.Element:
    split = builder.node("exclusiveGateway", f"ChoiceSplit_{position:03d}")
    join = builder.node("exclusiveGateway", f"ChoiceJoin_{position:03d}")
    audit = builder.node("task", f"Coordinator_Audit_{position:03d}", f"Audit_{position:03d}")
    skip = builder.node("task", f"Coordinator_Skip_{position:03d}", f"Skip_{position:03d}")
    tasks[audit.attrib["name"]] = audit
    tasks[skip.attrib["name"]] = skip
    builder.flow(current, split)
    builder.flow(split, audit)
    builder.flow(split, skip)
    builder.flow(audit, join)
    builder.flow(skip, join)
    return join


def generate_scale(scale: Scale, output_dir: Path) -> dict[str, object]:
    if scale.message_flows % 2:
        raise ValueError("request/result benchmark requires an even message-flow count")
    transactions = scale.message_flows // 2
    definitions = ET.Element(
        qn("definitions"),
        {
            "id": f"Definitions_{scale.scale_id}",
            "targetNamespace": "https://example.org/bpmn2mcrl2/verification-scale",
            "exporter": "bpmn2mCRL2 multi-dimensional verification benchmark",
            "exporterVersion": "2.0",
        },
    )
    collaboration = ET.SubElement(
        definitions, qn("collaboration"), {"id": f"Collaboration_{scale.scale_id}"}
    )

    processes: list[ET.Element] = []
    for participant in range(scale.participants):
        process_id = (
            "Process_Coordinator"
            if participant == 0
            else f"Process_Participant_{participant:02d}"
        )
        name = "Coordinator" if participant == 0 else f"Participant_{participant:02d}"
        ET.SubElement(
            collaboration,
            qn("participant"),
            {"id": f"Pool_{participant:02d}", "name": name, "processRef": process_id},
        )
        processes.append(
            ET.SubElement(definitions, qn("process"), {"id": process_id, "isExecutable": "false"})
        )

    coordinator = ProcessBuilder(processes[0], "Coordinator")
    start = coordinator.node("startEvent", "Start_Coordinator")
    end = coordinator.node("endEvent", "End_Coordinator")
    coordinator_tasks: dict[str, ET.Element] = {}
    parallel_starts = _parallel_pair_starts(transactions, scale.parallel_blocks)
    choice_positions = _distributed_positions(1, transactions, scale.xor_blocks)
    current = start
    transaction = 1
    while transaction <= transactions:
        completed_positions: tuple[int, ...]
        if transaction in parallel_starts and transaction + 1 <= transactions:
            split = coordinator.node("parallelGateway", f"ParallelSplit_{transaction:03d}")
            join = coordinator.node("parallelGateway", f"ParallelJoin_{transaction:03d}")
            coordinator.flow(current, split)
            for branch in (transaction, transaction + 1):
                issue = coordinator.node("task", f"Coordinator_Issue_{branch:03d}", f"Issue_{branch:03d}")
                accept = coordinator.node("task", f"Coordinator_Accept_{branch:03d}", f"Accept_{branch:03d}")
                coordinator_tasks[issue.attrib["name"]] = issue
                coordinator_tasks[accept.attrib["name"]] = accept
                coordinator.flow(split, issue)
                coordinator.flow(issue, accept)
                coordinator.flow(accept, join)
            current = join
            completed_positions = (transaction, transaction + 1)
            transaction += 2
        else:
            issue = coordinator.node("task", f"Coordinator_Issue_{transaction:03d}", f"Issue_{transaction:03d}")
            accept = coordinator.node("task", f"Coordinator_Accept_{transaction:03d}", f"Accept_{transaction:03d}")
            coordinator_tasks[issue.attrib["name"]] = issue
            coordinator_tasks[accept.attrib["name"]] = accept
            coordinator.flow(current, issue)
            coordinator.flow(issue, accept)
            current = accept
            completed_positions = (transaction,)
            transaction += 1
        for position in completed_positions:
            if position in choice_positions:
                current = _append_choice(coordinator, current, position, coordinator_tasks)
    coordinator.flow(current, end)

    chain_targets = _distributed_positions(2, transactions, scale.chain_links)
    worker_tasks: dict[str, ET.Element] = {}
    for participant in range(1, scale.participants):
        builder = ProcessBuilder(processes[participant], f"Participant_{participant:02d}")
        start = builder.node("startEvent", f"Start_Participant_{participant:02d}")
        end = builder.node("endEvent", f"End_Participant_{participant:02d}")
        current = start
        assigned = [
            index
            for index in range(1, transactions + 1)
            if _transaction_worker(index, scale.participants) == participant
        ]
        for index in assigned:
            receive = builder.node("task", f"Participant_{participant:02d}_Receive_{index:03d}", f"Receive_{index:03d}")
            complete = builder.node("task", f"Participant_{participant:02d}_Complete_{index:03d}", f"Complete_{index:03d}")
            worker_tasks[receive.attrib["name"]] = receive
            worker_tasks[complete.attrib["name"]] = complete
            builder.flow(current, receive)
            builder.flow(receive, complete)
            current = complete
            if index + 1 in chain_targets:
                handoff = builder.node(
                    "task",
                    f"Participant_{participant:02d}_Handoff_{index + 1:03d}",
                    f"Handoff_{index + 1:03d}",
                )
                worker_tasks[handoff.attrib["name"]] = handoff
                builder.flow(current, handoff)
                current = handoff
        builder.flow(current, end)

    for index in range(1, transactions + 1):
        dispatch_source = (
            worker_tasks[f"Handoff_{index:03d}"]
            if index in chain_targets
            else coordinator_tasks[f"Issue_{index:03d}"]
        )
        receive = worker_tasks[f"Receive_{index:03d}"]
        complete = worker_tasks[f"Complete_{index:03d}"]
        accept = coordinator_tasks[f"Accept_{index:03d}"]
        topology = "Chain" if index in chain_targets else "Dispatch"
        ET.SubElement(
            collaboration,
            qn("messageFlow"),
            {
                "id": f"Message_{topology}_{index:03d}",
                "name": f"{topology}_{index:03d}",
                "sourceRef": dispatch_source.attrib["id"],
                "targetRef": receive.attrib["id"],
            },
        )
        ET.SubElement(
            collaboration,
            qn("messageFlow"),
            {
                "id": f"Message_Result_{index:03d}",
                "name": f"Result_{index:03d}",
                "sourceRef": complete.attrib["id"],
                "targetRef": accept.attrib["id"],
            },
        )

    constraints = _build_constraints(transactions, min(choice_positions))
    activities = coordinator_tasks | worker_tasks
    for constraint in constraints:
        ET.SubElement(
            collaboration,
            qn("messageFlow"),
            {
                "id": f"Constraint_{constraint.constraint_id}",
                "name": constraint.constraint_id,
                "sourceRef": activities[constraint.source].attrib["id"],
                "targetRef": activities[constraint.target].attrib["id"],
                cqn("declarative"): constraint.constraint_type,
                cqn("expected"): str(constraint.expected).lower(),
            },
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    bpmn_path = output_dir / "collaboration.bpmn"
    ET.indent(definitions, space="  ")
    ET.ElementTree(definitions).write(bpmn_path, encoding="utf-8", xml_declaration=True)
    metadata = {
        **asdict(scale),
        "transactions": transactions,
        "constraint_types": sorted({item.constraint_type for item in constraints}),
        "locality_classes": sorted({item.locality for item in constraints}),
        "constraints": [asdict(item) for item in constraints],
        "bpmn_sha256": hashlib.sha256(bpmn_path.read_bytes()).hexdigest(),
    }
    (output_dir / "constraints.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metadata


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "experiments" / "verification_scale"
    manifest = {
        "description": "协作业务流程验证的多维规模基准",
        "scale_basis": "参与方数和消息流数与异常检测扩展实验保持一致",
        "dimensions": [
            "participants",
            "message_flows",
            "parallel_blocks",
            "xor_blocks",
            "chain_links",
            "constraint_type",
            "property_locality",
        ],
        "models": [],
    }
    for scale in SCALES:
        metadata = generate_scale(scale, root / scale.scale_id)
        manifest["models"].append(metadata)
        print(
            f"{scale.scale_id}: participants={scale.participants}, "
            f"messages={scale.message_flows}, constraints={len(metadata['constraints'])}"
        )
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
