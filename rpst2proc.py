"""Translate a finite process tree to an mCRL2 linear process equation.

The original prototype expanded a parallel block into every interleaving.  A
block with branch lengths ``n1..nk`` therefore produced a multinomial number
of source expressions before mCRL2 even started.  This implementation first
constructs a safe workflow net and represents its marking with Boolean process
parameters.  The specification contains one summand per workflow transition;
interleavings are generated symbolically by the mCRL2 state space.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class TreeNode:
    operator: str
    label: str | None = None
    children: tuple["TreeNode", ...] = ()


@dataclass(frozen=True)
class Transition:
    inputs: tuple[int, ...]
    action: str
    outputs: tuple[int, ...]


def _split_children(value: str) -> list[str]:
    result: list[str] = []
    depth = 0
    start = 0
    for index, character in enumerate(value):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "," and depth == 0:
            result.append(value[start:index].strip())
            start = index + 1
    result.append(value[start:].strip())
    return [child for child in result if child]


def parse_expression(expression: str) -> TreeNode:
    value = expression.strip()
    if len(value) >= 3 and value[0] in ".+|" and value[1] == "(" and value[-1] == ")":
        operator = {".": "sequence", "+": "choice", "|": "parallel"}[value[0]]
        return TreeNode(
            operator,
            children=tuple(parse_expression(child) for child in _split_children(value[2:-1])),
        )
    return TreeNode("action", label=value)


def extract_actions(structure: str) -> list[str]:
    matches = re.findall(r"[^,()+|.]+", structure)
    return sorted({match.strip() for match in matches if match.strip() != "tau"})


class WorkflowNetBuilder:
    def __init__(self) -> None:
        self.place_count = 0
        self.transitions: list[Transition] = []

    def place(self) -> int:
        place = self.place_count
        self.place_count += 1
        return place

    def transition(
        self, inputs: tuple[int, ...], action: str, outputs: tuple[int, ...]
    ) -> None:
        self.transitions.append(Transition(inputs, action, outputs))

    def compile(self, node: TreeNode, entry: int, exit_place: int) -> None:
        if node.operator == "action":
            self.transition((entry,), node.label or "tau", (exit_place,))
            return
        if not node.children:
            self.transition((entry,), "tau", (exit_place,))
            return
        if node.operator == "sequence":
            current = entry
            for index, child in enumerate(node.children):
                child_exit = exit_place if index == len(node.children) - 1 else self.place()
                self.compile(child, current, child_exit)
                current = child_exit
            return
        if node.operator == "choice":
            for child in node.children:
                self.compile(child, entry, exit_place)
            return
        if node.operator == "parallel":
            branch_entries = tuple(self.place() for _ in node.children)
            branch_exits = tuple(self.place() for _ in node.children)
            self.transition((entry,), "tau", branch_entries)
            for child, child_entry, child_exit in zip(
                node.children, branch_entries, branch_exits
            ):
                self.compile(child, child_entry, child_exit)
            self.transition(branch_exits, "tau", (exit_place,))
            return
        raise ValueError(f"unsupported process-tree operator: {node.operator}")


def _guard(transition: Transition) -> str:
    required = [f"s{place}" for place in transition.inputs]
    required.extend(f"!s{place}" for place in transition.outputs)
    return " && ".join(required) if required else "true"


def _continuation(
    process_name: str,
    place_count: int,
    transition: Transition,
) -> str:
    consumed = set(transition.inputs)
    produced = set(transition.outputs)
    arguments = []
    for place in range(place_count):
        if place in produced:
            arguments.append("true")
        elif place in consumed:
            arguments.append("false")
        else:
            arguments.append(f"s{place}")
    return f"{process_name}({','.join(arguments)})"


def convert_to_mcrl2(name: str, structure: str) -> str:
    tree = parse_expression(structure)
    builder = WorkflowNetBuilder()
    entry = builder.place()
    exit_place = builder.place()
    builder.compile(tree, entry, exit_place)

    parameters = ",".join(f"s{place}" for place in range(builder.place_count))
    initial = ["false"] * builder.place_count
    initial[entry] = "true"
    summands = [
        f"({_guard(transition)}) -> {transition.action} . "
        f"{_continuation(name, builder.place_count, transition)}"
        for transition in builder.transitions
    ]
    # The delta branch gives the final marking (and any genuine local deadlock)
    # no outgoing transition without introducing an observable termination act.
    body = " + ".join(summands + ["delta"])
    actions = extract_actions(structure)
    return (
        f"act {', '.join(actions)};\n"
        f"proc {name}({parameters}: Bool) = {body};\n"
        f"init {name}({','.join(initial)});"
    )


if __name__ == "__main__":
    print(convert_to_mcrl2("P", ".(A,+(C,.(B,|(E,D))),F)"))
