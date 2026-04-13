"""Search engine for markdown vaults.

Pure-Python search with no external dependencies:
- Full-text search with BM25-inspired scoring
- Frontmatter field queries
- Tag search (frontmatter + inline)
- Wikilink-based queries

Designed for vaults up to ~5000 notes. Scans on demand — no indexing step.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Any

from .frontmatter import extract_tags_from_frontmatter, parse_frontmatter
from .wikilinks import extract_inline_tags


@dataclass
class SearchResult:
    """A single search result."""
    path: str
    score: float
    title: str
    snippet: str
    matches: int = 0
    frontmatter: dict[str, Any] = field(default_factory=dict)


def _tokenize(text: str) -> list[str]:
    """Simple tokenizer: lowercase, split on non-alphanumeric."""
    return re.findall(r"[a-z0-9]+", text.lower())


def _compute_bm25_score(
    query_terms: list[str],
    doc_tokens: list[str],
    doc_count: int,
    avg_doc_length: float,
    term_doc_counts: dict[str, int],
    k1: float = 1.5,
    b: float = 0.75,
) -> float:
    """Compute BM25 relevance score for a document."""
    score = 0.0
    doc_length = len(doc_tokens)
    if doc_length == 0 or avg_doc_length == 0:
        return 0.0

    # Build term frequency map for this doc
    tf_map: dict[str, int] = {}
    for token in doc_tokens:
        tf_map[token] = tf_map.get(token, 0) + 1

    for term in query_terms:
        if term not in tf_map:
            continue
        tf = tf_map[term]
        df = term_doc_counts.get(term, 0)
        if df == 0:
            continue

        # IDF component
        idf = math.log((doc_count - df + 0.5) / (df + 0.5) + 1.0)

        # TF component with length normalization
        tf_norm = (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * doc_length / avg_doc_length))

        score += idf * tf_norm

    return score


def _extract_snippet(content: str, query: str, context_chars: int = 150) -> str:
    """Extract a relevant snippet around the first query match."""
    query_lower = query.lower()
    content_lower = content.lower()

    # Try to find the query as a phrase first
    pos = content_lower.find(query_lower)
    if pos == -1:
        # Try individual words
        for word in query_lower.split():
            pos = content_lower.find(word)
            if pos != -1:
                break

    if pos == -1:
        # No match found, return start of content
        return content[:context_chars * 2].strip()

    # Extract context around the match
    start = max(0, pos - context_chars)
    end = min(len(content), pos + len(query) + context_chars)

    snippet = content[start:end].strip()

    # Clean up boundaries
    if start > 0:
        snippet = "..." + snippet
    if end < len(content):
        snippet = snippet + "..."

    # Remove frontmatter if it leaked in
    if snippet.startswith("---"):
        fm_end = snippet.find("---", 3)
        if fm_end != -1:
            snippet = snippet[fm_end + 3:].strip()

    return snippet.replace("\n", " ").strip()


class SearchEngine:
    """Search engine that scans vault files on demand."""

    def __init__(self, vault_path: str, extensions: list[str], ignore_patterns: list[str], max_file_size: int):
        self.vault_path = vault_path
        self.extensions = extensions
        self.ignore_patterns = ignore_patterns
        self.max_file_size = max_file_size

    def _should_ignore(self, rel_path: str) -> bool:
        """Check if a path matches any ignore pattern."""
        parts = rel_path.replace("\\", "/").split("/")
        for pattern in self.ignore_patterns:
            clean_pattern = pattern.rstrip("/*")
            if clean_pattern in parts:
                return True
            # Also check if the rel_path starts with the pattern
            if rel_path.replace("\\", "/").startswith(clean_pattern + "/"):
                return True
            if rel_path.replace("\\", "/") == clean_pattern:
                return True
        return False

    def _list_files(self) -> list[str]:
        """List all matching files in the vault as relative paths."""
        files: list[str] = []
        for root, dirs, filenames in os.walk(self.vault_path):
            # Prune ignored directories in-place for efficiency
            dirs[:] = [
                d for d in dirs
                if not self._should_ignore(
                    os.path.relpath(os.path.join(root, d), self.vault_path)
                )
            ]
            for filename in filenames:
                _, ext = os.path.splitext(filename)
                if ext.lower() not in self.extensions:
                    continue
                abs_path = os.path.join(root, filename)
                rel_path = os.path.relpath(abs_path, self.vault_path).replace("\\", "/")
                if self._should_ignore(rel_path):
                    continue
                # Skip files exceeding size limit
                try:
                    if os.path.getsize(abs_path) > self.max_file_size:
                        continue
                except OSError:
                    continue
                files.append(rel_path)
        return sorted(files)

    def _read_file(self, rel_path: str) -> str | None:
        """Read a file by relative path. Returns None on failure."""
        abs_path = os.path.join(self.vault_path, rel_path)
        try:
            with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None

    def full_text_search(
        self,
        query: str,
        max_results: int = 50,
    ) -> list[SearchResult]:
        """Full-text search with BM25 scoring.

        Searches note content and titles. Returns results sorted by relevance.
        """
        if not query.strip():
            return []

        query_terms = _tokenize(query)
        if not query_terms:
            return []

        files = self._list_files()
        if not files:
            return []

        # First pass: tokenize all docs and compute corpus stats
        docs: list[tuple[str, str, list[str], dict[str, Any]]] = []
        term_doc_counts: dict[str, int] = {}
        total_length = 0

        for rel_path in files:
            content = self._read_file(rel_path)
            if content is None:
                continue
            fm, body = parse_frontmatter(content)
            # Include title/path in searchable text
            title = fm.get("title", "") or os.path.splitext(os.path.basename(rel_path))[0]
            searchable = f"{title} {body}"
            tokens = _tokenize(searchable)
            total_length += len(tokens)

            # Track which terms appear in this doc
            unique_terms = set(tokens)
            for term in query_terms:
                if term in unique_terms:
                    term_doc_counts[term] = term_doc_counts.get(term, 0) + 1

            docs.append((rel_path, content, tokens, fm))

        if not docs:
            return []

        avg_doc_length = total_length / len(docs)

        # Second pass: score documents
        results: list[SearchResult] = []
        for rel_path, content, tokens, fm in docs:
            score = _compute_bm25_score(
                query_terms=query_terms,
                doc_tokens=tokens,
                doc_count=len(docs),
                avg_doc_length=avg_doc_length,
                term_doc_counts=term_doc_counts,
            )
            if score <= 0:
                continue

            title = fm.get("title", "") or os.path.splitext(os.path.basename(rel_path))[0]
            # Boost title matches
            title_tokens = set(_tokenize(title))
            title_match_count = sum(1 for t in query_terms if t in title_tokens)
            if title_match_count > 0:
                score *= 1.0 + (0.5 * title_match_count)

            _, body = parse_frontmatter(content)
            snippet = _extract_snippet(body, query)

            # Count actual matches
            match_count = sum(
                1 for t in query_terms
                if t in set(tokens)
            )

            results.append(SearchResult(
                path=rel_path,
                score=round(score, 4),
                title=title,
                snippet=snippet,
                matches=match_count,
                frontmatter=fm,
            ))

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:max_results]

    def search_by_tag(
        self,
        tag: str,
        max_results: int = 50,
    ) -> list[SearchResult]:
        """Find notes with a specific tag (from frontmatter or inline #tags).

        Tag matching is case-insensitive and supports partial/prefix matching.
        """
        if not tag.strip():
            return []

        tag_clean = tag.strip().lstrip("#").lower()
        files = self._list_files()
        results: list[SearchResult] = []

        for rel_path in files:
            content = self._read_file(rel_path)
            if content is None:
                continue

            fm, body = parse_frontmatter(content)
            fm_tags = [t.lower() for t in extract_tags_from_frontmatter(fm)]
            inline_tags = [t.lower() for t in extract_inline_tags(body)]
            all_tags = fm_tags + inline_tags

            # Check for exact or prefix match
            matched = any(
                t == tag_clean or t.startswith(tag_clean + "/")
                for t in all_tags
            )
            if not matched:
                continue

            title = fm.get("title", "") or os.path.splitext(os.path.basename(rel_path))[0]
            results.append(SearchResult(
                path=rel_path,
                score=1.0,
                title=title,
                snippet=f"Tags: {', '.join(sorted(set(fm_tags + inline_tags)))}",
                frontmatter=fm,
            ))

        results.sort(key=lambda r: r.path)
        return results[:max_results]

    def search_by_frontmatter(
        self,
        field: str,
        value: str | None = None,
        max_results: int = 50,
    ) -> list[SearchResult]:
        """Query notes by frontmatter field.

        If value is provided, matches notes where field equals value.
        If value is None, matches notes that have the field at all.
        String comparison is case-insensitive.
        """
        if not field.strip():
            return []

        files = self._list_files()
        results: list[SearchResult] = []

        for rel_path in files:
            content = self._read_file(rel_path)
            if content is None:
                continue

            fm, body = parse_frontmatter(content)
            if field not in fm:
                continue

            if value is not None:
                fm_value = fm[field]
                # Handle list fields (e.g., tags: [a, b])
                if isinstance(fm_value, list):
                    matched = any(
                        str(v).lower() == value.lower()
                        for v in fm_value
                    )
                else:
                    matched = str(fm_value).lower() == value.lower()
                if not matched:
                    continue

            title = fm.get("title", "") or os.path.splitext(os.path.basename(rel_path))[0]
            field_value = fm[field]
            results.append(SearchResult(
                path=rel_path,
                score=1.0,
                title=title,
                snippet=f"{field}: {field_value}",
                frontmatter=fm,
            ))

        results.sort(key=lambda r: r.path)
        return results[:max_results]

    def get_all_tags(self) -> dict[str, int]:
        """Get all tags in the vault with their counts.

        Combines frontmatter tags and inline #tags.
        Returns dict mapping tag -> count.
        """
        tag_counts: dict[str, int] = {}
        files = self._list_files()

        for rel_path in files:
            content = self._read_file(rel_path)
            if content is None:
                continue

            fm, body = parse_frontmatter(content)
            fm_tags = extract_tags_from_frontmatter(fm)
            inline_tags = extract_inline_tags(body)

            # Combine and deduplicate per-note
            all_tags = set(fm_tags + inline_tags)
            for tag in all_tags:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1

        return dict(sorted(tag_counts.items(), key=lambda x: (-x[1], x[0])))
