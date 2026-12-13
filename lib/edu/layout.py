"""Layered layout for prerequisite graphs, drawn as plain SVG (templates/curricula/_graph.html).

Each item goes in a column one to the right of its furthest prerequisite, so the graph reads
left to right, from foundations to what builds on them. Within a column, items keep their
given order. No JavaScript and no layout library: the graphs here are small.
"""
from __future__ import annotations

from dataclasses import dataclass

NODE_W, NODE_H = 230, 46
GAP_X, GAP_Y = 56, 18
PAD = 8
MAX_LABEL = 28


@dataclass
class Node:
    id: int
    label: str
    title: str
    href: str
    state: str          # 'done' | 'open' | 'locked' | '' (no learner state)
    x: float
    y: float


@dataclass
class Edge:
    path: str
    state: str          # 'met' when the prerequisite is done


@dataclass
class Graph:
    nodes: list
    edges: list
    width: float
    height: float
    node_w: int = NODE_W
    node_h: int = NODE_H


def layers(items) -> dict:
    """{item id: column}, from prerequisites among `items` (others are ignored). Assumes no cycles."""
    inside = {i.id: i for i in items}
    memo = {}

    def depth(item, trail=()):
        if item.id in memo:
            return memo[item.id]
        if item.id in trail:  # defensive: a cycle shouldn't exist, but don't loop forever
            return 0
        prereqs = [inside[p.id] for p in item.prerequisites if p.id in inside]
        memo[item.id] = 1 + max((depth(p, trail + (item.id,)) for p in prereqs), default=-1)
        return memo[item.id]

    return {i.id: depth(i) for i in items}


def _short(text):
    text = " ".join(str(text or "").split())
    return text if len(text) <= MAX_LABEL else text[:MAX_LABEL - 1].rstrip() + "…"


def graph_view(items, *, href, state=lambda item: "", label=lambda item: item.title,
               done=lambda item: False) -> Graph | None:
    """Positions and edge paths for `items`, or None when they have no prerequisites among them."""
    items = list(items)
    col = layers(items)
    if not any(col.values()):
        return None
    rows = {}
    nodes = {}
    for item in items:
        c = col[item.id]
        r = rows.get(c, 0)
        rows[c] = r + 1
        nodes[item.id] = Node(item.id, _short(label(item)), label(item), href(item), state(item),
                              PAD + c * (NODE_W + GAP_X), PAD + r * (NODE_H + GAP_Y))
    edges = []
    by_id = {i.id: i for i in items}
    for item in items:
        for p in item.prerequisites:
            if p.id not in nodes:
                continue
            a, b = nodes[p.id], nodes[item.id]
            x1, y1 = a.x + NODE_W, a.y + NODE_H / 2
            x2, y2 = b.x, b.y + NODE_H / 2
            mid = (x1 + x2) / 2
            edges.append(Edge(f"M{x1:.0f},{y1:.0f} C{mid:.0f},{y1:.0f} {mid:.0f},{y2:.0f} {x2 - 6:.0f},{y2:.0f}",
                              "met" if done(by_id[p.id]) else ""))
    width = PAD * 2 + (max(col.values()) + 1) * NODE_W + max(col.values()) * GAP_X
    height = PAD * 2 + max(rows.values()) * NODE_H + (max(rows.values()) - 1) * GAP_Y
    return Graph(list(nodes.values()), edges, width, height)
