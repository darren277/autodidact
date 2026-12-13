"""Bloom's taxonomy levels, stored in their revised (Anderson & Krathwohl, 2001) form.

The original (1956) names are still accepted on input and mapped to the revised ones.
Kept free of LLM imports so models and migrations can use it.
"""

# Lowest to highest cognitive demand.
BLOOMS_LEVELS = ('remember', 'understand', 'apply', 'analyze', 'evaluate', 'create')

# Original taxonomy name -> revised level. Synthesis became Create and moved above Evaluate.
ORIGINAL_TO_REVISED = {
    'knowledge': 'remember',
    'comprehension': 'understand',
    'application': 'apply',
    'analysis': 'analyze',
    'synthesis': 'create',
    'evaluation': 'evaluate',
}


def normalize_blooms_level(value):
    """A revised level for any accepted spelling, None for blank, ValueError otherwise.

    >>> normalize_blooms_level('Comprehension')
    'understand'
    >>> normalize_blooms_level(' Analyse ')
    'analyze'
    """
    if value is None:
        return None
    key = str(value).strip().lower()
    if not key:
        return None
    key = {'analyse': 'analyze'}.get(key, key)
    if key in BLOOMS_LEVELS:
        return key
    if key in ORIGINAL_TO_REVISED:
        return ORIGINAL_TO_REVISED[key]
    raise ValueError(f"Unknown Bloom's level: {value!r}")


def objective_lines(lesson):
    """A lesson's objectives as prompt-ready lines: "Explain X (Bloom's level: understand)".

    Uses `lesson.objectives` (LearningObjective rows) when present, else `get_learning_objectives()`.
    """
    rows = getattr(lesson, 'objectives', None)
    if rows is None:
        getter = getattr(lesson, 'get_learning_objectives', None)
        return [str(s) for s in getter()] if getter else []
    return [f"{o.statement} (Bloom's level: {o.blooms_level})" if o.blooms_level else o.statement
            for o in rows]


# Typical action verbs per level, for writing (and suggesting) measurable objectives.
ACTION_VERBS = {
    'remember': ('define', 'list', 'recall', 'identify', 'name', 'state'),
    'understand': ('explain', 'summarize', 'classify', 'compare', 'interpret', 'describe'),
    'apply': ('use', 'solve', 'demonstrate', 'implement', 'calculate', 'carry out'),
    'analyze': ('differentiate', 'organize', 'attribute', 'examine', 'break down', 'contrast'),
    'evaluate': ('judge', 'critique', 'justify', 'assess', 'defend', 'appraise'),
    'create': ('design', 'construct', 'plan', 'produce', 'compose', 'formulate'),
}
