"""Core vault operations — read, write, list, stat.

This module handles all filesystem interactions with the vault.
All paths in the public API are relative to the vault root.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

from .config import Config
from .frontmatter import (
    parse_frontmatter,
    set_frontmatter,
    update_frontmatter as _update_frontmatter_content,
    extract_tags_from_frontmatter,
)
from .fts import FTS5NotAvailable, FTSIndex
from .search import SearchEngine, SearchResult
from .utils import (
    extract_heading,
    extract_headings,
    normalize_path,
    note_title_from_path,
    truncate_content,
    word_count,
)
from .wikilinks import (
    build_backlink_index,
    extract_inline_tags,
    extract_wikilinks,
    resolve_wikilink,
    update_wikilinks_in_content,
)


@dataclass
class NoteInfo:
    """Metadata about a note without full content."""
    path: str
    title: str
    size: int
    modified: float
    frontmatter: dict[str, Any]
    word_count: int = 0


class Vault:
    """Represents a markdown vault on the filesystem."""

    def __init__(self, config: Config):
        self.config = config
        self.path = config.vault_path
        self._search = SearchEngine(
            vault_path=config.vault_path,
            extensions=config.extensions,
            ignore_patterns=config.ignore_patterns,
            max_file_size=config.max_file_size,
        )
        # FTS5 index — lazy init, falls back to pure-Python search if unavailable
        self._fts: FTSIndex | None = None
        self._fts_available: bool | None = None

    def _get_fts(self) -> FTSIndex | None:
        """Get the FTS index, or None if FTS5 is not available."""
        if self._fts_available is False:
            return None
        if self._fts is None:
            try:
                self._fts = FTSIndex(
                    vault_path=self.config.vault_path,
                    extensions=self.config.extensions,
                    ignore_patterns=self.config.ignore_patterns,
                    max_file_size=self.config.max_file_size,
                )
                # Trigger connection to verify FTS5 support
                self._fts._get_conn()
                self._fts_available = True
            except FTS5NotAvailable:
                self._fts_available = False
                self._fts = None
                return None
        return self._fts

    def _abs_path(self, rel_path: str) -> str:
        """Convert relative path to absolute, with safety checks."""
        rel_path = normalize_path(rel_path)
        abs_path = os.path.normpath(os.path.join(self.path, rel_path))
        # Prevent directory traversal
        if not abs_path.startswith(os.path.normpath(self.path)):
            raise ValueError(f"Path '{rel_path}' escapes vault root")
        return abs_path

    def _rel_path(self, abs_path: str) -> str:
        """Convert absolute path to vault-relative."""
        return os.path.relpath(abs_path, self.path).replace("\\", "/")

    def _should_ignore(self, rel_path: str) -> bool:
        """Check if a path should be ignored."""
        return self._search._should_ignore(rel_path)

    def _has_valid_extension(self, rel_path: str) -> bool:
        """Check if file has a valid extension."""
        _, ext = os.path.splitext(rel_path)
        return ext.lower() in self.config.extensions

    # --- Read operations ---

    def read_note(self, path: str) -> dict[str, Any]:
        """Read a note by path.

        Returns dict with: path, title, content, body, frontmatter,
        word_count, headings, links, tags.
        """
        rel_path = normalize_path(path)
        abs_path = self._abs_path(rel_path)

        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Note not found: {rel_path}")

        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        fm, body = parse_frontmatter(content)
        title = fm.get("title", "") or extract_heading(body) or note_title_from_path(rel_path)

        # Extract links and tags
        links = extract_wikilinks(content)
        fm_tags = extract_tags_from_frontmatter(fm)
        inline_tags = extract_inline_tags(body)
        all_tags = sorted(set(fm_tags + inline_tags))

        # Apply truncation
        truncated_body = body
        if self.config.truncate_length > 0:
            truncated_body = truncate_content(body, self.config.truncate_length)

        stat = os.stat(abs_path)

        return {
            "path": rel_path,
            "title": title,
            "content": f"---\n{content.split('---', 2)[1]}\n---\n{truncated_body}" if "---" in content[:4] else truncated_body,
            "body": truncated_body,
            "frontmatter": fm,
            "word_count": word_count(body),
            "headings": extract_headings(body),
            "links": [{"target": l["target"], "display": l["display"]} for l in links],
            "tags": all_tags,
            "size": stat.st_size,
            "modified": stat.st_mtime,
        }

    def list_notes(
        self,
        folder: str = "",
        sort_by: str = "path",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List notes in the vault or a subfolder.

        Args:
            folder: Subfolder to list (empty = vault root, recursive)
            sort_by: Sort field — 'path', 'modified', 'title', 'size'
            limit: Max notes to return
            offset: Skip first N results (for pagination)

        Returns dict with: notes (list), total, limit, offset.
        """
        files = self._search._list_files()

        # Filter by folder if specified
        if folder:
            folder_norm = normalize_path(folder)
            if not folder_norm.endswith("/"):
                folder_norm += "/"
            files = [f for f in files if f.startswith(folder_norm) or f == folder_norm.rstrip("/")]

        # Build note info for each file
        notes: list[NoteInfo] = []
        for rel_path in files:
            abs_path = self._abs_path(rel_path)
            try:
                stat = os.stat(abs_path)
            except OSError:
                continue

            # Read just frontmatter for efficiency
            try:
                with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                    # Read first 2KB for frontmatter
                    head = f.read(2048)
                fm, body_start = parse_frontmatter(head)
            except OSError:
                fm = {}
                body_start = ""

            title = fm.get("title", "") or note_title_from_path(rel_path)
            notes.append(NoteInfo(
                path=rel_path,
                title=title,
                size=stat.st_size,
                modified=stat.st_mtime,
                frontmatter=fm,
            ))

        # Sort
        if sort_by == "modified":
            notes.sort(key=lambda n: n.modified, reverse=True)
        elif sort_by == "title":
            notes.sort(key=lambda n: n.title.lower())
        elif sort_by == "size":
            notes.sort(key=lambda n: n.size, reverse=True)
        else:
            notes.sort(key=lambda n: n.path)

        total = len(notes)
        paginated = notes[offset:offset + limit]

        return {
            "notes": [
                {
                    "path": n.path,
                    "title": n.title,
                    "size": n.size,
                    "modified": n.modified,
                    "frontmatter": n.frontmatter,
                }
                for n in paginated
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def search(self, query: str, max_results: int | None = None) -> list[dict[str, Any]]:
        """Full-text search across all notes."""
        limit = max_results or self.config.max_results
        results = self._search.full_text_search(query, max_results=limit)
        return [
            {
                "path": r.path,
                "title": r.title,
                "score": r.score,
                "snippet": r.snippet,
                "matches": r.matches,
            }
            for r in results
        ]

    def search_fts(self, query: str, max_results: int | None = None) -> list[dict[str, Any]]:
        """Full-text search using FTS5 with BM25 ranking.

        Falls back to the pure-Python search engine if FTS5 is unavailable.

        Supports FTS5 query syntax for power users:
        - ``"exact phrase"``
        - ``prefix*``
        - ``python AND NOT deprecated``
        - ``title:vault`` (column filter)

        Plain queries are auto-converted to prefix-match terms.
        """
        limit = max_results or self.config.max_results
        fts = self._get_fts()
        if fts is None:
            # Transparent fallback
            return self.search(query, max_results=limit)

        results = fts.search(query, max_results=limit)
        return [
            {
                "path": r.path,
                "title": r.title,
                "score": r.score,
                "snippet": r.snippet,
                "tags": r.tags,
            }
            for r in results
        ]

    def rebuild_index(self) -> dict[str, Any]:
        """Force a full rebuild of the FTS5 search index.

        Returns a summary of indexed files. Raises if FTS5 is unavailable.
        """
        fts = self._get_fts()
        if fts is None:
            return {"error": "FTS5 is not available in this Python build"}
        result = fts.rebuild()
        return {"rebuilt": True, **result}

    def sync_index(self) -> dict[str, Any]:
        """Incrementally sync the FTS5 index with the filesystem.

        Returns counts of indexed, removed, and unchanged files.
        """
        fts = self._get_fts()
        if fts is None:
            return {"error": "FTS5 is not available in this Python build"}
        return fts.sync()

    def search_by_tag(self, tag: str, max_results: int | None = None) -> list[dict[str, Any]]:
        """Find notes with a specific tag."""
        limit = max_results or self.config.max_results
        results = self._search.search_by_tag(tag, max_results=limit)
        return [
            {
                "path": r.path,
                "title": r.title,
                "tags": r.snippet,
            }
            for r in results
        ]

    def search_by_frontmatter(
        self,
        field: str,
        value: str | None = None,
        max_results: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query notes by frontmatter field."""
        limit = max_results or self.config.max_results
        results = self._search.search_by_frontmatter(field, value, max_results=limit)
        return [
            {
                "path": r.path,
                "title": r.title,
                "field_value": r.snippet,
                "frontmatter": r.frontmatter,
            }
            for r in results
        ]

    def get_tags(self) -> dict[str, int]:
        """Get all tags in the vault with counts."""
        return self._search.get_all_tags()

    def get_backlinks(self, path: str) -> list[dict[str, str]]:
        """Find all notes that link to a given note via [[wikilinks]].

        This scans all notes for wikilinks pointing to the target.
        """
        target_path = normalize_path(path)
        files = self._search._list_files()

        # Read all note contents for backlink building
        notes: dict[str, str] = {}
        for rel_path in files:
            content = self._search._read_file(rel_path)
            if content is not None:
                notes[rel_path] = content

        backlink_index = build_backlink_index(notes)
        linking_paths = backlink_index.get(target_path, [])

        results: list[dict[str, str]] = []
        for source_path in sorted(linking_paths):
            title = note_title_from_path(source_path)
            content = notes.get(source_path, "")
            if content:
                fm, _ = parse_frontmatter(content)
                title = fm.get("title", "") or title
            results.append({"path": source_path, "title": title})

        return results

    def get_links(self, path: str) -> list[dict[str, str | None]]:
        """Get all outgoing [[wikilinks]] from a note."""
        rel_path = normalize_path(path)
        abs_path = self._abs_path(rel_path)

        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Note not found: {rel_path}")

        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        links = extract_wikilinks(content)
        all_files = self._search._list_files()

        results: list[dict[str, str | None]] = []
        seen: set[str] = set()
        for link in links:
            if link["target"] in seen:
                continue
            seen.add(link["target"])

            resolved = resolve_wikilink(
                target=link["target"],
                source_path=rel_path,
                vault_path=self.path,
                note_paths=all_files,
            )
            results.append({
                "target": link["target"],
                "resolved_path": resolved,
                "display": link["display"],
                "exists": resolved is not None,
            })

        return results

    def vault_stats(self) -> dict[str, Any]:
        """Get vault statistics."""
        files = self._search._list_files()
        total_size = 0
        total_words = 0
        total_notes = len(files)

        for rel_path in files:
            abs_path = self._abs_path(rel_path)
            try:
                stat = os.stat(abs_path)
                total_size += stat.st_size
            except OSError:
                continue

            content = self._search._read_file(rel_path)
            if content:
                _, body = parse_frontmatter(content)
                total_words += word_count(body)

        tags = self._search.get_all_tags()

        # Count folders
        folders: set[str] = set()
        for f in files:
            parts = f.split("/")
            for i in range(1, len(parts)):
                folders.add("/".join(parts[:i]))

        return {
            "vault_path": self.path,
            "total_notes": total_notes,
            "total_folders": len(folders),
            "total_size_bytes": total_size,
            "total_words": total_words,
            "total_tags": len(tags),
            "top_tags": dict(list(tags.items())[:20]),
            "extensions": self.config.extensions,
            "read_only": self.config.read_only,
        }

    # --- Write operations ---

    def _check_writable(self) -> None:
        """Raise if vault is in read-only mode."""
        if self.config.read_only:
            raise PermissionError("Vault is in read-only mode")

    def create_note(
        self,
        path: str,
        content: str = "",
        frontmatter: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new note.

        Args:
            path: Relative path for the new note (e.g., "folder/My Note.md")
            content: Note body content (markdown)
            frontmatter: Optional frontmatter dict

        Returns dict with: path, created.
        Raises FileExistsError if note already exists.
        """
        self._check_writable()
        rel_path = normalize_path(path)

        # Ensure .md extension
        if not rel_path.endswith(".md"):
            rel_path += ".md"

        abs_path = self._abs_path(rel_path)

        if os.path.exists(abs_path):
            raise FileExistsError(f"Note already exists: {rel_path}")

        # Create parent directories
        parent = os.path.dirname(abs_path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)

        # Build content with frontmatter
        if frontmatter:
            full_content = set_frontmatter(content, frontmatter)
        else:
            full_content = content

        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(full_content)

        # Keep FTS index warm
        fts = self._get_fts()
        if fts is not None:
            fts.index_note(rel_path)

        return {"path": rel_path, "created": True}

    def update_note(
        self,
        path: str,
        content: str,
        mode: str = "replace",
    ) -> dict[str, Any]:
        """Update note content.

        Args:
            path: Relative path to the note
            content: New content
            mode: 'replace' (full body replace), 'append', or 'prepend'

        Returns dict with: path, updated, mode.
        """
        self._check_writable()
        rel_path = normalize_path(path)
        abs_path = self._abs_path(rel_path)

        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Note not found: {rel_path}")

        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            existing = f.read()

        fm, body = parse_frontmatter(existing)

        if mode == "append":
            new_body = body + "\n" + content
        elif mode == "prepend":
            new_body = content + "\n" + body
        elif mode == "replace":
            new_body = content
        else:
            raise ValueError(f"Invalid mode: {mode}. Use 'replace', 'append', or 'prepend'.")

        # Preserve frontmatter
        if fm:
            full_content = set_frontmatter(new_body, fm)
        else:
            full_content = new_body

        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(full_content)

        # Keep FTS index warm
        fts = self._get_fts()
        if fts is not None:
            fts.index_note(rel_path)

        return {"path": rel_path, "updated": True, "mode": mode}

    def update_frontmatter(
        self,
        path: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        """Update just the frontmatter of a note.

        Keys with None values are removed. Other keys are added/updated.

        Returns dict with: path, updated, frontmatter (new state).
        """
        self._check_writable()
        rel_path = normalize_path(path)
        abs_path = self._abs_path(rel_path)

        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Note not found: {rel_path}")

        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        new_content = _update_frontmatter_content(content, updates)

        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(new_content)

        # Keep FTS index warm
        fts = self._get_fts()
        if fts is not None:
            fts.index_note(rel_path)

        # Parse the new frontmatter to return it
        new_fm, _ = parse_frontmatter(new_content)

        return {"path": rel_path, "updated": True, "frontmatter": new_fm}

    def delete_note(self, path: str) -> dict[str, Any]:
        """Delete a note from the vault.

        Returns dict with: path, deleted.
        """
        self._check_writable()
        rel_path = normalize_path(path)
        abs_path = self._abs_path(rel_path)

        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Note not found: {rel_path}")

        # Remove from FTS index before deleting file
        fts = self._get_fts()
        if fts is not None:
            fts.remove_note(rel_path)

        os.unlink(abs_path)

        # Clean up empty parent directories up to vault root
        parent = os.path.dirname(abs_path)
        vault_norm = os.path.normpath(self.path)
        while parent != vault_norm and os.path.isdir(parent):
            try:
                os.rmdir(parent)  # only removes if empty
                parent = os.path.dirname(parent)
            except OSError:
                break

        return {"path": rel_path, "deleted": True}

    def move_note(self, source: str, destination: str) -> dict[str, Any]:
        """Move or rename a note within the vault.

        Updates all [[wikilinks]] across the vault that reference the old path
        to point to the new path.

        Args:
            source: Current relative path
            destination: New relative path

        Returns dict with: source, destination, moved, updated_links (count of files with rewritten links).
        """
        self._check_writable()
        src_rel = normalize_path(source)
        dst_rel = normalize_path(destination)

        if not dst_rel.endswith(".md"):
            dst_rel += ".md"

        src_abs = self._abs_path(src_rel)
        dst_abs = self._abs_path(dst_rel)

        if not os.path.isfile(src_abs):
            raise FileNotFoundError(f"Source note not found: {src_rel}")
        if os.path.exists(dst_abs):
            raise FileExistsError(f"Destination already exists: {dst_rel}")

        # Create destination parent directories
        parent = os.path.dirname(dst_abs)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)

        os.rename(src_abs, dst_abs)

        # Update FTS index: remove old path, index new path
        fts = self._get_fts()
        if fts is not None:
            fts.remove_note(src_rel)
            fts.index_note(dst_rel)

        # Update wikilinks across the vault that reference the old path
        updated_links = 0
        all_files = self._search._list_files()
        for rel_path in all_files:
            abs_path = self._abs_path(rel_path)
            if not os.path.isfile(abs_path):
                continue
            try:
                with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
            except OSError:
                continue

            new_content = update_wikilinks_in_content(content, src_rel, dst_rel)
            if new_content != content:
                with open(abs_path, "w", encoding="utf-8") as f:
                    f.write(new_content)
                updated_links += 1

        # Clean up empty source parent directories
        src_parent = os.path.dirname(src_abs)
        vault_norm = os.path.normpath(self.path)
        while src_parent != vault_norm and os.path.isdir(src_parent):
            try:
                os.rmdir(src_parent)
                src_parent = os.path.dirname(src_parent)
            except OSError:
                break

        return {"source": src_rel, "destination": dst_rel, "moved": True, "updated_links": updated_links}
