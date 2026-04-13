"""Tests for frontmatter parsing and manipulation."""

import pytest

from vault_mcp.frontmatter import (
    extract_tags_from_frontmatter,
    has_frontmatter,
    parse_frontmatter,
    set_frontmatter,
    update_frontmatter,
)


class TestParseFrontmatter:
    def test_basic_frontmatter(self):
        content = "---\ntitle: Test\ntags: [a, b]\n---\nBody content"
        fm, body = parse_frontmatter(content)
        assert fm["title"] == "Test"
        assert fm["tags"] == ["a", "b"]
        assert body.strip() == "Body content"

    def test_no_frontmatter(self):
        content = "# Just a heading\n\nSome content."
        fm, body = parse_frontmatter(content)
        assert fm == {}
        assert body == content

    def test_empty_frontmatter(self):
        content = "---\n---\nBody"
        fm, body = parse_frontmatter(content)
        assert fm == {}
        assert body.strip() == "Body"

    def test_complex_frontmatter(self):
        content = "---\ntitle: Complex\nstatus: draft\npriority: 1\nnested:\n  key: value\n---\n# Heading"
        fm, body = parse_frontmatter(content)
        assert fm["title"] == "Complex"
        assert fm["status"] == "draft"
        assert fm["priority"] == 1
        assert fm["nested"] == {"key": "value"}

    def test_frontmatter_with_special_chars(self):
        content = '---\ntitle: "Hello: World"\ndescription: "A note with --- dashes"\n---\nBody'
        fm, body = parse_frontmatter(content)
        assert fm["title"] == "Hello: World"

    def test_content_without_closing_delimiter(self):
        content = "---\ntitle: Unclosed\n\nThis never closes"
        fm, body = parse_frontmatter(content)
        assert fm == {}

    def test_frontmatter_preserves_body_newlines(self):
        content = "---\ntitle: Test\n---\n\nLine 1\n\nLine 2\n"
        fm, body = parse_frontmatter(content)
        assert "\nLine 1\n\nLine 2\n" in body

    def test_boolean_frontmatter_values(self):
        content = "---\ndraft: true\npublished: false\n---\nBody"
        fm, body = parse_frontmatter(content)
        assert fm["draft"] is True
        assert fm["published"] is False

    def test_date_frontmatter_values(self):
        content = "---\ndate: 2026-04-13\n---\nBody"
        fm, body = parse_frontmatter(content)
        # YAML may parse dates as date objects
        assert fm["date"] is not None

    def test_list_frontmatter_values(self):
        content = "---\ntags:\n  - alpha\n  - beta\n  - gamma\n---\nBody"
        fm, body = parse_frontmatter(content)
        assert fm["tags"] == ["alpha", "beta", "gamma"]


class TestHasFrontmatter:
    def test_with_frontmatter(self):
        assert has_frontmatter("---\ntitle: Test\n---\nBody")

    def test_without_frontmatter(self):
        assert not has_frontmatter("# Just a heading")

    def test_empty_content(self):
        assert not has_frontmatter("")

    def test_dashes_not_at_start(self):
        assert not has_frontmatter("Some text\n---\ntitle: Test\n---\n")


class TestSetFrontmatter:
    def test_set_new_frontmatter(self):
        content = "# My Note\n\nSome content."
        result = set_frontmatter(content, {"title": "My Note", "tags": ["test"]})
        assert result.startswith("---\n")
        assert "title: My Note" in result
        assert "# My Note" in result

    def test_replace_existing_frontmatter(self):
        content = "---\ntitle: Old\n---\nBody"
        result = set_frontmatter(content, {"title": "New"})
        assert "title: New" in result
        assert "title: Old" not in result
        assert "Body" in result

    def test_set_empty_frontmatter(self):
        content = "Body"
        result = set_frontmatter(content, {})
        assert result.startswith("---\n")


class TestUpdateFrontmatter:
    def test_update_existing_field(self):
        content = "---\ntitle: Old\nstatus: draft\n---\nBody"
        result = update_frontmatter(content, {"status": "published"})
        fm, body = parse_frontmatter(result)
        assert fm["status"] == "published"
        assert fm["title"] == "Old"

    def test_add_new_field(self):
        content = "---\ntitle: Test\n---\nBody"
        result = update_frontmatter(content, {"priority": "high"})
        fm, body = parse_frontmatter(result)
        assert fm["priority"] == "high"
        assert fm["title"] == "Test"

    def test_remove_field_with_none(self):
        content = "---\ntitle: Test\ndraft: true\n---\nBody"
        result = update_frontmatter(content, {"draft": None})
        fm, body = parse_frontmatter(result)
        assert "draft" not in fm
        assert fm["title"] == "Test"

    def test_update_no_existing_frontmatter(self):
        content = "# Heading\nBody"
        result = update_frontmatter(content, {"title": "New"})
        fm, body = parse_frontmatter(result)
        assert fm["title"] == "New"

    def test_update_preserves_body(self):
        content = "---\ntitle: Test\n---\n# Heading\n\nParagraph here."
        result = update_frontmatter(content, {"status": "active"})
        assert "# Heading" in result
        assert "Paragraph here." in result


class TestExtractTagsFromFrontmatter:
    def test_list_tags(self):
        tags = extract_tags_from_frontmatter({"tags": ["a", "b", "c"]})
        assert tags == ["a", "b", "c"]

    def test_string_tags_comma_separated(self):
        tags = extract_tags_from_frontmatter({"tags": "a, b, c"})
        assert tags == ["a", "b", "c"]

    def test_single_string_tag(self):
        tags = extract_tags_from_frontmatter({"tags": "solo"})
        assert tags == ["solo"]

    def test_tag_key_singular(self):
        tags = extract_tags_from_frontmatter({"tag": "single"})
        assert tags == ["single"]

    def test_no_tags(self):
        tags = extract_tags_from_frontmatter({"title": "Test"})
        assert tags == []

    def test_empty_tags_list(self):
        tags = extract_tags_from_frontmatter({"tags": []})
        assert tags == []

    def test_none_tags(self):
        tags = extract_tags_from_frontmatter({"tags": None})
        assert tags == []

    def test_mixed_types_in_list(self):
        tags = extract_tags_from_frontmatter({"tags": ["text", 42, True]})
        assert "text" in tags
        assert "42" in tags
