"""Exact finite maximal-trace semantics for small collaboration behaviours.

This module is a correctness oracle, not the scalable verification engine.  It
enumerates local process-tree choices/interleavings and then explores the
asynchronous one-place message semantics.  The resulting projected maximal
trace sets allow tests to check Equation (5.7) directly.
"""

from __future__ import annotations

from itertools import product
from typing import Iterable, Sequence

from property_reduction import (
    ActionRef,
    BehaviorNode,
    CollaborationBehavior,
    ReductionError,
)


class TraceLimitExceeded(RuntimeError):
    """Raised when an oracle input is too large for exhaustive enumeration."""


def _interleavings(sequences: Sequence[tuple[str, ...]]) -> set[tuple[str, ...]]:
    if all(not sequence for sequence in sequences):
        return {()}
    result: set[tuple[str, ...]] = set()
    for index, sequence in enumerate(sequences):
        if not sequence:
            continue
        tails = list(sequences)
        tails[index] = sequence[1:]
        for suffix in _interleavings(tuple(tails)):
            result.add((sequence[0],) + suffix)
    return result


def local_complete_traces(
    node: BehaviorNode,
    *,
    max_traces: int = 20_000,
) -> tuple[tuple[str, ...], ...]:
    """Enumerate complete local traces of a finite process tree."""
    if node.operator == "action":
        return ((),) if node.label == "tau" else ((node.label or "",),)

    children = [local_complete_traces(child, max_traces=max_traces) for child in node.children]
    traces: set[tuple[str, ...]] = set()
    if node.operator == "choice":
        traces.update(trace for child in children for trace in child)
    elif node.operator == "sequence":
        for selection in product(*children):
            traces.add(tuple(action for trace in selection for action in trace))
            if len(traces) > max_traces:
                raise TraceLimitExceeded("local sequence trace limit exceeded")
    elif node.operator == "parallel":
        for selection in product(*children):
            traces.update(_interleavings(selection))
            if len(traces) > max_traces:
                raise TraceLimitExceeded("local parallel trace limit exceeded")
    else:
        raise ReductionError(f"unsupported behavior operator: {node.operator}")
    if len(traces) > max_traces:
        raise TraceLimitExceeded("local trace limit exceeded")
    return tuple(sorted(traces))


def projected_maximal_traces(
    behavior: CollaborationBehavior,
    alphabet: Iterable[str],
    *,
    max_local_combinations: int = 20_000,
    max_configurations: int = 500_000,
) -> frozenset[tuple[str, ...]]:
    """Return ``pi_alphabet(MTr(C))`` for a small finite collaboration."""
    observed = frozenset(alphabet)
    participants = tuple(behavior.participant_trees)
    local_options = tuple(
        local_complete_traces(behavior.participant_trees[participant])
        for participant in participants
    )
    combinations = 1
    for options in local_options:
        combinations *= len(options)
    if combinations > max_local_combinations:
        raise TraceLimitExceeded(
            f"local trace combinations {combinations} exceed {max_local_combinations}"
        )

    source_flow = {flow.source: index for index, flow in enumerate(behavior.message_flows)}
    target_flow = {flow.target: index for index, flow in enumerate(behavior.message_flows)}
    results: set[tuple[str, ...]] = set()
    explored = 0

    for selected in product(*local_options):
        traces = tuple(
            tuple(ActionRef(participant, label) for label in trace)
            for participant, trace in zip(participants, selected)
        )
        initial_positions = (0,) * len(participants)
        initial_messages = (0,) * len(behavior.message_flows)  # 0 unsent, 1 pending, 2 received
        pending: list[tuple[tuple[int, ...], tuple[int, ...], tuple[str, ...]]] = [
            (initial_positions, initial_messages, ())
        ]
        visited: set[tuple[tuple[int, ...], tuple[int, ...], tuple[str, ...]]] = set()

        while pending:
            positions, messages, projection = pending.pop()
            configuration = (positions, messages, projection)
            if configuration in visited:
                continue
            visited.add(configuration)
            explored += 1
            if explored > max_configurations:
                raise TraceLimitExceeded(
                    f"global configuration limit {max_configurations} exceeded"
                )

            enabled: list[tuple[int, ActionRef]] = []
            for participant_index, trace in enumerate(traces):
                position = positions[participant_index]
                if position >= len(trace):
                    continue
                action = trace[position]
                receive_index = target_flow.get(action)
                if receive_index is not None and messages[receive_index] != 1:
                    continue
                enabled.append((participant_index, action))

            if not enabled:
                results.add(projection)
                continue

            for participant_index, action in enabled:
                next_positions = list(positions)
                next_positions[participant_index] += 1
                next_messages = list(messages)
                send_index = source_flow.get(action)
                if send_index is not None:
                    if next_messages[send_index] != 0:
                        raise ReductionError(f"message sent more than once: {action}")
                    next_messages[send_index] = 1
                receive_index = target_flow.get(action)
                if receive_index is not None:
                    next_messages[receive_index] = 2
                next_projection = (
                    projection + (action.label,)
                    if action.label in observed
                    else projection
                )
                pending.append(
                    (tuple(next_positions), tuple(next_messages), next_projection)
                )

    return frozenset(results)


def assert_projection_preserved(
    original: CollaborationBehavior,
    reduced: CollaborationBehavior,
    alphabet: Iterable[str],
) -> None:
    """Raise an informative assertion if Equation (5.7) is violated."""
    observed = tuple(alphabet)
    original_projection = projected_maximal_traces(original, observed)
    reduced_projection = projected_maximal_traces(reduced, observed)
    if original_projection != reduced_projection:
        missing = sorted(original_projection - reduced_projection)
        added = sorted(reduced_projection - original_projection)
        raise AssertionError(
            "maximal-trace projection changed; "
            f"missing={missing[:10]}, added={added[:10]}"
        )
