"""Tests for vault operations."""

import os

import pytest

from vault_mcp.vault import Vault


class TestReadNote:
    def test_read_existing_note(self, vault):
        result = vault.read_note("index.md")
        assert result["path"] == "index.md"
        assert result["title"] == "Index"
        assert result["frontmatter"]["title"] == "Index"
        assert result["word_count"] > 0
        assert len(result["links"]) > 0
        assert "meta" in result["tags"]

    def test_read_note_in_subfolder(self, vault):
        result = vault.read_note("projects/vault-mcp.md")
        assert result["title"] == "vault-mcp"
        assert "mcp" in result["tags"]

    def test_read_note_without_frontmatter(self, vault):
        result = vault.read_note("scratch.md")
        assert result["title"] == "Scratch Pad"  # From H1
        assert result["frontmatter"] == {}
        assert "inline-tag" in result["tags"]

    def test_read_nonexistent_note(self, vault):
        with pytest.raises(FileNotFoundError):
            vault.read_note("nonexistent.md")

    def test_read_note_path_traversal(self, vault):
        # normalize_path strips .. components, so this resolves to "etc/passwd"
        # which doesn't exist — either ValueError or FileNotFoundError is fine,
        # as long as we never read outside the vault
        with pytest.raises((ValueError, FileNotFoundError)):
            vault.read_note("../../etc/passwd")

    def test_read_note_headings(self, vault):
        result = vault.read_note("projects/vault-mcp.md")
        headings = result["headings"]
        assert any(h["text"] == "vault-mcp" for h in headings)
        assert any(h["text"] == "Features" for h in headings)

    def test_read_note_links(self, vault):
        result = vault.read_note("projects/vault-mcp.md")
        targets = [l["target"] for l in result["links"]]
        assert "Projects" in targets
        assert "inbox-mcp" in targets

    def test_read_note_deep_nested(self, vault):
        result = vault.read_note("deep/nested/note.md")
        assert result["title"] == "Deep Nested Note"


class TestListNotes:
    def test_list_all(self, vault):
        result = vault.list_notes()
        assert result["total"] >= 10
        assert len(result["notes"]) <= result["total"]

    def test_list_subfolder(self, vault):
        result = vault.list_notes(folder="projects")
        assert result["total"] == 2
        paths = [n["path"] for n in result["notes"]]
        assert "projects/vault-mcp.md" in paths
        assert "projects/inbox-mcp.md" in paths

    def test_list_sort_by_path(self, vault):
        result = vault.list_notes(sort_by="path")
        paths = [n["path"] for n in result["notes"]]
        assert paths == sorted(paths)

    def test_list_sort_by_modified(self, vault):
        result = vault.list_notes(sort_by="modified")
        times = [n["modified"] for n in result["notes"]]
        assert times == sorted(times, reverse=True)

    def test_list_sort_by_title(self, vault):
        result = vault.list_notes(sort_by="title")
        titles = [n["title"].lower() for n in result["notes"]]
        assert titles == sorted(titles)

    def test_list_pagination(self, vault):
        result1 = vault.list_notes(limit=3, offset=0)
        result2 = vault.list_notes(limit=3, offset=3)
        assert len(result1["notes"]) == 3
        assert result1["notes"] != result2["notes"]
        assert result1["offset"] == 0
        assert result2["offset"] == 3

    def test_list_empty_subfolder(self, vault):
        result = vault.list_notes(folder="nonexistent")
        assert result["total"] == 0

    def test_list_notes_have_frontmatter(self, vault):
        result = vault.list_notes(folder="projects")
        for note in result["notes"]:
            assert "frontmatter" in note
            assert "title" in note["frontmatter"]


class TestSearch:
    def test_search_finds_results(self, vault):
        results = vault.search("vault-mcp")
        assert len(results) > 0

    def test_search_returns_structured(self, vault):
        results = vault.search("vault-mcp")
        for r in results:
            assert "path" in r
            assert "title" in r
            assert "score" in r
            assert "snippet" in r

    def test_search_by_tag(self, vault):
        results = vault.search_by_tag("projects")
        assert len(results) >= 2

    def test_search_by_frontmatter(self, vault):
        results = vault.search_by_frontmatter("status", "active")
        assert len(results) >= 1


class TestGetTags:
    def test_get_tags(self, vault):
        tags = vault.get_tags()
        assert len(tags) > 0
        assert "meta" in tags
        assert "projects" in tags
        assert "mcp" in tags

    def test_tag_counts(self, vault):
        tags = vault.get_tags()
        # "projects" appears in multiple notes
        assert tags["projects"] >= 2


class TestBacklinks:
    def test_get_backlinks(self, vault):
        results = vault.get_backlinks("projects/vault-mcp.md")
        paths = [r["path"] for r in results]
        # daily/2026-04-13.md mentions vault-mcp as inline tag but not as wikilink
        # Projects.md links to [[vault-mcp]]
        assert any("Projects" in p for p in paths)

    def test_get_backlinks_for_index(self, vault):
        results = vault.get_backlinks("index.md")
        # deep/nested/note.md links to [[index]]
        paths = [r["path"] for r in results]
        assert any("deep" in p for p in paths)


