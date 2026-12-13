"""Prerequisite graphs over courses, modules, lessons or learning objectives.

Works on any model with a `prerequisites` list (see `models/curriculum.py`). Edges are
"dependent requires prerequisite", and the graph must stay acyclic: use `add_prerequisite`
rather than appending to `.prerequisites` directly.
"""


class PrerequisiteCycleError(ValueError):
    pass


def _reaches(start, target):
    """True if `target` is `start` or one of its (transitive) prerequisites."""
    seen, stack = set(), [start]
    while stack:
        node = stack.pop()
        if node is target:
            return True
        if id(node) in seen:
            continue
        seen.add(id(node))
        stack.extend(node.prerequisites)
    return False


def add_prerequisite(dependent, prerequisite):
    """Record that `dependent` requires `prerequisite`. Idempotent; refuses self-loops and cycles."""
    if type(dependent) is not type(prerequisite):
        raise TypeError('a prerequisite must be the same kind of thing as its dependent')
    if prerequisite in dependent.prerequisites:
        return
    if _reaches(prerequisite, dependent):
        raise PrerequisiteCycleError(f'{prerequisite!r} already (transitively) requires {dependent!r}')
    dependent.prerequisites.append(prerequisite)


def set_prerequisites(dependent, prerequisites):
    """Replace `dependent`'s prerequisites, checking each for cycles. All or nothing."""
    old = list(dependent.prerequisites)
    dependent.prerequisites = []
    try:
        for p in prerequisites:
            add_prerequisite(dependent, p)
    except Exception:
        dependent.prerequisites = old
        raise


def topological_order(items):
    """`items` ordered so every prerequisite (within `items`) comes before its dependents.

    Ties keep the input order, so pass items already sorted by their `order`/position.
    """
    items = list(items)
    inside = {id(i) for i in items}
    pending = {id(i): sum(1 for p in i.prerequisites if id(p) in inside) for i in items}
    dependents = {id(i): [] for i in items}
    for i in items:
        for p in i.prerequisites:
            if id(p) in inside:
                dependents[id(p)].append(i)
    ready = [i for i in items if pending[id(i)] == 0]
    out = []
    while ready:
        node = ready.pop(0)
        out.append(node)
        for d in dependents[id(node)]:
            pending[id(d)] -= 1
            if pending[id(d)] == 0:
                ready.append(d)
        ready.sort(key=items.index)
    if len(out) != len(items):
        raise PrerequisiteCycleError('prerequisite cycle among the given items')
    return out


def learnable_next(items, done_ids):
    """Items not yet done whose prerequisites are all done ("what can I learn next").

    Prerequisites outside `items` count too: an unmet one anywhere blocks the item.
    """
    done_ids = set(done_ids)
    return [i for i in items
            if i.id not in done_ids and all(p.id in done_ids for p in i.prerequisites)]
