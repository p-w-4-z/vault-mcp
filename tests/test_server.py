"""Tests for the MCP server tools.

Tests the server tool functions directly (not via MCP transport).
"""

import json
import os

import pytest

import vault_mcp.server as server_module
from vault_mcp.config import Config
from vault_mcp.vault import Vault


@pytest.fixture(autouse=True)
def reset_vault():
    """Reset the global vault instance between tests."""
    server_module._vault = None
    yield
    server_module._vault = None


@pytest.fixture
def setup_vault(vault_dir):
    """Set up a vault and inject it into the server module."""
    config = Config(
        vault_path=vault_dir,
        read_only=False,
        extensions=[".md"],
        ignore_patterns=[".git", ".obsidian", "__pycache__"],
        max_file_size=1_048_576,
        max_results=50,
        truncate_length=50000,
    )
    v = Vault(config)
    server_module._vault = v
    return v


@pytest.fixture
def setup_ro_vault(vault_dir):
    """Set up a read-only vault."""
    config = Config(
        vault_path=vault_dir,
        read_only=True,
        extensions=[".md"],
        ignore_patterns=[".git", ".obsidian", "__pycache__"],
        max_file_size=1_048_576,
        max_results=50,
        truncate_length=50000,
    )
    v = Vault(config)
    server_module._vault = v
    return v


def _parse(result: str) -> dict:
    return json.loads(result)


class TestReadNoteTool:
    def test_read_note(self, setup_vault):
        result = _parse(server_module.read_note("index.md"))
        assert result["title"] == "Index"
        assert "error" not in result

    def test_read_note_not_found(self, setup_vault):
        result = _parse(server_module.read_note("nonexistent.md"))
        assert "error" in result

    def test_read_note_path_traversal(self, setup_vault):
        result = _parse(server_module.read_note("../../etc/passwd"))
        assert "error" in result


class TestListNotesTool:
    def test_list_notes(self, setup_vault):
        result = _parse(server_module.list_notes())
        assert result["total"] >= 10
        assert len(result["notes"]) > 0

    def test_list_notes_folder(self, setup_vault):
        result = _parse(server_module.list_notes(folder="projects"))
        assert result["total"] == 2

    def test_list_notes_pagination(self, setup_vault):
        result = _parse(server_module.list_notes(limit=2, offset=0))
        assert len(result["notes"]) == 2


class TestSearchTool:
    def test_search(self, setup_vault):
        result = _parse(server_module.search("vault-mcp"))
        assert result["count"] > 0
        assert result["query"] == "vault-mcp"

    def test_search_empty(self, setup_vault):
        result = _parse(server_module.search(""))
        assert result["count"] == 0


class TestSearchByTagTool:
    def test_search_by_tag(self, setup_vault):
        result = _parse(server_module.search_by_tag("projects"))
        assert result["count"] > 0
        assert result["tag"] == "projects"


class TestSearchByFrontmatterTool:
    def test_search_by_frontmatter_with_value(self, setup_vault):
        result = _parse(server_module.search_by_frontmatter("status", "active"))
        assert result["count"] > 0

    def test_search_by_frontmatter_field_only(self, setup_vault):
        result = _parse(server_module.search_by_frontmatter("status"))
        assert result["count"] > 0


class TestGetTagsTool:
    def test_get_tags(self, setup_vault):
        result = _parse(server_module.get_tags())
        assert result["total"] > 0
        assert "meta" in result["tags"]


class TestGetBacklinksTool:
    def test_get_backlinks(self, setup_vault):
        result = _parse(server_module.get_backlinks("index.md"))
        assert "backlinks" in result
        assert "count" in result


class TestGetLinksTool:
    def test_get_links(self, setup_vault):
        result = _parse(server_module.get_links("index.md"))
        assert result["count"] > 0
        assert "links" in result

    def test_get_links_not_found(self, setup_vault):
        result = _parse(server_module.get_links("nonexistent.md"))
        assert "error" in result


class TestVaultStatsTool:
    def test_vault_stats(self, setup_vault):
        result = _parse(server_module.vault_stats())
        assert result["total_notes"] >= 10
        assert result["total_words"] > 0


class TestCreateNoteTool:
    def test_create_note(self, setup_vault):
        result = _parse(server_module.create_note("new.md", "Content"))
        assert result["created"] is True

    def test_create_note_with_frontmatter(self, setup_vault):
        fm = json.dumps({"title": "New Note", "tags": ["test"]})
        result = _parse(server_module.create_note("fm-note.md", "Body", frontmatter=fm))
        assert result["created"] is True

    def test_create_note_invalid_frontmatter(self, setup_vault):
        result = _parse(server_module.create_note("bad.md", "Body", frontmatter="not json"))
        assert "error" in result

    def test_create_note_readonly(self, setup_ro_vault):
        result = _parse(server_module.create_note("fail.md", "Content"))
        assert "error" in result
        assert "read-only" in result["error"]


class TestUpdateNoteTool:
    def test_update_note(self, setup_vault):
        result = _parse(server_module.update_note("scratch.md", "Updated"))
        assert result["updated"] is True

    def test_update_note_append(self, setup_vault):
        result = _parse(server_module.update_note("scratch.md", "\nMore", mode="append"))
        assert result["updated"] is True
        assert result["mode"] == "append"

    def test_update_note_not_found(self, setup_vault):
        result = _parse(server_module.update_note("nonexistent.md", "Content"))
        assert "error" in result

    def test_update_note_readonly(self, setup_ro_vault):
        result = _parse(server_module.update_note("scratch.md", "Content"))
        assert "error" in result


class TestUpdateFrontmatterTool:
    def test_update_frontmatter(self, setup_vault):
        updates = json.dumps({"status": "done"})
        result = _parse(server_module.update_frontmatter("projects/vault-mcp.md", updates))
        assert result["updated"] is True
        assert result["frontmatter"]["status"] == "done"

    def test_update_frontmatter_invalid_json(self, setup_vault):
        result = _parse(server_module.update_frontmatter("index.md", "not json"))
        assert "error" in result

    def test_update_frontmatter_readonly(self, setup_ro_vault):
        updates = json.dumps({"key": "value"})
        result = _parse(server_module.update_frontmatter("index.md", updates))
        assert "error" in result


class TestDeleteNoteTool:
    def test_delete_note(self, setup_vault):
        result = _parse(server_module.delete_note("scratch.md"))
        assert result["deleted"] is True

    def test_delete_note_not_found(self, setup_vault):
        result = _parse(server_module.delete_note("nonexistent.md"))
        assert "error" in result

    def test_delete_note_readonly(self, setup_ro_vault):
        result = _parse(server_module.delete_note("scratch.md"))
        assert "error" in result
        assert "read-only" in result["error"]


class TestMoveNoteTool:
    def test_move_note(self, setup_vault):
        result = _parse(server_module.move_note("scratch.md", "archive/scratch.md"))
        assert result["moved"] is True

    def test_move_note_not_found(self, setup_vault):
        result = _parse(server_module.move_note("nonexistent.md", "dest.md"))
        assert "error" in result

    def test_move_note_destination_exists(self, setup_vault):
        result = _parse(server_module.move_note("scratch.md", "index.md"))
        assert "error" in result

    def test_move_note_readonly(self, setup_ro_vault):
        result = _parse(server_module.move_note("scratch.md", "new.md"))
        assert "error" in result
        assert "read-only" in result["error"]
