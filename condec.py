"""ConDec constraints and their finite maximal-trace mCRL2 formulae."""

from __future__ import annotations

from typing import Iterable, Sequence


SUPPORTED_CONSTRAINTS = (
    "responded_existence",
    "coexistence",
    "response",
    "precedence",
    "succession",
)

_ALIASES = {
    "response_existence": "responded_existence",
    "respondedexistence": "responded_existence",
    "co_existence": "coexistence",
    "co-existence": "coexistence",
}


def normalise_constraint_type(constraint_type: str) -> str:
    value = constraint_type.strip().lower().replace(" ", "_")
    value = _ALIASES.get(value, value)
    if value not in SUPPORTED_CONSTRAINTS:
        raise ValueError(
            f"unsupported ConDec constraint {constraint_type!r}; "
            f"expected one of {', '.join(SUPPORTED_CONSTRAINTS)}"
        )
    return value


def _eventually(action: str) -> str:
    # On finite maximal traces, <true>true prevents a deadlock before action.
    return f"(mu X.([!{action}]X && <true>true))"


def formula_for_constraint(constraint_type: str, source: str, target: str) -> str:
    """Translate one of Table 5-2's five ConDec patterns to modal mu-calculus.

    The first two formulae are written in a path-local form.  This matters for
    branching models: a global implication between two inevitability formulae
    can become vacuously true merely because an unrelated branch omits the
    source.  The regular prefix keeps the implication on the same maximal
    execution, matching the LTL/ConDec trace semantics.
    """
    kind = normalise_constraint_type(constraint_type)
    responded = f"[(!{target})*.{source}]{_eventually(target)}"
    response = f"[true*.{source}]{_eventually(target)}"
    precedence = f"[(!{source})*.{target}]false"
    if kind == "responded_existence":
        return responded
    if kind == "coexistence":
        reverse = f"[(!{source})*.{target}]{_eventually(source)}"
        return f"({responded}) && ({reverse})"
    if kind == "response":
        return response
    if kind == "precedence":
        return precedence
    return f"({response}) && ({precedence})"


def trace_satisfies(
    constraint_type: str,
    source: str,
    target: str,
    trace: Sequence[str],
) -> bool:
    """Executable finite-trace oracle for the five ConDec patterns."""
    kind = normalise_constraint_type(constraint_type)
    source_positions = [index for index, action in enumerate(trace) if action == source]
    target_positions = [index for index, action in enumerate(trace) if action == target]
    if kind == "responded_existence":
        return not source_positions or bool(target_positions)
    if kind == "coexistence":
        return bool(source_positions) == bool(target_positions)
    if kind == "response":
        return all(any(target > source_index for target in target_positions) for source_index in source_positions)
    if kind == "precedence":
        return all(any(source < target_index for source in source_positions) for target_index in target_positions)
    return trace_satisfies("response", source, target, trace) and trace_satisfies(
        "precedence", source, target, trace
    )


def traces_satisfy(
    constraint_type: str,
    source: str,
    target: str,
    traces: Iterable[Sequence[str]],
) -> bool:
    return all(
        trace_satisfies(constraint_type, source, target, trace) for trace in traces
    )
