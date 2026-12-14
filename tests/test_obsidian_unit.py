"""Conversion should preserve section boundaries, cue types and student text."""
import pytest

from utils.convert_obsidian import convert_to_obsidian, merge_adjacent_cells, parse_cornell_markdown


def read(text):
    return merge_adjacent_cells(parse_cornell_markdown(text))


def test_import_cornell_callouts_and_multiline_summary():
    text = """# 2026-01-01 - Gravity
## Notes
> [!multi-column]
>> [!question] **Question**
>> Why fall?
>
>> [!note] **Details**
>> Attraction
>> toward Earth.
> [!summary]
> First line
> Second line"""
    notes = read(text)
    assert notes["date"] == "2026-01-01" and notes["topic"] == "Gravity"
    assert notes["sections"] == [{
        "parts": [{"category": "COLORS.QUESTION", "lm": "Why fall?", "main": "Attraction\ntoward Earth."}],
        "summary": "First line\nSecond line",
    }]


def test_export_and_reimport_multiple_sections():
    def part(kind):
        return {"category": "COLORS." + kind, "lm": "Cue " + kind, "main": "Details " + kind}

    notes = {"date": "2026-01-01", "topic": "History – 1900",
             "sections": [
                 {"parts": [part("EVENT"), part("QUESTION")], "summary": "First"},
                 {"parts": [part("IDEA"), part("NOTE")], "summary": "Second"},
             ]}
    assert read(convert_to_obsidian(notes)) == notes


def test_empty_document():
    assert read("") == {"date": "", "topic": "", "sections": []}


def test_unpaired_cue_is_reported_instead_of_silently_lost():
    with pytest.raises(ValueError, match="(?i)missing.*details"):
        read("## Section 1\n>> [!idea] Idea\n>> Remember me")
