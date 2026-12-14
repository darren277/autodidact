"""Calendar decisions over plain records, without Flask, credentials or a database."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from lib.calendar_sync import incoming_events, outgoing_event, push_event, reconcile


def event(remote_id="remote"):
    return SimpleNamespace(google_event_id=remote_id, title="Study", description=None,
                           start_datetime=datetime(2026, 3, 1, 9), end_datetime=None, location=None)


def test_reconcile_preserves_local_metadata_and_scopes_lookups():
    records = {(5, "same"): event(), (9, "same"): event()}

    def add(**fields):
        records[fields["user_id"], fields["google_event_id"]] = SimpleNamespace(**fields)

    local = records[5, "same"]
    local.event_type, local.participants = "exam", "Lee"
    items = [
        {"status": "cancelled"},
        {"id": "same", "summary": "Moved", "start": {"dateTime": "2026-03-01T10:30:00-08:00"},
         "end": {"dateTime": "2026-03-01T11:00:00-08:00"}, "location": "Lab"},
        {"id": "new", "start": {"date": "2026-03-04"}, "end": {"date": "2026-03-05"}},
    ]
    def find(user, remote):
        return records.get((user, remote))

    assert reconcile(items, user_id=5, find=find, add=add) == (1, 1)
    assert (local.title, local.location, local.event_type, local.participants) == ("Moved", "Lab", "exam", "Lee")
    assert local.start_datetime.utcoffset() == timedelta(hours=-8)
    assert local.end_datetime - local.start_datetime == timedelta(minutes=30)
    assert records[9, "same"].title == "Study"
    created = records[5, "new"]
    assert created.event_type == "study_session" and created.title == ""
    assert created.start_datetime == datetime(2026, 3, 4)
    assert created.end_datetime == datetime(2026, 3, 5)
    assert reconcile(items, user_id=5, find=find, add=add) == (0, 2)
    assert len(records) == 3


def test_missing_end_and_cancelled_events():
    items = [{"status": "cancelled"}, {"id": "a", "start": {"date": "2026-03-01"}}]
    (remote_id, fields), = incoming_events(items)
    assert remote_id == "a" and fields["end_datetime"] is None
    body = outgoing_event(event())
    assert body["start"] == body["end"] == {"dateTime": "2026-03-01T09:00:00", "timeZone": "UTC"}
    assert body["description"] == body["location"] == ""


def test_new_and_linked_events_use_different_operations():
    insert = Mock(return_value={"id": "new"})
    update = Mock()
    local = event(None)
    local.end_datetime = datetime(2026, 3, 1, 11)
    local.location = "Room 5"
    assert push_event(local, update=update, insert=insert, recreate_missing=False) == "new"
    update.assert_not_called()
    body = insert.call_args.args[0]
    assert body["end"]["dateTime"] == "2026-03-01T11:00:00" and body["location"] == "Room 5"
    local.google_event_id = "new"
    assert push_event(local, update=update, insert=insert, recreate_missing=True) is None
    update.assert_called_once_with("new", body)
    insert.assert_called_once()


@pytest.mark.parametrize("code,recreate", [(404, False), (403, True), (503, True), (None, True)])
def test_no_duplicate_insert_on_remote_failure(code, recreate):
    error = RuntimeError("update failed")
    if code:
        error.resp = SimpleNamespace(status=code)
    insert = Mock()
    with pytest.raises(RuntimeError, match="update failed"):
        push_event(event(), update=Mock(side_effect=error), insert=insert, recreate_missing=recreate)
    insert.assert_not_called()


def test_explicit_push_can_replace_missing_event():
    error = RuntimeError()
    error.resp = SimpleNamespace(status=404)
    insert = Mock(return_value={"id": "replacement"})
    assert push_event(event(), update=Mock(side_effect=error), insert=insert, recreate_missing=True) == "replacement"
    insert.assert_called_once_with(outgoing_event(event()))
