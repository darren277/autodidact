"""Calendar reconciliation rules with no Google, Flask or database client."""
from dateutil.parser import parse


def incoming_events(items):
    """Translate active Google events into local fields, retaining the remote identity."""
    for item in items:
        if item.get("status") == "cancelled":
            continue
        start = item["start"]
        end = item.get("end") or {}
        end_value = end.get("dateTime") or end.get("date")
        yield item["id"], {
            "title": item.get("summary", ""),
            "description": item.get("description", ""),
            "location": item.get("location", ""),
            "start_datetime": parse(start.get("dateTime") or start["date"]),
            "end_datetime": parse(end_value) if end_value else None,
        }


def reconcile(items, *, user_id, find, add):
    """Remote fields win on pull. Keep local event type and participants on updates."""
    created = updated = 0
    for remote_id, fields in incoming_events(items):
        existing = find(user_id, remote_id)
        if existing is None:
            add(user_id=user_id, google_event_id=remote_id, event_type="study_session", **fields)
            created += 1
        else:
            for key, value in fields.items():
                setattr(existing, key, value)
            updated += 1
    return created, updated


def outgoing_event(event):
    return {
        "summary": event.title,
        "description": event.description or "",
        "location": event.location or "",
        "start": {"dateTime": event.start_datetime.isoformat(), "timeZone": "UTC"},
        "end": {"dateTime": (event.end_datetime or event.start_datetime).isoformat(), "timeZone": "UTC"},
    }


def push_event(event, *, update, insert, recreate_missing):
    """Return a new remote ID on insert, or None for an in-place update."""
    body = outgoing_event(event)
    if event.google_event_id:
        try:
            update(event.google_event_id, body)
            return None
        except Exception as exc:
            # Push-only sync can recreate missing events. Two-way sync respects remote deletion.
            if not recreate_missing or getattr(getattr(exc, "resp", None), "status", None) != 404:
                raise
    return insert(body)["id"]
