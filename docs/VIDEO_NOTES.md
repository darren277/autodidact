# Timed lesson notes

Run `uv run python manage.py upgrade_db` before serving lessons. Migration 0007 adds
the note table and optional instructor assignments. Use a registered account.

```sh
uv run python manage.py assign_instructor --course 12 --email teacher@example.org
uv run python manage.py assign_instructor --lesson 34 --email guest@example.org
uv run python manage.py assign_instructor --lesson 34 --clear
```

The lesson assignment overrides the course. Clearing the override restores inheritance.
Switching to teacher mode gives no extra rights here. The current assignee manages the
shared track, including existing notes after reassignment. Previously published notes stay
visible if the instructor is cleared. Personal notes remain visible only to their author.

Open a lesson over HTTPS or localhost. Place a link like
`[Video: Introduction](https://vimeo.com/123456789)` in its own Markdown paragraph.
YouTube and Vimeo require their player scripts. Direct MP4 and WebM use browser controls.

Start typing below the player to capture the start. Save captures the end. Equal times
default to five seconds. Adjust either field in seconds to correct a range. Note text
renders as sanitized Markdown. The default is private, even for instructors. Select
Instructor to share. All notes lists the visible ranges and lets you jump, edit or delete.
Lesson preview is read-only. Each track allows adjacent intervals but rejects overlaps.
Refresh to see changes from another browser.

Notes are stored per lesson and source. YouTube start offsets and title changes preserve
notes. A new direct file URL including a changed query string creates a different timeline.
Notes and assignments are local to this database and excluded from curriculum bundles.
