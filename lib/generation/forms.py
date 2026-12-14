"""Validate editable form context and clean suggested text and list additions."""
from lib.generation.client import GenerationError


def bounded_text(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise GenerationError(f"Use text of at most {limit:,} characters per entry.")
    return value.strip()


def form_context(kind, values, text_fields, metadata, lists):
    if not isinstance(values, dict):
        raise GenerationError(f"Provide the current {kind} fields.")
    context = {"title": bounded_text(values.get("title", ""), 100)}
    if not context["title"]:
        raise GenerationError(f"Enter a {kind} title first.")
    for key in (*text_fields, *metadata):
        context[key] = bounded_text(values.get(key, ""), 16000 if key in text_fields else 50)
    for key in lists:
        items = values.get(key, [])
        if not isinstance(items, list) or len(items) > 100:
            raise GenerationError("Provide at most 100 entries in each list.")
        context[key] = [text for item in items if (text := bounded_text(item, 1000))]
    return context


def level_and_order(kind, context):
    """Normalize the shared module and lesson sequencing inputs."""
    if context["difficulty"] not in ("beginner", "intermediate", "advanced"):
        raise GenerationError("Select a difficulty level.")
    key = kind + "_order"
    order = context[key] or "1"
    if not order.isdecimal() or not 1 <= int(order) <= 2147483647:
        raise GenerationError(f"Enter a positive {kind} order.")
    context[key] = int(order)


def clean_suggestions(data, context, text_limits, list_limits):
    result = {}
    invalid = "Some suggestions were unusable. Try again with more specific guidance."
    for key, value in data.items():
        if key in list_limits:
            if len(value) > list_limits[key]:
                raise GenerationError(invalid)
            seen = {" ".join(item.split()).casefold() for item in context[key]}
            items = []
            for item in value:
                if not isinstance(item, str) or len(item) > 500 or "\x00" in item:
                    raise GenerationError(invalid)
                item = " ".join(item.split())
                if item and item.casefold() not in seen:
                    items.append(item)
                    seen.add(item.casefold())
            if items:
                result[key] = items
        elif key in ("estimated_hours", "duration_minutes", "estimated_minutes"):
            if not 1 <= value <= 2147483647:
                raise GenerationError(invalid)
            result[key] = value
        else:
            if not value.strip() or len(value) > text_limits[key] or "\x00" in value:
                raise GenerationError(invalid)
            result[key] = value.strip()
    if not result:
        raise GenerationError("No new suggestions. Try different guidance or another field.")
    return result
