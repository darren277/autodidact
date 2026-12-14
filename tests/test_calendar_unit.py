"""Run calendar handlers directly with a request context and no external services."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask, session

from lib.apis import google_agenda
from models import user as models
from routes import calendar as cal


@pytest.fixture
def calendar(monkeypatch):
    web = Flask(__name__)
    web.secret_key = "testing"
    user = SimpleNamespace(id=17, google_calendar_id="study")
    events = Mock()
    events.side_effect = lambda **fields: SimpleNamespace(**fields)
    database = Mock()
    service = Mock()
    monkeypatch.setattr(cal, "db", database)
    monkeypatch.setattr(cal, "CalendarEvent", events)
    monkeypatch.setattr(models, "CalendarEvent", events)
    monkeypatch.setattr(models.User, "find_by_sub", lambda sub: user)
    monkeypatch.setattr(google_agenda, "calendar_service", lambda account: service)

    def invoke(handler, *args, signed_in=True, **kwargs):
        with web.test_request_context("/", **kwargs):
            if signed_in:
                session["user"] = {"sub": "learner"}
            return web.make_response(handler(*args))

    return SimpleNamespace(call=invoke, user=user, events=events, db=database.session,
                           google=service.events.return_value)


SYNC = [cal.sync_push_route, cal.sync_pull_route, cal.sync_twoway_route]


@pytest.mark.parametrize("handler", [cal.get_events, cal.create_event, *SYNC])
def test_signed_out(calendar, handler):
    assert calendar.call(handler, signed_in=False).status_code == 401
    assert not calendar.events.mock_calls
    assert not calendar.google.mock_calls


@pytest.mark.parametrize("handler", SYNC)
def test_disconnected_calendar(calendar, handler):
    calendar.user.google_calendar_id = None
    result = calendar.call(handler)
    assert result.status_code == 409 and result.json["reconnect"]
    assert not calendar.google.mock_calls


@pytest.mark.parametrize("handler", SYNC)
def test_expired_connection(calendar, monkeypatch, handler):
    monkeypatch.setattr(google_agenda, "calendar_service",
                        Mock(side_effect=google_agenda.GoogleNotConnected("Reconnect")))
    result = calendar.call(handler)
    assert result.status_code == 409 and result.json["error"] == "Reconnect"
    assert not calendar.google.mock_calls


def test_filter_events_with_utc_bounds(calendar):
    event = Mock()
    event.to_fullcalendar_format.return_value = {"title": "Study"}
    calendar.events.get_user_events.return_value = [event]
    result = calendar.call(cal.get_events, query_string={
        "start": "2026-01-01T12:00:00Z", "end": "2026-01-02T12:00:00Z", "event_type": "exam"})
    assert result.json == [{"title": "Study"}]
    calendar.events.get_user_events.assert_called_once_with(
        user_id=17, start_date=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        end_date=datetime(2026, 1, 2, 12, tzinfo=timezone.utc), event_type="exam")


EVENT = dict(title="Review", event_type="lecture", start_datetime="2026-01-01T12:00:00Z")


@pytest.mark.parametrize("change", [
    {"title": ""}, {"event_type": "unknown"}, {"start_datetime": "invalid"}, {"end_datetime": "bad"},
])
def test_reject_invalid_event(calendar, change):
    result = calendar.call(cal.create_event, method="POST", json=EVENT | change)
    assert result.status_code == 400
    calendar.events.create_event.assert_not_called()


def test_create_event(calendar):
    calendar.events.create_event.return_value.to_fullcalendar_format.return_value = {"id": 12}
    result = calendar.call(cal.create_event, method="POST", json=EVENT | {
        "participants": ["Lee"], "end_datetime": "2026-01-01T13:00:00Z"})
    assert result.status_code == 201 and result.json == {"id": 12}
    calendar.events.create_event.assert_called_once_with(
        user_id=17, title="Review", event_type="lecture", description=None, location=None,
        participants='["Lee"]', start_datetime=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        end_datetime=datetime(2026, 1, 1, 13, tzinfo=timezone.utc))


@pytest.mark.parametrize("handler", [cal.update_event, cal.delete_event])
def test_cannot_change_another_users_event(calendar, handler):
    query = calendar.events.query.filter_by
    query.return_value.first.return_value = None
    assert calendar.call(handler, 42).status_code == 404
    query.assert_called_once_with(id=42, user_id=17)
    calendar.db.commit.assert_not_called()


def test_clear_optional_fields_and_delete(calendar):
    event = calendar.events.query.filter_by.return_value.first.return_value
    event.to_fullcalendar_format.return_value = {"title": "Review"}
    result = calendar.call(cal.update_event, 42, method="PUT", json=EVENT | {
        "participants": [], "end_datetime": None, "location": "Lab", "description": "Math"})
    assert result.status_code == 200
    assert event.end_datetime is None and event.participants is None
    assert (event.title, event.location, event.description) == ("Review", "Lab", "Math")
    calendar.db.commit.assert_called_once()
    assert calendar.call(cal.delete_event, 42).status_code == 200
    calendar.db.delete.assert_called_once_with(event)


def local_event(remote_id):
    return SimpleNamespace(id=1, title="Reading", description=None, location=None,
                           start_datetime=datetime(2026, 1, 2), end_datetime=None,
                           google_event_id=remote_id)


@pytest.mark.parametrize("status", [404, 503])
def test_only_replace_missing_remote_events(calendar, status):
    event = local_event("old")
    calendar.events.query.filter_by.return_value.all.return_value = [event]
    error = Exception("remote failure")
    error.resp = SimpleNamespace(status=status)
    calendar.google.update.return_value.execute.side_effect = error
    calendar.google.insert.return_value.execute.return_value = {"id": "new"}
    calendar.call(cal.sync_push_route)
    update = calendar.google.update.call_args.kwargs
    assert update["calendarId"] == "study" and update["eventId"] == "old"
    assert update["body"]["end"] == update["body"]["start"]
    if status == 404:
        calendar.google.insert.assert_called_once_with(calendarId="study", body=update["body"])
        assert event.google_event_id == "new"
        calendar.db.commit.assert_called_once()
    else:
        calendar.google.insert.assert_not_called()
        assert event.google_event_id == "old"


@pytest.mark.parametrize("handler", [cal.sync_pull_route, cal.sync_twoway_route])
def test_pull_handles_all_day_timed_and_cancelled_events(calendar, handler):
    existing = local_event("known")
    local = local_event(None)
    query = calendar.events.query.filter_by.return_value
    query.first.side_effect = [existing, None]
    query.all.return_value = [existing, local]
    calendar.google.list.return_value.execute.return_value = {"items": [
        {"status": "cancelled"},
        {"id": "known", "summary": "Moved", "start": {"dateTime": "2026-02-03T09:00:00Z"},
         "end": {"dateTime": "2026-02-03T10:00:00Z"}},
        {"id": "new", "summary": "Study day", "start": {"date": "2026-02-04"},
         "end": {"date": "2026-02-05"}},
    ]}
    calendar.google.insert.return_value.execute.return_value = {"id": "uploaded"}
    assert calendar.call(handler).status_code == 200
    calendar.google.list.assert_called_once_with(calendarId="study", singleEvents=True)
    assert existing.title == "Moved"
    assert existing.start_datetime == datetime(2026, 2, 3, 9, tzinfo=timezone.utc)
    calendar.db.add.assert_called_once()
    created = calendar.db.add.call_args.args[0]
    assert (created.user_id, created.google_event_id, created.event_type) == (17, "new", "study_session")
    assert created.start_datetime == datetime(2026, 2, 4)
    if handler == cal.sync_twoway_route:
        assert calendar.google.update.call_args.kwargs["body"]["summary"] == "Moved"
        assert local.google_event_id == "uploaded"
    else:
        calendar.google.update.assert_not_called()
        calendar.google.insert.assert_not_called()
