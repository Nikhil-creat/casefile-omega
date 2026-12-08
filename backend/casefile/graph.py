"""LangGraph control flow over the same node functions, ceilings and snapshots as the native loop."""
from __future__ import annotations

from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph


class Cursor(TypedDict):
    visits: int


def drive(names: list[str], next_node: Callable[[], str | None], step: Callable[[], None], max_steps: int) -> None:
    def node(cursor: Cursor) -> Cursor:
        step()
        return {"visits": cursor["visits"] + 1}

    def route(_: Cursor) -> str:
        return next_node() or END

    builder = StateGraph(Cursor)
    targets = {name: name for name in names} | {END: END}
    for name in names:
        builder.add_node(name, node)
        builder.add_conditional_edges(name, route, targets)
    builder.add_conditional_edges(START, route, targets)
    # our own max_steps ceiling trips first; this limit is only a backstop
    builder.compile().invoke({"visits": 0}, {"recursion_limit": max_steps + 10})
