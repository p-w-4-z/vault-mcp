"""vault-mcp server — generic markdown vault access via MCP.

Exposes tools for reading, searching, writing, and managing markdown notes.
Works with any markdown folder: Obsidian, Logseq, LLM wiki, plain dirs.
Uses the MCP SDK's FastMCP for clean tool registration.

Search engines:
- Pure-Python BM25 (always available, scans on demand)
- FTS5 via sqlite3 stdlib (auto-enabled, persistent index, ranked search)
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .config import Config
from .git import (
    GitError,
    GitNotAvailable,
    NotAGitRepo,
    git_blame,
    git_commit,
    git_diff,
    git_history,
    git_log,
)
from .vault import Vault

# Global vault instance, initialized on first use
_vault: Vault | None = None


def _get_vault() -> Vault:
    """Get or create the vault instance."""
    global _vault
    if _vault is None:
        config = Config.from_env()
        _vault = Vault(config)
    return _vault


# Create the FastMCP server
mcp = FastMCP(
    name="vault-mcp",
    instructions=(
        "Markdown vault tools for reading, searching, and writing notes. "
        "Works with Obsidian, Logseq, LLM wikis, or any markdown folder. "
        "Supports full-text search via FTS5 (with BM25 ranking) and pure-Python fallback, "
        "frontmatter queries, tag search, wikilink resolution, and git history. "
        "Write operations can be disabled via read-only mode."
    ),
)


def _json(data: Any) -> str:
    """Format data as a JSON string for tool output."""
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


@mcp.tool()
def read_note(path: str) -> str:
    """Read a note by path, with parsed frontmatter, headings, links, and tags.

    Args:
        path: Relative path to the note (e.g., "folder/My Note.md")
    """
    vault = _get_vault()
    try:
        result = vault.read_note(path)
        return _json(result)
    except FileNotFoundError as e:
        return _json({"error": str(e)})
    except ValueError as e:
        return _json({"error": str(e)})


@mcp.tool()
def list_notes(
    folder: str = "",
    sort_by: str = "path",
    limit: int = 100,
    offset: int = 0,
) -> str:
    """List notes in the vault or a subfolder, with metadata.

    Args:
        folder: Subfolder to list (empty = entire vault, recursive)
        sort_by: Sort field — 'path', 'modified', 'title', or 'size'
        limit: Maximum notes to return (default: 100)
        offset: Skip first N results for pagination (default: 0)
    """
    vault = _get_vault()
    result = vault.list_notes(folder=folder, sort_by=sort_by, limit=limit, offset=offset)
    return _json(result)


@mcp.tool()
def search(query: str, max_results: int = 20) -> str:
    """Full-text search across all notes using BM25 relevance scoring.

    Returns matching notes ranked by relevance, with snippets showing
    where the query was found. Searches both note content and titles.

    Args:
        query: Search query (words are matched individually)
        max_results: Maximum results to return (default: 20)
    """
    vault = _get_vault()
    results = vault.search(query, max_results=max_results)
    return _json({"query": query, "results": results, "count": len(results)})


@mcp.tool()
def search_by_tag(tag: str, max_results: int = 50) -> str:
    """Find notes with a specific tag (from YAML frontmatter or inline #tags).

    Supports nested tags (e.g., "status/draft" matches "status/draft/review").

    Args:
        tag: Tag to search for (with or without # prefix)
        max_results: Maximum results to return (default: 50)
    """
    vault = _get_vault()
    results = vault.search_by_tag(tag, max_results=max_results)
    return _json({"tag": tag, "results": results, "count": len(results)})


@mcp.tool()
def search_by_frontmatter(
    field: str,
    value: str = "",
) -> str:
    """Query notes by YAML frontmatter field value.

    If value is provided, finds notes where the field equals that value.
    If value is empty, finds all notes that have the field defined.

    Args:
        field: Frontmatter field name (e.g., "status", "category", "author")
        value: Value to match (empty = any value, just check field exists)
    """
    vault = _get_vault()
    effective_value = value if value else None
    results = vault.search_by_frontmatter(field, effective_value)
    return _json({"field": field, "value": value or "(any)", "results": results, "count": len(results)})


@mcp.tool()
def get_tags() -> str:
    """List all tags in the vault with their note counts.

    Combines tags from YAML frontmatter and inline #tags.
    Returns tags sorted by frequency (most common first).
    """
    vault = _get_vault()
    tags = vault.get_tags()
    return _json({"tags": tags, "total": len(tags)})


@mcp.tool()
def get_backlinks(path: str) -> str:
    """Find all notes that link TO a given note via [[wikilinks]].

    Scans the entire vault for wikilinks pointing to the target note.
    Useful for understanding how a note connects to the rest of the vault.

    Args:
        path: Relative path to the target note
    """
    vault = _get_vault()
    try:
        results = vault.get_backlinks(path)
        return _json({"path": path, "backlinks": results, "count": len(results)})
    except (FileNotFoundError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def get_links(path: str) -> str:
    """Get all outgoing [[wikilinks]] from a note, with resolution status.

    Each link shows the target, resolved path (if it exists), and display text.
    Useful for checking link health and understanding note connections.

    Args:
        path: Relative path to the source note
    """
    vault = _get_vault()
    try:
        results = vault.get_links(path)
        return _json({"path": path, "links": results, "count": len(results)})
    except (FileNotFoundError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def vault_stats() -> str:
    """Get vault statistics: note count, word count, tag count, size, and top tags."""
    vault = _get_vault()
    result = vault.vault_stats()
    return _json(result)


@mcp.tool()
def create_note(
    path: str,
    content: str = "",
    frontmatter: str = "",
) -> str:
    """Create a new note with optional YAML frontmatter.

    Args:
        path: Relative path for the new note (e.g., "folder/My Note.md")
        content: Note body content in markdown
        frontmatter: JSON string of frontmatter fields (e.g., '{"tags": ["idea"], "status": "draft"}')
    """
    vault = _get_vault()
    if vault.config.read_only:
        return _json({"error": "Vault is in read-only mode"})

    fm_dict = None
    if frontmatter:
        try:
            fm_dict = json.loads(frontmatter)
        except json.JSONDecodeError as e:
            return _json({"error": f"Invalid frontmatter JSON: {e}"})

    try:
        result = vault.create_note(path, content, fm_dict)
        return _json(result)
    except (FileExistsError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def update_note(
    path: str,
    content: str,
    mode: str = "replace",
) -> str:
    """Update note content (full replace, append, or prepend).

    Preserves existing YAML frontmatter regardless of mode.

    Args:
        path: Relative path to the note
        content: New content (replaces body, or appended/prepended to it)
        mode: Update mode — 'replace', 'append', or 'prepend' (default: replace)
    """
    vault = _get_vault()
    if vault.config.read_only:
        return _json({"error": "Vault is in read-only mode"})

    try:
        result = vault.update_note(path, content, mode)
        return _json(result)
    except (FileNotFoundError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def update_frontmatter(
    path: str,
    updates: str,
) -> str:
    """Update just the YAML frontmatter of a note without touching the body.

    Pass a JSON object with fields to add/update. Set a field to null to remove it.

    Args:
        path: Relative path to the note
        updates: JSON string of frontmatter updates (e.g., '{"status": "published", "draft": null}')
    """
    vault = _get_vault()
    if vault.config.read_only:
        return _json({"error": "Vault is in read-only mode"})

    try:
        updates_dict = json.loads(updates)
    except json.JSONDecodeError as e:
        return _json({"error": f"Invalid updates JSON: {e}"})

    try:
        result = vault.update_frontmatter(path, updates_dict)
        return _json(result)
    except (FileNotFoundError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def delete_note(path: str) -> str:
    """Delete a note from the vault. Empty parent directories are cleaned up.

    Args:
        path: Relative path to the note to delete
    """
    vault = _get_vault()
    if vault.config.read_only:
        return _json({"error": "Vault is in read-only mode"})

    try:
        result = vault.delete_note(path)
        return _json(result)
    except (FileNotFoundError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def move_note(source: str, destination: str) -> str:
    """Move or rename a note within the vault. Creates destination directories as needed.

    All [[wikilinks]] referencing the old path are updated across the vault.

    Args:
        source: Current relative path of the note
        destination: New relative path for the note
    """
    vault = _get_vault()
    if vault.config.read_only:
        return _json({"error": "Vault is in read-only mode"})

    try:
        result = vault.move_note(source, destination)
        return _json(result)
    except (FileNotFoundError, FileExistsError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def search_fts(query: str, max_results: int = 20) -> str:
    """Full-text search using SQLite FTS5 with BM25 ranking.

    Faster than the basic search for large vaults. Supports advanced query syntax:
    - "exact phrase" — match an exact phrase
    - prefix* — prefix matching
    - python AND NOT deprecated — boolean operators
    - title:vault — search specific fields (path, title, content, tags)

    The index is built automatically on first use and kept in sync incrementally.
    Falls back to pure-Python BM25 search if FTS5 is unavailable.

    Args:
        query: Search query (supports FTS5 syntax for power users)
        max_results: Maximum results to return (default: 20)
    """
    vault = _get_vault()
    results = vault.search_fts(query, max_results=max_results)
    return _json({"query": query, "results": results, "count": len(results)})


@mcp.tool()
def rebuild_index() -> str:
    """Force a full rebuild of the FTS5 search index.

    Use this after bulk imports or if search results seem stale.
    The index is normally kept in sync automatically, so this is
    rarely needed.
    """
    vault = _get_vault()
    result = vault.rebuild_index()
    return _json(result)


@mcp.tool()
def git_log_tool(path: str = "", limit: int = 20) -> str:
    """Show git commit history for the vault or a specific file.

    Returns recent commits with hash, author, date, and message.
    Requires the vault to be a git repository.

    Args:
        path: Relative path to get history for a specific file (empty = entire vault)
        limit: Maximum number of commits to return (default: 20)
    """
    vault = _get_vault()
    try:
        commits = git_log(vault.path, path=path or None, limit=limit)
        return _json({"commits": commits, "count": len(commits)})
    except (GitNotAvailable, NotAGitRepo, GitError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def git_diff_tool(path: str = "") -> str:
    """Show uncommitted changes in the vault or a specific file.

    Returns a unified diff of all staged and unstaged changes against HEAD,
    along with a summary of files changed, insertions, and deletions.

    Args:
        path: Relative path to diff a specific file (empty = entire vault)
    """
    vault = _get_vault()
    try:
        result = git_diff(vault.path, path=path or None)
        return _json(result)
    except (GitNotAvailable, NotAGitRepo, GitError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def git_blame_tool(path: str) -> str:
    """Show line-by-line git blame for a file.

    Each line shows who last changed it, when, and in which commit.
    Only works on text files tracked by git.

    Args:
        path: Relative path to the file to blame
    """
    vault = _get_vault()
    try:
        lines = git_blame(vault.path, path)
        return _json({"path": path, "lines": lines, "total_lines": len(lines)})
    except (GitNotAvailable, NotAGitRepo, GitError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def git_history_tool(path: str, limit: int = 10) -> str:
    """Show version history for a file with diffs between each version.

    Returns each commit that touched the file, including the diff
    showing what changed in that commit. Useful for understanding
    how a note evolved over time.

    Args:
        path: Relative path to the file
        limit: Maximum number of versions to return (default: 10)
    """
    vault = _get_vault()
    try:
        versions = git_history(vault.path, path, limit=limit)
        return _json({"path": path, "versions": versions, "count": len(versions)})
    except (GitNotAvailable, NotAGitRepo, GitError, ValueError) as e:
        return _json({"error": str(e)})


@mcp.tool()
def git_commit_tool(message: str, paths: str = "") -> str:
    """Commit changes to the vault git repository.

    Can commit specific files or all changes. Write operation —
    blocked in read-only mode.

    Args:
        message: Commit message describing the changes
        paths: Comma-separated relative paths to commit (empty = commit all changes)
    """
    vault = _get_vault()
    if vault.config.read_only:
        return _json({"error": "Vault is in read-only mode"})

    try:
        path_list = [p.strip() for p in paths.split(",") if p.strip()] if paths else None
        result = git_commit(vault.path, message, paths=path_list)
        return _json(result)
    except (GitNotAvailable, NotAGitRepo, GitError, ValueError) as e:
        return _json({"error": str(e)})


def main() -> None:
    """Entry point for the vault-mcp server."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
