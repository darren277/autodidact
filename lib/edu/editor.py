"""Validation for HTML authoring forms, independent of Flask and persistence."""
import json
from math import isfinite


def number(value, label, minimum=0, maximum=2147483647, cast=int):
    try:
        result = cast(value)
        if isfinite(result) and minimum <= result <= maximum:
            return result
    except (OverflowError, ValueError, TypeError):
        pass
    raise ValueError(f"Invalid {label}. Enter a number between {minimum} and {maximum}.")


def selections(values):
    return list(dict.fromkeys(number(v, "selection", 1) for v in values))


def editor_fields(kind, form):
    title = form.get("title", "").strip()
    if not 1 <= len(title) <= 100:
        raise ValueError("Enter a title of up to 100 characters.")
    fields = dict(title=title, overview=form.get("overview", ""))
    if form.get("action") == "publish":
        fields["published"] = True
    if kind != "lesson":
        fields["description"] = form.get("description", "")
    if kind == "course":
        for key in ("code", "term", "subject_code", "rationale"):
            value = form.get(key, "").strip()
            if key != "rationale" and len(value) > 50:
                raise ValueError(f"{key} must be at most 50 characters.")
            fields[key] = value or None
        for key, cast in (("credits", float), ("estimated_hours", int)):
            raw = form.get(key, "").strip()
            fields[key] = number(raw, key.replace("_", " "), cast=cast) if raw else None
        return fields

    parent = "module" if kind == "lesson" else "course"
    fields[parent + "_id"] = number(form.get(parent + "_id"), parent, 1)
    if kind + "_order" in form:
        fields["order"] = number(form[kind + "_order"] or 1, "order", 1)
    if "difficulty" in form:
        if form["difficulty"] not in ("beginner", "intermediate", "advanced"):
            raise ValueError("Choose a difficulty level.")
        fields["difficulty"] = form["difficulty"]
    if "tags" in form:
        tags = [tag.strip() for tag in form["tags"].split(",") if tag.strip()]
        fields["tags"] = json.dumps(tags) if kind == "lesson" else tags
    if kind == "lesson":
        for unit, limit in (("hours", 2147483647), ("minutes", 59)):
            key = "estimated_" + unit
            if key in form:
                fields["estimated_time_" + unit] = number(form[key] or 0, unit, maximum=limit)
        if not form.get("content", "").strip():
            raise ValueError("Enter the main lesson content.")
        fields.update({key: form.get(key, "") for key in ("content", "examples", "exercises")})
    else:
        fields.update({key: form.get(key, "") for key in ("resources", "assessment")})
    return fields