class TestGetLinks:
    def test_get_links(self, vault):
        results = vault.get_links("index.md")
        targets = [l["target"] for l in results]
        assert "Projects" in targets
        assert "Daily Notes" in targets
        assert "Research" in targets

    def test_get_links_resolved(self, vault):
        results = vault.get_links("projects/vault-mcp.md")
        for link in results:
            assert "target" in link
            assert "resolved_path" in link
            assert "exists" in link
        # Projects should resolve
        projects_link = [l for l in results if l["target"] == "Projects"]
        assert len(projects_link) == 1
        assert projects_link[0]["exists"] is True

    def test_get_links_nonexistent_note(self, vault):
        with pytest.raises(FileNotFoundError):
            vault.get_links("nonexistent.md")


class TestVaultStats:
    def test_stats_structure(self, vault):
        stats = vault.vault_stats()
        assert stats["total_notes"] >= 10
        assert stats["total_folders"] >= 3
        assert stats["total_size_bytes"] > 0
        assert stats["total_words"] > 0
        assert stats["total_tags"] > 0
        assert "top_tags" in stats
        assert stats["read_only"] is False

    def test_stats_extensions(self, vault):
        stats = vault.vault_stats()
        assert ".md" in stats["extensions"]


class TestCreateNote:
    def test_create_simple(self, vault):
        result = vault.create_note("new-note.md", "Hello world")
        assert result["created"] is True
        # Verify we can read it
        note = vault.read_note("new-note.md")
        assert "Hello world" in note["body"]

    def test_create_with_frontmatter(self, vault):
        result = vault.create_note(
            "tagged-note.md",
            "Body content",
            frontmatter={"title": "Tagged", "tags": ["test"]},
        )
        assert result["created"] is True
        note = vault.read_note("tagged-note.md")
        assert note["frontmatter"]["title"] == "Tagged"

    def test_create_in_subfolder(self, vault):
        result = vault.create_note("new-folder/sub/note.md", "Deep note")
        assert result["created"] is True
        note = vault.read_note("new-folder/sub/note.md")
        assert "Deep note" in note["body"]

    def test_create_adds_md_extension(self, vault):
        result = vault.create_note("auto-ext", "Content")
        assert result["path"] == "auto-ext.md"

    def test_create_duplicate_fails(self, vault):
        with pytest.raises(FileExistsError):
            vault.create_note("index.md", "Duplicate")

    def test_create_readonly_fails(self, ro_vault):
        with pytest.raises(PermissionError):
            ro_vault.create_note("fail.md", "Content")


class TestUpdateNote:
    def test_update_replace(self, vault):
        result = vault.update_note("scratch.md", "Replaced content", mode="replace")
        assert result["updated"] is True
        note = vault.read_note("scratch.md")
        assert "Replaced content" in note["body"]
        assert "random thoughts" not in note["body"]

    def test_update_append(self, vault):
        result = vault.update_note("scratch.md", "\n\nAppended text.", mode="append")
        assert result["updated"] is True
        note = vault.read_note("scratch.md")
        assert "Appended text" in note["body"]
        assert "random thoughts" in note["body"]

    def test_update_prepend(self, vault):
        result = vault.update_note("scratch.md", "Prepended text.\n\n", mode="prepend")
        assert result["updated"] is True
        note = vault.read_note("scratch.md")
        assert "Prepended text" in note["body"]

    def test_update_preserves_frontmatter(self, vault):
        result = vault.update_note("projects/vault-mcp.md", "New body", mode="replace")
        assert result["updated"] is True
        note = vault.read_note("projects/vault-mcp.md")
        assert note["frontmatter"]["title"] == "vault-mcp"
        assert "New body" in note["body"]

    def test_update_nonexistent(self, vault):
        with pytest.raises(FileNotFoundError):
            vault.update_note("nonexistent.md", "Content")

    def test_update_invalid_mode(self, vault):
        with pytest.raises(ValueError, match="Invalid mode"):
            vault.update_note("scratch.md", "Content", mode="invalid")

    def test_update_readonly_fails(self, ro_vault):
        with pytest.raises(PermissionError):
            ro_vault.update_note("scratch.md", "Content")


class TestUpdateFrontmatter:
    def test_update_field(self, vault):
        result = vault.update_frontmatter("projects/vault-mcp.md", {"status": "released"})
        assert result["updated"] is True
        assert result["frontmatter"]["status"] == "released"

    def test_add_new_field(self, vault):
        result = vault.update_frontmatter("projects/vault-mcp.md", {"version": "1.0"})
        assert result["frontmatter"]["version"] == "1.0"
        assert result["frontmatter"]["title"] == "vault-mcp"

    def test_remove_field(self, vault):
        result = vault.update_frontmatter("projects/vault-mcp.md", {"priority": None})
        assert "priority" not in result["frontmatter"]

    def test_update_nonexistent(self, vault):
        with pytest.raises(FileNotFoundError):
            vault.update_frontmatter("nonexistent.md", {"key": "value"})

    def test_update_readonly_fails(self, ro_vault):
        with pytest.raises(PermissionError):
            ro_vault.update_frontmatter("index.md", {"key": "value"})


