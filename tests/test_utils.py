"""Tests for markdown utilities."""

import pytest

from vault_mcp.utils import (
    extract_heading,
    extract_headings,
    normalize_path,
    note_title_from_path,
    summarize_note,
    truncate_content,
    word_count,
)


class TestTruncateContent:
    def test_short_content_unchanged(self):
        content = "Short content."
        assert truncate_content(content, 100) == content

    def test_exact_length_unchanged(self):
        content = "x" * 100
        assert truncate_content(content, 100) == content

    def test_truncation_at_paragraph(self):
        content = "Para one.\n\nPara two.\n\nPara three is long."
        result = truncate_content(content, 25)
        assert "[...truncated" in result
        assert "Para one." in result

    def test_truncation_at_line(self):
        content = "Line one\nLine two\nLine three"
        result = truncate_content(content, 18)
        assert "[...truncated" in result

    def test_zero_max_returns_unchanged(self):
        content = "Content here."
        assert truncate_content(content, 0) == content

    def test_negative_max_returns_unchanged(self):
        content = "Content here."
        assert truncate_content(content, -1) == content

    def test_truncation_shows_remaining_count(self):
        content = "A" * 200 + "\n\n" + "B" * 200
        result = truncate_content(content, 250)
        assert "more characters" in result

    def test_empty_content(self):
        assert truncate_content("", 100) == ""


class TestWordCount:
    def test_basic_count(self):
        assert word_count("one two three") == 3

    def test_empty(self):
        assert word_count("") == 0

    def test_whitespace_only(self):
        assert word_count("   ") == 0

    def test_multiline(self):
        assert word_count("line one\nline two") == 4

    def test_markdown_content(self):
        content = "# Heading\n\nA paragraph with **bold** and *italic*."
        count = word_count(content)
        assert count > 5


class TestExtractHeading:
    def test_basic_h1(self):
        assert extract_heading("# My Title\n\nContent") == "My Title"

    def test_no_heading(self):
        assert extract_heading("Just content, no heading.") is None

    def test_h2_not_matched(self):
        assert extract_heading("## H2 Only\nContent") is None

    def test_first_h1_returned(self):
        content = "# First\n\n# Second"
        assert extract_heading(content) == "First"

    def test_heading_with_formatting(self):
        assert extract_heading("# Bold **Title**") == "Bold **Title**"

    def test_empty_content(self):
        assert extract_heading("") is None


class TestExtractHeadings:
    def test_multiple_levels(self):
        content = "# H1\n## H2\n### H3\n#### H4"
        headings = extract_headings(content)
        assert len(headings) == 4
        assert headings[0] == {"level": 1, "text": "H1"}
        assert headings[1] == {"level": 2, "text": "H2"}
        assert headings[2] == {"level": 3, "text": "H3"}
        assert headings[3] == {"level": 4, "text": "H4"}

    def test_no_headings(self):
        assert extract_headings("Just a paragraph.") == []

    def test_empty_content(self):
        assert extract_headings("") == []


class TestSummarizeNote:
    def test_basic_summary(self):
        content = "# Title\n\nFirst paragraph that is long enough to be included.\n\nSecond paragraph also long enough."
        summary = summarize_note(content, max_lines=2)
        assert "First paragraph" in summary
        assert "Second paragraph" in summary

    def test_skips_headings(self):
        content = "# Heading\n## Subheading\n\nActual content that is long enough."
        summary = summarize_note(content)
        assert "Heading" not in summary
        assert "Actual content" in summary

    def test_skips_frontmatter_delimiter(self):
        content = "---\nBody content that is long enough to include."
        summary = summarize_note(content)
        assert "---" not in summary

    def test_empty_content(self):
        assert summarize_note("") == ""

    def test_max_lines_respected(self):
        content = "\n".join(f"Line number {i} with enough length to be counted." for i in range(20))
        summary = summarize_note(content, max_lines=3)
        lines = summary.split("\n")
        assert len(lines) <= 3


class TestNoteTitleFromPath:
    def test_simple(self):
        assert note_title_from_path("My Note.md") == "My Note"

    def test_with_folder(self):
        assert note_title_from_path("folder/Sub Note.md") == "Sub Note"

    def test_no_extension(self):
        assert note_title_from_path("folder/README") == "README"

    def test_deep_path(self):
        assert note_title_from_path("a/b/c/Deep.md") == "Deep"


class TestNormalizePath:
    def test_strips_leading_slash(self):
        assert normalize_path("/folder/note.md") == "folder/note.md"

    def test_strips_trailing_slash(self):
        assert normalize_path("folder/note.md/") == "folder/note.md"

    def test_normalizes_backslashes(self):
        assert normalize_path("folder\\note.md") == "folder/note.md"

    def test_resolves_dotdot(self):
        assert normalize_path("folder/sub/../note.md") == "folder/note.md"

    def test_resolves_dot(self):
        assert normalize_path("./folder/note.md") == "folder/note.md"

    def test_empty_path(self):
        assert normalize_path("") == ""

    def test_just_filename(self):
        assert normalize_path("note.md") == "note.md"

    def test_multiple_slashes(self):
        # normalize_path splits on / so empty segments are dropped
        result = normalize_path("folder//note.md")
        assert result == "folder/note.md"
