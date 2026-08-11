"""Property-directed reduction of structured collaboration behaviours.

The reducer implements the conservative strategy described in Section 5.5 of
the thesis.  It operates on the extended global behaviour *before* mCRL2 code
generation: participant process trees provide the local sequence/choice/
parallel structure and message-flow records provide the cross-participant
causal edges.  For a property alphabet ``Sigma_phi`` it keeps the relevant
actions, communication endpoints on causal corridors between them, and any
fragment that cannot be proved transparent.  The remaining participant trees
and message flows form the property-specific collaboration ``C_phi``.

The implementation deliberately rejects loops and ambiguous activity labels.
Those restrictions make the executable preconditions agree with the finite,
acyclic, structured scope of the proof instead of silently applying an unsafe
slice to an unsupported model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import count
from typing import Iterable, Iterator, Mapping, Sequence, Union


class ReductionError(ValueError):
    """Raised when the conservative reduction preconditions are not met."""


@dataclass(frozen=True, order=True)
class ActionRef:
    participant: str
    label: str


@dataclass(frozen=True)
class MessageFlow:
    source: ActionRef
    target: ActionRef


@dataclass(frozen=True, order=True)
class StructureRef:
    """Virtual entry/exit node used to retain structured causal alternatives."""

    participant: str
    index: int
    role: str


@dataclass(frozen=True)
class BehaviorNode:
    """A small process-tree representation of an extended global behaviour."""

    operator: str
    label: str | None = None
    children: tuple["BehaviorNode", ...] = ()

    @staticmethod
    def action(label: str) -> "BehaviorNode":
        return BehaviorNode("action", label=label)


@dataclass(frozen=True)
class BehaviorMetrics:
    participants: int
    activities: int
    message_flows: int
    sequence_structures: int
    choice_structures: int
    parallel_structures: int
    initial_processes: int

    def as_dict(self) -> dict[str, int]:
        return {
            "participants": self.participants,
            "activities": self.activities,
            "message_flows": self.message_flows,
            "sequence_structures": self.sequence_structures,
            "choice_structures": self.choice_structures,
            "parallel_structures": self.parallel_structures,
            "initial_processes": self.initial_processes,
        }


@dataclass(frozen=True)
class CollaborationBehavior:
    participant_trees: Mapping[str, BehaviorNode]
    message_flows: tuple[MessageFlow, ...]

    @classmethod
    def from_rpst(
        cls,
        participant_expressions: Mapping[str, str],
        message_flows: Iterable[MessageFlow],
    ) -> "CollaborationBehavior":
        trees = {
            participant: parse_rpst_expression(expression)
            for participant, expression in participant_expressions.items()
        }
        behavior = cls(trees, tuple(message_flows))
        behavior._validate()
        return behavior

    def _validate(self) -> None:
        for participant, tree in self.participant_trees.items():
            labels = action_labels(tree)
            if len(labels) != len(set(labels)):
                raise ReductionError(
                    f"activity labels must be unique inside participant {participant!r}"
                )
        occurrences = self.action_occurrences()
        for flow in self.message_flows:
            if flow.source not in occurrences:
                raise ReductionError(f"message source does not exist: {flow.source}")
            if flow.target not in occurrences:
                raise ReductionError(f"message target does not exist: {flow.target}")
        targets = [flow.target for flow in self.message_flows]
        if len(targets) != len(set(targets)):
            raise ReductionError("a receive endpoint may belong to only one message flow")
        endpoints = [endpoint for flow in self.message_flows for endpoint in (flow.source, flow.target)]
        if len(endpoints) != len(set(endpoints)):
            raise ReductionError("an activity may be an endpoint of only one message flow")

    def action_occurrences(self) -> set[ActionRef]:
        return {
            ActionRef(participant, label)
            for participant, tree in self.participant_trees.items()
            for label in action_labels(tree)
        }

    def input_text(self) -> str:
        lines = [
            "Message Flow from "
            f"{flow.source.label}@{flow.source.participant} to "
            f"{flow.target.label}@{flow.target.participant}"
            for flow in self.message_flows
        ]
        lines.extend(
            f"RPST for {participant}: {render_rpst_expression(tree)}"
            for participant, tree in self.participant_trees.items()
        )
        return "\n".join(lines) + "\n"

    def metrics(self) -> BehaviorMetrics:
        counts = {"sequence": 0, "choice": 0, "parallel": 0}
        activities = 0
        for tree in self.participant_trees.values():
            activities += len(action_labels(tree))
            for node in walk(tree):
                if node.operator in counts:
                    counts[node.operator] += 1
        return BehaviorMetrics(
            participants=len(self.participant_trees),
            activities=activities,
            message_flows=len(self.message_flows),
            sequence_structures=counts["sequence"],
            choice_structures=counts["choice"],
            parallel_structures=counts["parallel"],
            initial_processes=len(self.participant_trees) + len(self.message_flows),
        )


@dataclass(frozen=True)
class ReductionResult:
    property_actions: tuple[str, ...]
    behavior: CollaborationBehavior
    retained_actions: frozenset[ActionRef]
    localized_senders: frozenset[ActionRef]
    causal_message_flows: frozenset[MessageFlow]
    retention_reasons: Mapping[ActionRef, tuple[str, ...]] = field(default_factory=dict)


def _split_children(value: str) -> list[str]:
    children: list[str] = []
    depth = 0
    start = 0
    for index, character in enumerate(value):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth < 0:
                raise ReductionError(f"unbalanced process-tree expression: {value!r}")
        elif character == "," and depth == 0:
            children.append(value[start:index])
            start = index + 1
    if depth != 0:
        raise ReductionError(f"unbalanced process-tree expression: {value!r}")
    children.append(value[start:])
    return [child.strip() for child in children if child.strip()]


def parse_rpst_expression(expression: str) -> BehaviorNode:
    value = expression.strip()
    if not value:
        raise ReductionError("empty process-tree expression")
    if len(value) >= 3 and value[0] in ".+|" and value[1] == "(" and value[-1] == ")":
        operator = {".": "sequence", "+": "choice", "|": "parallel"}[value[0]]
        children = tuple(parse_rpst_expression(item) for item in _split_children(value[2:-1]))
        if not children:
            raise ReductionError(f"empty {operator} structure")
        return BehaviorNode(operator, children=children)
    if value.startswith("*("):
        raise ReductionError("loop process trees are outside the finite acyclic reduction scope")
    if any(character in value for character in "(),"):
        raise ReductionError(f"unsupported process-tree expression: {value!r}")
    return BehaviorNode.action(value)


def render_rpst_expression(node: BehaviorNode) -> str:
    if node.operator == "action":
        if node.label is None:
            raise ReductionError("action node has no label")
        return node.label
    symbol = {"sequence": ".", "choice": "+", "parallel": "|"}.get(node.operator)
    if symbol is None:
        raise ReductionError(f"unsupported behavior operator: {node.operator}")
    return f"{symbol}({','.join(render_rpst_expression(child) for child in node.children)})"


def walk(node: BehaviorNode) -> Iterable[BehaviorNode]:
    yield node
    for child in node.children:
        yield from walk(child)


def action_labels(node: BehaviorNode) -> tuple[str, ...]:
    return tuple(
        item.label
        for item in walk(node)
        if item.operator == "action" and item.label not in {None, "tau"}
    )


GraphNode = Union[ActionRef, StructureRef]


def _action_refs(participant: str, node: BehaviorNode) -> set[ActionRef]:
    return {ActionRef(participant, label) for label in action_labels(node)}


def _structured_edges(
    participant: str,
    node: BehaviorNode,
    indices: Iterator[int],
) -> tuple[StructureRef, StructureRef, set[tuple[GraphNode, GraphNode]]]:
    """Build a linear-size graph with explicit SESE entry/exit nodes.

    Keeping gateways as virtual nodes is essential: flattening a sequence into
    all-pairs precedence edges is quadratic and loses the distinction between
    alternative causal branches.  Parallel and choice branches deliberately
    remain separate paths so the reduction closure can retain their union.
    """
    entry = StructureRef(participant, next(indices), "entry")
    exit_node = StructureRef(participant, next(indices), "exit")
    edges: set[tuple[GraphNode, GraphNode]] = set()

    if node.operator == "action":
        if node.label == "tau":
            edges.add((entry, exit_node))
        else:
            action = ActionRef(participant, node.label or "")
            edges.update(((entry, action), (action, exit_node)))
        return entry, exit_node, edges

    children = [
        _structured_edges(participant, child, indices) for child in node.children
    ]
    for _, _, child_edges in children:
        edges.update(child_edges)

    if node.operator == "sequence":
        edges.add((entry, children[0][0]))
        for earlier, later in zip(children, children[1:]):
            edges.add((earlier[1], later[0]))
        edges.add((children[-1][1], exit_node))
    elif node.operator in {"choice", "parallel"}:
        for child_entry, child_exit, _ in children:
            edges.add((entry, child_entry))
            edges.add((child_exit, exit_node))
    else:
        raise ReductionError(f"unsupported behavior operator: {node.operator}")
    return entry, exit_node, edges


def _reachability(
    start: GraphNode,
    adjacency: Mapping[GraphNode, set[GraphNode]],
) -> set[GraphNode]:
    reached = {start}
    pending = [start]
    while pending:
        current = pending.pop()
        for target in adjacency.get(current, set()):
            if target not in reached:
                reached.add(target)
                pending.append(target)
    return reached


def _causal_message_union(
    property_refs: Sequence[ActionRef],
    adjacency: Mapping[GraphNode, set[GraphNode]],
    reverse: Mapping[GraphNode, set[GraphNode]],
    message_flows: Sequence[MessageFlow],
) -> set[MessageFlow]:
    """Return every message edge on any causal path between relevant actions.

    A single shortest path is insufficient in the presence of XOR: removing a
    second alternative and replacing it by tau can create a new relevant trace.
    The union is intentionally conservative and corresponds to Algorithm 4's
    necessary closure over sequence, exclusion and parallel relations.
    """
    retained: set[MessageFlow] = set()
    descendants_by_source = {
        source: _reachability(source, adjacency) for source in property_refs
    }
    ancestors_by_target = {
        target: _reachability(target, reverse) for target in property_refs
    }
    for source in property_refs:
        descendants = descendants_by_source[source]
        for target in property_refs:
            if source == target or target not in descendants:
                continue
            corridor = descendants & ancestors_by_target[target]
            retained.update(
                flow
                for flow in message_flows
                if flow.source in corridor and flow.target in corridor
            )
    return retained


def _evaluate_guaranteed(
    participant: str,
    node: BehaviorNode,
    enabled_receives: set[ActionRef],
    receive_actions: set[ActionRef],
) -> tuple[bool, set[ActionRef]]:
    """Return (must complete after entry, actions guaranteed after entry)."""
    if node.operator == "action":
        if node.label == "tau":
            return True, set()
        action = ActionRef(participant, node.label or "")
        if action in receive_actions and action not in enabled_receives:
            return False, set()
        return True, {action}

    evaluations = [
        _evaluate_guaranteed(participant, child, enabled_receives, receive_actions)
        for child in node.children
    ]
    if node.operator == "sequence":
        guaranteed: set[ActionRef] = set()
        for completes, actions in evaluations:
            guaranteed.update(actions)
            if not completes:
                return False, guaranteed
        return True, guaranteed
    if node.operator == "choice":
        common = set.intersection(*(actions for _, actions in evaluations)) if evaluations else set()
        return all(completes for completes, _ in evaluations), common
    if node.operator == "parallel":
        guaranteed = set().union(*(actions for _, actions in evaluations))
        return all(completes for completes, _ in evaluations), guaranteed
    raise ReductionError(f"unsupported behavior operator: {node.operator}")


def _global_guarantees(
    behavior: CollaborationBehavior,
) -> tuple[set[ActionRef], set[ActionRef]]:
    receive_to_source = {flow.target: flow.source for flow in behavior.message_flows}
    receive_actions = set(receive_to_source)
    guaranteed: set[ActionRef] = set()
    while True:
        enabled_receives = {
            receive for receive, source in receive_to_source.items() if source in guaranteed
        }
        next_guaranteed: set[ActionRef] = set()
        for participant, tree in behavior.participant_trees.items():
            _, actions = _evaluate_guaranteed(
                participant, tree, enabled_receives, receive_actions
            )
            next_guaranteed.update(actions)
        if next_guaranteed == guaranteed:
            return guaranteed, enabled_receives
        guaranteed = next_guaranteed


def _find_property_actions(
    behavior: CollaborationBehavior,
    property_actions: Sequence[str],
) -> tuple[ActionRef, ...]:
    occurrences: dict[str, list[ActionRef]] = {}
    for action in behavior.action_occurrences():
        occurrences.setdefault(action.label, []).append(action)
    result: list[ActionRef] = []
    for label in property_actions:
        matches = occurrences.get(label, [])
        if not matches:
            raise ReductionError(f"property action does not exist: {label}")
        if len(matches) != 1:
            locations = ", ".join(item.participant for item in sorted(matches))
            raise ReductionError(
                f"property action {label!r} is ambiguous across participants: {locations}"
            )
        result.append(matches[0])
    return tuple(result)


def _add_reason(
    reasons: dict[ActionRef, set[str]],
    action: ActionRef,
    reason: str,
) -> bool:
    before = action in reasons
    reasons.setdefault(action, set()).add(reason)
    return not before


def _nontransparent_removed_actions(
    participant: str,
    node: BehaviorNode,
    retained: set[ActionRef],
    enabled_receives: set[ActionRef],
    receive_actions: set[ActionRef],
) -> set[ActionRef]:
    actions = _action_refs(participant, node)
    if actions.isdisjoint(retained):
        completes, _ = _evaluate_guaranteed(
            participant, node, enabled_receives, receive_actions
        )
        return set() if completes else actions
    promoted: set[ActionRef] = set()
    for child in node.children:
        promoted.update(
            _nontransparent_removed_actions(
                participant,
                child,
                retained,
                enabled_receives,
                receive_actions,
            )
        )
    return promoted


def _reduce_tree(
    participant: str,
    node: BehaviorNode,
    retained: set[ActionRef],
) -> BehaviorNode | None:
    if node.operator == "action":
        if node.label == "tau":
            return node
        return node if ActionRef(participant, node.label or "") in retained else None

    reduced_children: list[BehaviorNode] = []
    if node.operator == "choice":
        for child in node.children:
            reduced = _reduce_tree(participant, child, retained)
            reduced_children.append(reduced or BehaviorNode.action("tau"))
        # Branches with the same relevant projection may be merged (R2).
        unique: dict[str, BehaviorNode] = {}
        for child in reduced_children:
            unique.setdefault(render_rpst_expression(child), child)
        reduced_children = list(unique.values())
    else:
        reduced_children = [
            reduced
            for child in node.children
            if (reduced := _reduce_tree(participant, child, retained)) is not None
        ]

    if not reduced_children:
        return None
    if len(reduced_children) == 1:
        return reduced_children[0]
    return BehaviorNode(node.operator, children=tuple(reduced_children))


def reduce_for_property(
    behavior: CollaborationBehavior,
    property_actions: Sequence[str],
) -> ReductionResult:
    """Construct ``C_phi`` for a trace property over ``property_actions``.

    The closure follows Algorithm 4: direct property actions are retained;
    message endpoints on required causal paths are added; a retained receive
    pulls in its sender; and fragments not proved must-complete are retained
    conservatively.  R1--R4 are then applied recursively to the process trees.
    """
    if not property_actions:
        raise ReductionError("a property must reference at least one activity")
    property_refs = _find_property_actions(behavior, property_actions)
    reasons: dict[ActionRef, set[str]] = {}
    for action in property_refs:
        _add_reason(reasons, action, "property alphabet")

    all_actions = behavior.action_occurrences()
    adjacency: dict[GraphNode, set[GraphNode]] = {action: set() for action in all_actions}
    reverse: dict[GraphNode, set[GraphNode]] = {action: set() for action in all_actions}
    indices = count()
    for participant, tree in behavior.participant_trees.items():
        _, _, structural_edges = _structured_edges(participant, tree, indices)
        for source, target in structural_edges:
            adjacency.setdefault(source, set()).add(target)
            adjacency.setdefault(target, set())
            reverse.setdefault(target, set()).add(source)
            reverse.setdefault(source, set())
    for flow in behavior.message_flows:
        source, target = flow.source, flow.target
        adjacency.setdefault(source, set()).add(target)
        adjacency.setdefault(target, set())
        reverse.setdefault(target, set()).add(source)
        reverse.setdefault(source, set())

    causal_flows = _causal_message_union(
        property_refs,
        adjacency,
        reverse,
        behavior.message_flows,
    )
    for flow in causal_flows:
        _add_reason(reasons, flow.source, "causal alternative closure")
        _add_reason(reasons, flow.target, "causal alternative closure")

    receive_to_flow = {flow.target: flow for flow in behavior.message_flows}
    _, enabled_receives = _global_guarantees(behavior)
    receive_actions = set(receive_to_flow)

    while True:
        changed = False
        retained = set(reasons)
        # R4: a retained receive requires its corresponding sender.
        for receive in sorted(retained & receive_actions):
            flow = receive_to_flow[receive]
            changed |= _add_reason(reasons, flow.source, "required send endpoint")

        retained = set(reasons)
        # Transparency is a proof obligation.  If it cannot be established,
        # keep the whole fragment rather than risk an unsound reduction.
        for participant, tree in behavior.participant_trees.items():
            promoted = _nontransparent_removed_actions(
                participant,
                tree,
                retained,
                enabled_receives,
                receive_actions,
            )
            for action in sorted(promoted):
                changed |= _add_reason(reasons, action, "nontransparent fragment")
        if not changed:
            break

    retained = set(reasons)
    reduced_trees: dict[str, BehaviorNode] = {}
    for participant, tree in behavior.participant_trees.items():
        reduced = _reduce_tree(participant, tree, retained)
        if reduced is not None:
            reduced_trees[participant] = reduced

    reduced_flows = tuple(
        flow for flow in behavior.message_flows if flow.target in retained
    )
    localized_senders = frozenset(
        flow.source
        for flow in behavior.message_flows
        if flow.source in retained and flow.target not in retained
    )
    reduced_behavior = CollaborationBehavior(reduced_trees, reduced_flows)
    reduced_behavior._validate()

    # All property actions must still occur exactly once in the rebuilt model.
    reduced_actions = reduced_behavior.action_occurrences()
    missing = [action for action in property_refs if action not in reduced_actions]
    if missing:
        raise ReductionError(f"reduction removed property actions: {missing}")

    return ReductionResult(
        property_actions=tuple(property_actions),
        behavior=reduced_behavior,
        retained_actions=frozenset(retained),
        localized_senders=localized_senders,
        causal_message_flows=frozenset(causal_flows),
        retention_reasons={
            action: tuple(sorted(action_reasons))
            for action, action_reasons in sorted(reasons.items())
        },
    )