class TestDeleteNote:
    def test_delete_existing(self, vault):
        result = vault.delete_note("scratch.md")
        assert result["deleted"] is True
        with pytest.raises(FileNotFoundError):
            vault.read_note("scratch.md")

    def test_delete_in_subfolder(self, vault):
        result = vault.delete_note("deep/nested/note.md")
        assert result["deleted"] is True
        # Empty parent dirs should be cleaned up
        vault_path = vault.config.vault_path
        assert not os.path.exists(os.path.join(vault_path, "deep", "nested"))
        assert not os.path.exists(os.path.join(vault_path, "deep"))

    def test_delete_nonexistent(self, vault):
        with pytest.raises(FileNotFoundError):
            vault.delete_note("nonexistent.md")

    def test_delete_readonly_fails(self, ro_vault):
        with pytest.raises(PermissionError):
            ro_vault.delete_note("scratch.md")

    def test_delete_does_not_remove_nonempty_parent(self, vault):
        vault.delete_note("projects/inbox-mcp.md")
        vault_path = vault.config.vault_path
        # projects/ still has vault-mcp.md, so dir should remain
        assert os.path.isdir(os.path.join(vault_path, "projects"))

    def test_delete_path_traversal(self, vault):
        with pytest.raises((ValueError, FileNotFoundError)):
            vault.delete_note("../../etc/passwd")


class TestMoveNote:
    def test_move_basic(self, vault):
        result = vault.move_note("scratch.md", "archive/scratch.md")
        assert result["moved"] is True
        assert result["destination"] == "archive/scratch.md"
        note = vault.read_note("archive/scratch.md")
        assert "random thoughts" in note["body"]
        with pytest.raises(FileNotFoundError):
            vault.read_note("scratch.md")

    def test_rename_in_place(self, vault):
        result = vault.move_note("scratch.md", "scratchpad.md")
        assert result["moved"] is True
        note = vault.read_note("scratchpad.md")
        assert "random thoughts" in note["body"]

    def test_move_adds_md_extension(self, vault):
        result = vault.move_note("scratch.md", "archive/scratch")
        assert result["destination"] == "archive/scratch.md"

    def test_move_nonexistent_source(self, vault):
        with pytest.raises(FileNotFoundError):
            vault.move_note("nonexistent.md", "somewhere.md")

    def test_move_destination_exists(self, vault):
        with pytest.raises(FileExistsError):
            vault.move_note("scratch.md", "index.md")

    def test_move_readonly_fails(self, ro_vault):
        with pytest.raises(PermissionError):
            ro_vault.move_note("scratch.md", "new.md")

    def test_move_cleans_empty_source_dir(self, vault):
        result = vault.move_note("deep/nested/note.md", "moved-note.md")
        assert result["moved"] is True
        vault_path = vault.config.vault_path
        assert not os.path.exists(os.path.join(vault_path, "deep", "nested"))
        assert not os.path.exists(os.path.join(vault_path, "deep"))

    def test_move_path_traversal(self, vault):
        # normalize_path strips ../ so it won't escape, but won't raise ValueError
        # either — it just writes to a normalized path inside the vault
        result = vault.move_note("scratch.md", "../../etc/pwned.md")
        # The note lands at "etc/pwned.md" inside the vault (safe)
        assert result["moved"] is True
        note = vault.read_note("etc/pwned.md")
        assert "random thoughts" in note["body"]

    def test_move_updates_wikilinks_basename(self, vault):
        """Moving a note should update [[wikilinks]] in other files that reference it."""
        # Projects.md contains [[vault-mcp]]
        result = vault.move_note("projects/vault-mcp.md", "archive/vault-mcp-old.md")
        assert result["moved"] is True
        assert result["updated_links"] > 0
        # The wikilink in Projects.md should now point to the new name
        projects = vault.read_note("Projects.md")
        assert "vault-mcp-old" in projects["body"]

    def test_move_updates_wikilinks_full_path(self, vault):
        """Wikilinks using folder/name style should also be updated."""
        # Create a note that links using full path
        vault.create_note("linker.md", "See [[projects/inbox-mcp]] for details.")
        result = vault.move_note("projects/inbox-mcp.md", "archive/inbox-mcp.md")
        assert result["moved"] is True
        linker = vault.read_note("linker.md")
        assert "archive/inbox-mcp" in linker["body"]

    def test_move_returns_updated_links_count(self, vault):
        """updated_links should reflect how many files had their wikilinks rewritten."""
        result = vault.move_note("scratch.md", "archive/scratch.md")
        assert "updated_links" in result
        # scratch.md is not linked from other notes, so count should be 0
        assert result["updated_links"] == 0
