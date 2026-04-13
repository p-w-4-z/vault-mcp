"""Tests for the search engine."""

import os

import pytest

from vault_mcp.config import Config
from vault_mcp.search import SearchEngine, _compute_bm25_score, _extract_snippet, _tokenize


class TestTokenize:
    def test_basic(self):
        assert _tokenize("Hello World") == ["hello", "world"]

    def test_mixed_case(self):
        assert _tokenize("CamelCase") == ["camelcase"]

    def test_numbers(self):
        assert _tokenize("version 2.0") == ["version", "2", "0"]

    def test_special_chars(self):
        assert _tokenize("hello-world_test") == ["hello", "world", "test"]

    def test_empty(self):
        assert _tokenize("") == []

    def test_unicode(self):
        tokens = _tokenize("café naïve")
        assert "caf" in tokens  # accent stripped by regex


class TestBM25Score:
    def test_matching_term(self):
        score = _compute_bm25_score(
            query_terms=["hello"],
            doc_tokens=["hello", "world", "hello"],
            doc_count=10,
            avg_doc_length=5.0,
            term_doc_counts={"hello": 3},
        )
        assert score > 0

    def test_no_match(self):
        score = _compute_bm25_score(
            query_terms=["missing"],
            doc_tokens=["hello", "world"],
            doc_count=10,
            avg_doc_length=5.0,
            term_doc_counts={"missing": 0},
        )
        assert score == 0.0

    def test_rare_term_scores_higher(self):
        common = _compute_bm25_score(
            query_terms=["the"],
            doc_tokens=["the", "cat", "sat"],
            doc_count=100,
            avg_doc_length=5.0,
            term_doc_counts={"the": 90},
        )
        rare = _compute_bm25_score(
            query_terms=["karpathy"],
            doc_tokens=["karpathy", "cat", "sat"],
            doc_count=100,
            avg_doc_length=5.0,
            term_doc_counts={"karpathy": 2},
        )
        assert rare > common

    def test_empty_doc(self):
        score = _compute_bm25_score(
            query_terms=["hello"],
            doc_tokens=[],
            doc_count=10,
            avg_doc_length=5.0,
            term_doc_counts={"hello": 1},
        )
        assert score == 0.0


class TestExtractSnippet:
    def test_basic_snippet(self):
        content = "Before the match. The query is here. After the match."
        snippet = _extract_snippet(content, "query", context_chars=20)
        assert "query" in snippet.lower()

    def test_query_not_found(self):
        content = "No match here."
        snippet = _extract_snippet(content, "missing", context_chars=20)
        assert snippet  # Returns start of content

    def test_empty_content(self):
        snippet = _extract_snippet("", "query")
        assert snippet == ""


class TestSearchEngine:
    @pytest.fixture
    def engine(self, vault_dir):
        return SearchEngine(
            vault_path=vault_dir,
            extensions=[".md"],
            ignore_patterns=[".git", ".obsidian", "__pycache__"],
            max_file_size=1_048_576,
        )

    def test_full_text_search_finds_match(self, engine):
        results = engine.full_text_search("vault-mcp")
        assert len(results) > 0
        paths = [r.path for r in results]
        assert any("vault-mcp" in p for p in paths)

    def test_full_text_search_relevance_order(self, engine):
        results = engine.full_text_search("vault-mcp")
        # The vault-mcp project page should rank higher than a daily note mentioning it
        if len(results) >= 2:
            assert results[0].score >= results[1].score

    def test_full_text_search_empty_query(self, engine):
        results = engine.full_text_search("")
        assert results == []

    def test_full_text_search_no_results(self, engine):
        results = engine.full_text_search("xyznonexistenttermxyz")
        assert results == []

    def test_full_text_search_max_results(self, engine):
        results = engine.full_text_search("the", max_results=3)
        assert len(results) <= 3

    def test_search_by_tag_frontmatter(self, engine):
        results = engine.search_by_tag("projects")
        assert len(results) > 0
        paths = [r.path for r in results]
        assert any("vault-mcp" in p for p in paths)

    def test_search_by_tag_inline(self, engine):
        results = engine.search_by_tag("todo")
        assert len(results) > 0

    def test_search_by_tag_nested(self, engine):
        # Our test data uses flat tags, but test the prefix matching
        results = engine.search_by_tag("research")
        assert len(results) > 0

    def test_search_by_tag_empty(self, engine):
        results = engine.search_by_tag("")
        assert results == []

    def test_search_by_tag_nonexistent(self, engine):
        results = engine.search_by_tag("nonexistenttag")
        assert results == []

    def test_search_by_frontmatter_with_value(self, engine):
        results = engine.search_by_frontmatter("status", "active")
        assert len(results) > 0
        for r in results:
            assert r.frontmatter.get("status") == "active"

    def test_search_by_frontmatter_field_exists(self, engine):
        results = engine.search_by_frontmatter("status")
        assert len(results) > 0

    def test_search_by_frontmatter_empty_field(self, engine):
        results = engine.search_by_frontmatter("")
        assert results == []

    def test_search_by_frontmatter_nonexistent_field(self, engine):
        results = engine.search_by_frontmatter("nonexistentfield")
        assert results == []

    def test_get_all_tags(self, engine):
        tags = engine.get_all_tags()
        assert "meta" in tags
        assert "projects" in tags
        assert tags["meta"] >= 1

    def test_ignores_obsidian_dir(self, engine):
        files = engine._list_files()
        assert not any(".obsidian" in f for f in files)

    def test_ignores_non_md_files(self, engine):
        files = engine._list_files()
        assert not any(f.endswith(".png") for f in files)

    def test_list_files_finds_all_notes(self, engine):
        files = engine._list_files()
        assert len(files) >= 10  # We created 11 .md files (excluding .obsidian)

    def test_search_case_insensitive(self, engine):
        results = engine.full_text_search("VAULT-MCP")
        assert len(results) > 0

    def test_search_multi_word(self, engine):
        results = engine.full_text_search("markdown vault server")
        assert len(results) > 0
