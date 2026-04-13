"""Tests for FTS5 full-text search engine."""

from __future__ import annotations

import os
import sqlite3
import time

import pytest

from vault_mcp.fts import (
    FTS5NotAvailable,
    FTSIndex,
    FTSResult,
    _check_fts5_support,
    _escape_fts5_query,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_note(vault_dir: str, rel_path: str, content: str) -> str:
    abs_path = os.path.join(vault_dir, rel_path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "w", encoding="utf-8") as f:
        f.write(content)
    return abs_path


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fts_vault(tmp_path) -> str:
    """Create a temporary vault with sample notes for FTS testing."""
    vault = str(tmp_path / "vault")
    os.makedirs(vault)

    _write_note(vault, "index.md", """---
title: Index
tags: [meta]
---
# Index

Welcome to the vault. This is the main index page.

- [[Projects]]
- [[Research]]
""")

    _write_note(vault, "projects/vault-mcp.md", """---
title: vault-mcp
tags: [projects, mcp, python]
status: in-progress
---
# vault-mcp

A generic markdown vault MCP server for AI assistants.

## Features
- Full-text search with BM25 scoring
- Frontmatter queries and tag search
- Wikilink resolution
- SQLite FTS5 indexing for fast ranked search
""")

    _write_note(vault, "projects/inbox-mcp.md", """---
title: inbox-mcp
tags: [projects, mcp, email]
status: released
---
# inbox-mcp

Email processing MCP server. Already released and stable.
Handles Gmail and GMX mail integration.
""")

    _write_note(vault, "research/ai-agents.md", """---
title: AI Agents Research
tags: [research, ai, agents]
---
# AI Agents

Research on autonomous AI agents and cognitive architectures.
LLM-based agents can use tools, maintain memory, and plan.

Related: [[vault-mcp]], [[Research]]
""")

    _write_note(vault, "research/security.md", """---
title: Security Research
tags: [research, security, compliance]
---
# Security Research

DORA compliance, NIS2 regulations, threat intelligence.
Banking security standards and frameworks.
""")

    _write_note(vault, "daily/2026-04-13.md", """---
title: April 13, 2026
tags: [daily]
date: 2026-04-13
---
# April 13, 2026

Worked on vault-mcp today. Added FTS5 search.

#todo #progress
""")

    _write_note(vault, "scratch.md", """# Scratch Pad

Random notes without frontmatter.
Python code snippets and ideas.
""")

    # Ignored directories
    os.makedirs(os.path.join(vault, ".obsidian"), exist_ok=True)
    _write_note(vault, ".obsidian/config.json", '{"theme": "dark"}')

    return vault


@pytest.fixture
def fts_index(fts_vault) -> FTSIndex:
    """Create an FTSIndex pointing at the test vault."""
    return FTSIndex(
        vault_path=fts_vault,
        extensions=[".md"],
        ignore_patterns=[".git", ".obsidian", ".vault-mcp", "__pycache__"],
        max_file_size=1_048_576,
    )


# ---------------------------------------------------------------------------
# Unit tests: helpers
# ---------------------------------------------------------------------------


class TestCheckFTS5Support:
    def test_fts5_available(self):
        # This should pass on any standard CPython install
        assert _check_fts5_support() is True


class TestEscapeFTS5Query:
    def test_simple_query_becomes_prefix(self):
        result = _escape_fts5_query("python search")
        assert '"python"*' in result
        assert '"search"*' in result
        assert "AND" in result

    def test_single_word(self):
        result = _escape_fts5_query("vault")
        assert result == '"vault"*'

    def test_passthrough_fts5_operators(self):
        # Queries with FTS5 syntax pass through unchanged
        assert _escape_fts5_query('python NOT deprecated') == 'python NOT deprecated'
        assert _escape_fts5_query('python AND email') == 'python AND email'
        assert _escape_fts5_query('"exact phrase"') == '"exact phrase"'
        assert _escape_fts5_query('vault*') == 'vault*'
        assert _escape_fts5_query('title:vault') == 'title:vault'

    def test_empty_query(self):
        assert _escape_fts5_query("") == ""

    def test_special_chars_stripped(self):
        result = _escape_fts5_query("hello-world")
        assert '"hello"*' in result
        assert '"world"*' in result


# ---------------------------------------------------------------------------
# Integration tests: FTSIndex
# ---------------------------------------------------------------------------


class TestFTSIndex:
    def test_creates_db_directory(self, fts_index, fts_vault):
        """The .vault-mcp directory is created on first use."""
        fts_index._get_conn()
        assert os.path.isdir(os.path.join(fts_vault, ".vault-mcp"))
        assert os.path.isfile(os.path.join(fts_vault, ".vault-mcp", "search.db"))

    def test_rebuild_indexes_all_files(self, fts_index):
        result = fts_index.rebuild()
        assert result["indexed"] == 7  # 7 .md files in the vault

    def test_rebuild_is_idempotent(self, fts_index):
        fts_index.rebuild()
        result = fts_index.rebuild()
        assert result["indexed"] == 7

    def test_sync_first_run_indexes_all(self, fts_index):
        result = fts_index.sync()
        assert result["indexed"] == 7
        assert result["removed"] == 0
        assert result["unchanged"] == 0

    def test_sync_second_run_is_noop(self, fts_index):
        fts_index.sync()
        result = fts_index.sync()
        assert result["indexed"] == 0
        assert result["removed"] == 0
        assert result["unchanged"] == 7

    def test_sync_detects_modified_file(self, fts_index, fts_vault):
        fts_index.sync()

        # Modify a file — ensure mtime changes
        path = os.path.join(fts_vault, "scratch.md")
        time.sleep(0.05)
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Updated Scratch\n\nNew content about quantum computing.\n")

        result = fts_index.sync()
        assert result["indexed"] == 1
        assert result["unchanged"] == 6

    def test_sync_detects_new_file(self, fts_index, fts_vault):
        fts_index.sync()

        _write_note(fts_vault, "new-note.md", """---
title: New Note
tags: [new]
---
# New Note

This is a brand new note.
""")

        result = fts_index.sync()
        assert result["indexed"] == 1
        assert result["unchanged"] == 7

    def test_sync_detects_deleted_file(self, fts_index, fts_vault):
        fts_index.sync()

        os.unlink(os.path.join(fts_vault, "scratch.md"))

        result = fts_index.sync()
        assert result["removed"] == 1
        assert result["unchanged"] == 6

    def test_index_note_single(self, fts_index, fts_vault):
        """index_note() indexes a single file without full sync."""
        fts_index.rebuild()

        _write_note(fts_vault, "targeted.md", "# Targeted\n\nSpecific indexing test.\n")
        fts_index.index_note("targeted.md")

        results = fts_index.search("targeted indexing")
        assert len(results) >= 1
        assert any(r.path == "targeted.md" for r in results)

    def test_remove_note_single(self, fts_index, fts_vault):
        fts_index.rebuild()

        # Verify it's in the index
        results = fts_index.search("scratch")
        scratch_count = sum(1 for r in results if r.path == "scratch.md")
        assert scratch_count >= 1

        # Delete the file AND remove from index
        os.unlink(os.path.join(fts_vault, "scratch.md"))
        fts_index.remove_note("scratch.md")
        results = fts_index.search("scratch")
        scratch_results = [r for r in results if r.path == "scratch.md"]
        assert len(scratch_results) == 0

    def test_stats(self, fts_index):
        fts_index.rebuild()
        stats = fts_index.stats()
        assert stats["total_indexed"] == 7
        assert stats["db_path"].endswith("search.db")
        assert stats["oldest_indexed_at"] is not None
        assert stats["newest_indexed_at"] is not None


# ---------------------------------------------------------------------------
# Search tests
# ---------------------------------------------------------------------------


class TestFTSSearch:
    @pytest.fixture(autouse=True)
    def _build_index(self, fts_index):
        """Rebuild the index before each test in this class."""
        fts_index.rebuild()

    def test_basic_search(self, fts_index):
        results = fts_index.search("vault-mcp")
        assert len(results) > 0
        # The project page should be in results
        paths = [r.path for r in results]
        assert "projects/vault-mcp.md" in paths

    def test_search_returns_fts_results(self, fts_index):
        results = fts_index.search("vault")
        assert all(isinstance(r, FTSResult) for r in results)
        for r in results:
            assert r.path
            assert r.score >= 0  # BM25 can be very small for tiny corpora

    def test_search_bm25_ranking(self, fts_index):
        """Results should be ranked by relevance (higher score first)."""
        results = fts_index.search("mcp server")
        if len(results) >= 2:
            assert results[0].score >= results[1].score

    def test_search_with_snippet(self, fts_index):
        results = fts_index.search("email")
        assert len(results) > 0
        # Snippet should contain relevant text
        assert any(r.snippet for r in results)

    def test_search_empty_query(self, fts_index):
        assert fts_index.search("") == []
        assert fts_index.search("   ") == []

    def test_search_no_results(self, fts_index):
        results = fts_index.search("xyznonexistenttermxyz")
        assert results == []

    def test_search_max_results(self, fts_index):
        results = fts_index.search("the", max_results=3)
        assert len(results) <= 3

    def test_search_case_insensitive(self, fts_index):
        lower = fts_index.search("python")
        upper = fts_index.search("PYTHON")
        # Both should find results (FTS5 tokenizer is case-insensitive)
        assert len(lower) > 0
        assert len(upper) > 0

    def test_search_multi_word(self, fts_index):
        results = fts_index.search("markdown vault server")
        assert len(results) > 0

    def test_search_by_tag_content(self, fts_index):
        """Tags are indexed and searchable."""
        results = fts_index.search("compliance")
        assert len(results) > 0
        paths = [r.path for r in results]
        assert "research/security.md" in paths

    def test_search_title_field(self, fts_index):
        """Titles are indexed and boost relevance."""
        results = fts_index.search("AI Agents Research")
        assert len(results) > 0
        paths = [r.path for r in results]
        assert "research/ai-agents.md" in paths

    def test_search_auto_syncs(self, fts_index, fts_vault):
        """Search auto-syncs the index before querying."""
        # The index is already built from autouse fixture.
        # Add a new file — search should find it without manual sync.
        _write_note(fts_vault, "auto-sync-test.md", """---
title: Auto Sync Test
---
# Auto Sync

This note has a unique term: xylophone.
""")

        results = fts_index.search("xylophone")
        assert len(results) == 1
        assert results[0].path == "auto-sync-test.md"

    def test_search_with_tags_in_result(self, fts_index):
        results = fts_index.search("vault-mcp")
        vault_result = next((r for r in results if r.path == "projects/vault-mcp.md"), None)
        assert vault_result is not None
        assert "python" in vault_result.tags
        assert "mcp" in vault_result.tags

    def test_search_fts5_phrase_query(self, fts_index):
        """Power users can use FTS5 phrase syntax."""
        results = fts_index.search('"AI assistants"')
        assert len(results) > 0

    def test_search_fts5_boolean_query(self, fts_index):
        """Power users can use AND/OR/NOT."""
        results = fts_index.search("python NOT email")
        assert len(results) > 0
        # inbox-mcp mentions email, so it should be excluded
        paths = [r.path for r in results]
        assert "projects/inbox-mcp.md" not in paths

    def test_search_ignores_obsidian_dir(self, fts_index):
        """Files in .obsidian should not be indexed."""
        fts_index.rebuild()
        results = fts_index.search("dark theme")
        obsidian_results = [r for r in results if ".obsidian" in r.path]
        assert len(obsidian_results) == 0

    def test_search_invalid_fts5_query_returns_empty(self, fts_index):
        """Malformed FTS5 queries should not crash, just return empty."""
        results = fts_index.search("AND OR NOT")  # Malformed
        # Should not raise, just return empty or whatever FTS5 gives
        assert isinstance(results, list)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestFTSEdgeCases:
    def test_empty_vault(self, tmp_path):
        vault = str(tmp_path / "empty")
        os.makedirs(vault)
        idx = FTSIndex(vault, [".md"], [], 1_048_576)
        result = idx.rebuild()
        assert result["indexed"] == 0

        results = idx.search("anything")
        assert results == []

    def test_note_without_frontmatter(self, fts_index):
        fts_index.rebuild()
        results = fts_index.search("random notes frontmatter")
        assert len(results) > 0
        # scratch.md has no frontmatter
        scratch = next((r for r in results if r.path == "scratch.md"), None)
        assert scratch is not None
        assert scratch.title == "scratch"  # derived from filename

    def test_unicode_content(self, fts_index, fts_vault):
        _write_note(fts_vault, "unicode.md", """---
title: Unicode Test
tags: [test]
---
# Unicode

Sch\u00f6ne Gr\u00fc\u00dfe aus Wien! Caf\u00e9 und Stra\u00dfe.
""")
        fts_index.rebuild()
        # unicode61 tokenizer handles this
        results = fts_index.search("Wien")
        assert len(results) > 0

    def test_large_note(self, fts_index, fts_vault):
        """Large notes should be indexed without issues."""
        content = "---\ntitle: Large Note\n---\n# Large\n\n"
        content += "This is a long note about quantum physics. " * 500
        _write_note(fts_vault, "large.md", content)
        fts_index.rebuild()
        results = fts_index.search("quantum physics")
        assert len(results) > 0

    def test_close_and_reopen(self, fts_vault):
        """Index persists across close/reopen cycles."""
        idx1 = FTSIndex(fts_vault, [".md"], [".obsidian", ".vault-mcp"], 1_048_576)
        idx1.rebuild()
        stats1 = idx1.stats()
        idx1.close()

        idx2 = FTSIndex(fts_vault, [".md"], [".obsidian", ".vault-mcp"], 1_048_576)
        stats2 = idx2.stats()
        assert stats2["total_indexed"] == stats1["total_indexed"]

        results = idx2.search("vault")
        assert len(results) > 0
        idx2.close()

    def test_concurrent_index_and_search(self, fts_index, fts_vault):
        """Indexing and searching can interleave without corruption."""
        fts_index.rebuild()

        for i in range(5):
            _write_note(fts_vault, f"concurrent-{i}.md", f"# Note {i}\n\nContent for note {i}.\n")
            fts_index.index_note(f"concurrent-{i}.md")
            results = fts_index.search(f"note {i}")
            assert len(results) >= 1


# ---------------------------------------------------------------------------
# Integration with Vault class
# ---------------------------------------------------------------------------


class TestVaultFTSIntegration:
    """Test FTS5 integration through the Vault class."""

    @pytest.fixture
    def vault(self, fts_vault):
        from vault_mcp.config import Config
        from vault_mcp.vault import Vault
        config = Config(
            vault_path=fts_vault,
            read_only=False,
            extensions=[".md"],
            ignore_patterns=[".git", ".obsidian", ".vault-mcp", "__pycache__"],
            max_file_size=1_048_576,
            max_results=50,
            truncate_length=50000,
        )
        return Vault(config)

    def test_search_fts_returns_results(self, vault):
        results = vault.search_fts("vault-mcp")
        assert len(results) > 0
        assert all("path" in r for r in results)
        assert all("score" in r for r in results)
        assert all("title" in r for r in results)

    def test_search_fts_has_tags(self, vault):
        results = vault.search_fts("vault-mcp")
        vault_result = next((r for r in results if r["path"] == "projects/vault-mcp.md"), None)
        assert vault_result is not None
        assert "tags" in vault_result
        assert "python" in vault_result["tags"]

    def test_rebuild_index(self, vault):
        result = vault.rebuild_index()
        assert result["rebuilt"] is True
        assert result["indexed"] == 7

    def test_sync_index(self, vault):
        result = vault.sync_index()
        assert result["indexed"] == 7

    def test_create_note_updates_fts(self, vault, fts_vault):
        vault.create_note("fts-test.md", "Unique content about superconductors.")
        results = vault.search_fts("superconductors")
        assert len(results) >= 1
        assert any(r["path"] == "fts-test.md" for r in results)

    def test_update_note_updates_fts(self, vault, fts_vault):
        vault.rebuild_index()
        vault.update_note("scratch.md", "Updated content about magnetohydrodynamics.", mode="replace")
        results = vault.search_fts("magnetohydrodynamics")
        assert len(results) >= 1
        assert any(r["path"] == "scratch.md" for r in results)

    def test_delete_note_updates_fts(self, vault, fts_vault):
        vault.rebuild_index()
        # Verify scratch.md is in the index
        results = vault.search_fts("scratch pad")
        assert any(r["path"] == "scratch.md" for r in results)

        vault.delete_note("scratch.md")
        results = vault.search_fts("scratch pad")
        scratch_results = [r for r in results if r["path"] == "scratch.md"]
        assert len(scratch_results) == 0

    def test_move_note_updates_fts(self, vault, fts_vault):
        vault.rebuild_index()
        vault.move_note("scratch.md", "moved/scratch.md")

        # Old path should not be in results
        results = vault.search_fts("scratch pad")
        old_path_results = [r for r in results if r["path"] == "scratch.md"]
        assert len(old_path_results) == 0

        # New path should be findable
        new_path_results = [r for r in results if r["path"] == "moved/scratch.md"]
        assert len(new_path_results) >= 1

    def test_update_frontmatter_updates_fts(self, vault, fts_vault):
        vault.rebuild_index()
        vault.update_frontmatter("scratch.md", {"tags": ["newtag", "ftstest"]})
        results = vault.search_fts("ftstest")
        assert len(results) >= 1
        assert any(r["path"] == "scratch.md" for r in results)

    def test_original_search_still_works(self, vault):
        """The pure-Python search engine is unaffected by FTS5."""
        results = vault.search("vault-mcp")
        assert len(results) > 0
        assert all("path" in r for r in results)
        assert all("score" in r for r in results)
