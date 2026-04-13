"""FTS5 full-text search engine backed by SQLite.

Uses Python's stdlib sqlite3 with the FTS5 extension for fast, ranked
full-text search. Zero additional dependencies.

The FTS5 index lives at ``{vault_root}/.vault-mcp/search.db`` and is
treated as a rebuildable cache — the vault files on disk are always the
source of truth.

Key design decisions:
- Contentless FTS5 table (``content=''``) to avoid duplicating note text
  in the database. Snippets are read from disk on demand.
- Incremental indexing via mtime tracking — only changed files are
  re-indexed on each search.
- Transparent fallback: if FTS5 is not available in the runtime's SQLite
  build, callers get a clear ``FTS5NotAvailable`` exception.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from .frontmatter import extract_tags_from_frontmatter, parse_frontmatter
from .wikilinks import extract_inline_tags

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class FTS5NotAvailable(RuntimeError):
    """Raised when the SQLite build does not include FTS5."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _check_fts5_support() -> bool:
    """Return True if the runtime sqlite3 module supports FTS5."""
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE _fts5_test USING fts5(x)")
        conn.execute("DROP TABLE _fts5_test")
        conn.close()
        return True
    except Exception:
        return False


def _escape_fts5_query(query: str) -> str:
    """Escape a user query for safe use in an FTS5 MATCH expression.

    If the query already contains FTS5 operators (AND, OR, NOT, NEAR,
    quotes, column filters with ``:``, prefix ``*``), pass it through
    as-is so power users can write raw FTS5 queries.

    Otherwise, treat every token as a prefix search term joined by AND
    so that partial-word matches work out of the box.
    """
    # Detect explicit FTS5 syntax
    fts5_operators = re.compile(
        r'\b(AND|OR|NOT|NEAR)\b|[":*^]', re.IGNORECASE
    )
    if fts5_operators.search(query):
        return query

    # Simple query — tokenise and make each token a prefix match
    tokens = re.findall(r"[a-zA-Z0-9]+", query)
    if not tokens:
        return query
    return " AND ".join(f'"{t}"*' for t in tokens)


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS file_meta (
    path        TEXT PRIMARY KEY,
    mtime       REAL NOT NULL,
    indexed_at  REAL NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    path,
    title,
    content,
    tags,
    tokenize='unicode61'
);
"""

# ---------------------------------------------------------------------------
# FTSIndex
# ---------------------------------------------------------------------------


@dataclass
class FTSResult:
    """A single FTS5 search result."""

    path: str
    title: str
    score: float
    snippet: str = ""
    tags: list[str] = field(default_factory=list)


class FTSIndex:
    """Manages a SQLite FTS5 index for a markdown vault.

    Usage::

        idx = FTSIndex(vault_path, extensions, ignore_patterns, max_file_size)
        results = idx.search("python async", max_results=20)
        idx.rebuild()   # force full re-index
    """

    def __init__(
        self,
        vault_path: str,
        extensions: list[str],
        ignore_patterns: list[str],
        max_file_size: int,
    ) -> None:
        self.vault_path = vault_path
        self.extensions = extensions
        self.ignore_patterns = ignore_patterns
        self.max_file_size = max_file_size

        self._db_dir = os.path.join(vault_path, ".vault-mcp")
        self._db_path = os.path.join(self._db_dir, "search.db")
        self._conn: sqlite3.Connection | None = None
        self._fts5_available: bool | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _ensure_fts5(self) -> None:
        """Raise if FTS5 is not available."""
        if self._fts5_available is None:
            self._fts5_available = _check_fts5_support()
        if not self._fts5_available:
            raise FTS5NotAvailable(
                "FTS5 is not available in this Python's sqlite3 build. "
                "Falling back to the pure-Python search engine."
            )

    def _get_conn(self) -> sqlite3.Connection:
        """Return a (lazily created) database connection."""
        if self._conn is not None:
            return self._conn

        self._ensure_fts5()

        os.makedirs(self._db_dir, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA_SQL)
        return self._conn

    def close(self) -> None:
        """Close the database connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ------------------------------------------------------------------
    # File scanning (shared logic with SearchEngine)
    # ------------------------------------------------------------------

    def _should_ignore(self, rel_path: str) -> bool:
        """Check if a path matches any ignore pattern."""
        parts = rel_path.replace("\\", "/").split("/")
        for pattern in self.ignore_patterns:
            clean = pattern.rstrip("/*")
            if clean in parts:
                return True
            if rel_path.replace("\\", "/").startswith(clean + "/"):
                return True
            if rel_path.replace("\\", "/") == clean:
                return True
        return False

    def _list_vault_files(self) -> list[str]:
        """List all matching files as vault-relative paths."""
        files: list[str] = []
        for root, dirs, filenames in os.walk(self.vault_path):
            dirs[:] = [
                d for d in dirs
                if not self._should_ignore(
                    os.path.relpath(os.path.join(root, d), self.vault_path)
                )
            ]
            for fname in filenames:
                _, ext = os.path.splitext(fname)
                if ext.lower() not in self.extensions:
                    continue
                abs_path = os.path.join(root, fname)
                rel_path = os.path.relpath(abs_path, self.vault_path).replace("\\", "/")
                if self._should_ignore(rel_path):
                    continue
                try:
                    if os.path.getsize(abs_path) > self.max_file_size:
                        continue
                except OSError:
                    continue
                files.append(rel_path)
        return sorted(files)

    def _read_file(self, rel_path: str) -> str | None:
        """Read a vault file by relative path."""
        abs_path = os.path.join(self.vault_path, rel_path)
        try:
            with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None

    # ------------------------------------------------------------------
    # Indexing
    # ------------------------------------------------------------------

    def _parse_note(self, rel_path: str, content: str) -> dict[str, str]:
        """Extract indexable fields from a note."""
        fm, body = parse_frontmatter(content)
        title = fm.get("title", "") or os.path.splitext(os.path.basename(rel_path))[0]

        fm_tags = extract_tags_from_frontmatter(fm)
        inline_tags = extract_inline_tags(body)
        all_tags = sorted(set(fm_tags + inline_tags))

        return {
            "path": rel_path,
            "title": str(title),
            "content": body,
            "tags": " ".join(all_tags),
        }

    def _index_file(self, conn: sqlite3.Connection, rel_path: str, mtime: float) -> None:
        """Index or re-index a single file."""
        content = self._read_file(rel_path)
        if content is None:
            return

        fields = self._parse_note(rel_path, content)

        # Remove old FTS entry if the file was previously indexed
        row = conn.execute(
            "SELECT rowid FROM file_meta WHERE path = ?", (rel_path,)
        ).fetchone()
        if row is not None:
            conn.execute("DELETE FROM notes_fts WHERE rowid = ?", (row[0],))

        # Upsert file_meta
        conn.execute(
            "INSERT OR REPLACE INTO file_meta (path, mtime, indexed_at) VALUES (?, ?, ?)",
            (rel_path, mtime, time.time()),
        )

        # Get the rowid that was just inserted/replaced
        new_rowid = conn.execute(
            "SELECT rowid FROM file_meta WHERE path = ?", (rel_path,)
        ).fetchone()[0]

        # Insert into FTS
        conn.execute(
            "INSERT INTO notes_fts(rowid, path, title, content, tags) VALUES (?, ?, ?, ?, ?)",
            (new_rowid, fields["path"], fields["title"], fields["content"], fields["tags"]),
        )

    def _remove_file(self, conn: sqlite3.Connection, rel_path: str) -> None:
        """Remove a file from the index."""
        row = conn.execute(
            "SELECT rowid FROM file_meta WHERE path = ?", (rel_path,)
        ).fetchone()
        if row is not None:
            conn.execute("DELETE FROM notes_fts WHERE rowid = ?", (row[0],))
            conn.execute("DELETE FROM file_meta WHERE path = ?", (rel_path,))

    def sync(self) -> dict[str, int]:
        """Incrementally sync the index with the filesystem.

        Only re-indexes files whose mtime has changed since last indexing.
        Removes index entries for files that no longer exist on disk.

        Returns a summary dict: ``{"indexed": N, "removed": M, "unchanged": P}``.
        """
        conn = self._get_conn()
        vault_files = self._list_vault_files()
        vault_set = set(vault_files)

        # Load existing metadata
        existing: dict[str, float] = {}
        for path, mtime in conn.execute("SELECT path, mtime FROM file_meta"):
            existing[path] = mtime

        indexed = 0
        removed = 0
        unchanged = 0

        # Remove deleted files
        for path in list(existing.keys()):
            if path not in vault_set:
                self._remove_file(conn, path)
                removed += 1

        # Index new or changed files
        for rel_path in vault_files:
            abs_path = os.path.join(self.vault_path, rel_path)
            try:
                mtime = os.path.getmtime(abs_path)
            except OSError:
                continue

            old_mtime = existing.get(rel_path)
            if old_mtime is not None and abs(mtime - old_mtime) < 0.001:
                unchanged += 1
                continue

            self._index_file(conn, rel_path, mtime)
            indexed += 1

        conn.commit()
        return {"indexed": indexed, "removed": removed, "unchanged": unchanged}

    def rebuild(self) -> dict[str, int]:
        """Drop and fully rebuild the index from scratch.

        Returns a summary dict: ``{"indexed": N}``.
        """
        conn = self._get_conn()

        # Wipe everything
        conn.execute("DELETE FROM file_meta")
        conn.execute("DELETE FROM notes_fts")

        vault_files = self._list_vault_files()
        indexed = 0

        for rel_path in vault_files:
            abs_path = os.path.join(self.vault_path, rel_path)
            try:
                mtime = os.path.getmtime(abs_path)
            except OSError:
                continue
            self._index_file(conn, rel_path, mtime)
            indexed += 1

        conn.commit()
        return {"indexed": indexed}

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        max_results: int = 50,
    ) -> list[FTSResult]:
        """Run a full-text search with BM25 ranking.

        Automatically syncs the index before searching (incremental — fast
        if nothing changed).

        The ``query`` supports FTS5 syntax for power users:
        - ``"exact phrase"``
        - ``python*`` (prefix)
        - ``python AND NOT deprecated``
        - ``title:vault`` (column filter)

        Plain queries are auto-converted to prefix-match terms.
        """
        if not query or not query.strip():
            return []

        # Ensure index is up-to-date
        self.sync()

        conn = self._get_conn()
        fts_query = _escape_fts5_query(query)

        try:
            rows = conn.execute(
                """
                SELECT
                    fm.path,
                    bm25(notes_fts, 1.0, 5.0, 1.0, 2.0) AS rank
                FROM notes_fts
                JOIN file_meta fm ON fm.rowid = notes_fts.rowid
                WHERE notes_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, max_results),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            logger.warning("FTS5 query failed: %s — query was: %s", exc, fts_query)
            return []

        results: list[FTSResult] = []
        for path, rank in rows:
            # BM25 returns negative scores (lower = better match). Negate
            # for a positive score where higher is better.
            score = -rank if rank != 0.0 else 0.0001

            content = self._read_file(path)
            if content is None:
                continue

            fm, body = parse_frontmatter(content)
            title = fm.get("title", "") or os.path.splitext(os.path.basename(path))[0]

            fm_tags = extract_tags_from_frontmatter(fm)
            inline_tags = extract_inline_tags(body)
            all_tags = sorted(set(fm_tags + inline_tags))

            snippet = _extract_snippet(body, query)

            results.append(
                FTSResult(
                    path=path,
                    title=str(title),
                    score=round(score, 6),
                    snippet=snippet,
                    tags=all_tags,
                )
            )

        return results

    # ------------------------------------------------------------------
    # Targeted updates (called after write operations)
    # ------------------------------------------------------------------

    def index_note(self, rel_path: str) -> None:
        """Index or re-index a single note (after create/update)."""
        abs_path = os.path.join(self.vault_path, rel_path)
        try:
            mtime = os.path.getmtime(abs_path)
        except OSError:
            return
        conn = self._get_conn()
        self._index_file(conn, rel_path, mtime)
        conn.commit()

    def remove_note(self, rel_path: str) -> None:
        """Remove a single note from the index (after delete)."""
        conn = self._get_conn()
        self._remove_file(conn, rel_path)
        conn.commit()

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        """Return index statistics."""
        conn = self._get_conn()
        total = conn.execute("SELECT COUNT(*) FROM file_meta").fetchone()[0]
        oldest = conn.execute("SELECT MIN(indexed_at) FROM file_meta").fetchone()[0]
        newest = conn.execute("SELECT MAX(indexed_at) FROM file_meta").fetchone()[0]
        return {
            "total_indexed": total,
            "oldest_indexed_at": oldest,
            "newest_indexed_at": newest,
            "db_path": self._db_path,
        }


# ---------------------------------------------------------------------------
# Snippet extraction (reused from search.py concept but kept local)
# ---------------------------------------------------------------------------


def _extract_snippet(content: str, query: str, context_chars: int = 150) -> str:
    """Extract a snippet around the first query match in content."""
    query_lower = query.lower()
    content_lower = content.lower()

    pos = content_lower.find(query_lower)
    if pos == -1:
        for word in query_lower.split():
            if len(word) < 2:
                continue
            pos = content_lower.find(word)
            if pos != -1:
                break

    if pos == -1:
        return content[:context_chars * 2].strip()

    start = max(0, pos - context_chars)
    end = min(len(content), pos + len(query) + context_chars)
    snippet = content[start:end].strip()

    if start > 0:
        snippet = "..." + snippet
    if end < len(content):
        snippet = snippet + "..."

    if snippet.startswith("---"):
        fm_end = snippet.find("---", 3)
        if fm_end != -1:
            snippet = snippet[fm_end + 3:].strip()

    return snippet.replace("\n", " ").strip()
