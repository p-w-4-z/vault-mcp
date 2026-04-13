"""Wikilink parser and resolver for markdown vaults.

Handles [[wikilink]] syntax including:
- [[Page Name]]
- [[Page Name|Display Text]]
- [[folder/Page Name]]
- [[Page Name#Heading]]
- [[Page Name#Heading|Display Text]]

Also handles inline #tags.
"""

from __future__ import annotations

import os
import re
from typing import Any

# Match [[wikilinks]] — captures full link and optional display text
_WIKILINK_RE = re.compile(
    r"\[\[([^\]|]+?)(?:\|([^\]]+?))?\]\]"
)

# Match inline #tags (not inside frontmatter, not inside code blocks)
# Tags start with # followed by word chars, can contain / for nested tags
_INLINE_TAG_RE = re.compile(
    r"(?<!\w)#([\w][\w/\-]*)",
)

# Match fenced code blocks to skip them
_CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`]+`")


def extract_wikilinks(content: str) -> list[dict[str, str]]:
    """Extract all [[wikilinks]] from content.

    Returns list of dicts with keys:
    - target: the link target (e.g., "Page Name", "folder/Page Name")
    - display: display text if specified, else same as target
    - heading: heading anchor if specified, else empty string
    - raw: the full raw match text
    """
    links: list[dict[str, str]] = []
    for match in _WIKILINK_RE.finditer(content):
        target_raw = match.group(1).strip()
        display = match.group(2)
        if display:
            display = display.strip()

        # Split target into page and heading
        heading = ""
        target = target_raw
        if "#" in target_raw:
            parts = target_raw.split("#", 1)
            target = parts[0].strip()
            heading = parts[1].strip()

        links.append({
            "target": target,
            "display": display or target or heading,
            "heading": heading,
            "raw": match.group(0),
        })
    return links


def extract_inline_tags(content: str) -> list[str]:
    """Extract inline #tags from markdown content.

    Skips tags inside code blocks and inline code.
    Returns deduplicated list of tags (without the # prefix).
    """
    # Remove code blocks to avoid false matches
    cleaned = _CODE_BLOCK_RE.sub("", content)
    cleaned = _INLINE_CODE_RE.sub("", cleaned)

    tags: list[str] = []
    seen: set[str] = set()
    for match in _INLINE_TAG_RE.finditer(cleaned):
        tag = match.group(1)
        if tag not in seen:
            tags.append(tag)
            seen.add(tag)
    return tags


def resolve_wikilink(
    target: str,
    source_path: str,
    vault_path: str,
    note_paths: list[str],
) -> str | None:
    """Resolve a wikilink target to an actual file path in the vault.

    Resolution order:
    1. Exact path match (with .md extension added if needed)
    2. Relative to source file's directory
    3. Filename-only match (search all directories)
    4. Case-insensitive filename match

    Args:
        target: The wikilink target (e.g., "Page Name" or "folder/Page")
        source_path: Path of the file containing the link (relative to vault)
        vault_path: Absolute path to vault root
        note_paths: List of all note paths (relative to vault root)

    Returns:
        Resolved relative path or None if not found.
    """
    if not target:
        return None

    # Normalize target
    target_normalized = target.replace("\\", "/")

    # 1. Exact match (with/without .md)
    candidates = [target_normalized]
    if not target_normalized.endswith(".md"):
        candidates.append(f"{target_normalized}.md")

    for candidate in candidates:
        if candidate in note_paths:
            return candidate

    # 2. Relative to source directory
    source_dir = os.path.dirname(source_path) if source_path else ""
    for candidate in candidates:
        relative = os.path.normpath(os.path.join(source_dir, candidate)).replace("\\", "/")
        if relative in note_paths:
            return relative

    # 3. Filename-only match
    target_filename = os.path.basename(target_normalized)
    if not target_filename.endswith(".md"):
        target_filename = f"{target_filename}.md"
    for path in note_paths:
        if os.path.basename(path) == target_filename:
            return path

    # 4. Case-insensitive match
    target_lower = target_filename.lower()
    for path in note_paths:
        if os.path.basename(path).lower() == target_lower:
            return path

    return None


def update_wikilinks_in_content(
    content: str,
    old_target: str,
    new_target: str,
) -> str:
    """Replace wikilinks pointing to old_target with new_target in content.

    Handles all wikilink forms: [[Target]], [[Target|Display]], [[Target#Heading]].
    Only replaces the target portion, preserving display text and heading anchors.

    Args:
        content: The markdown content to update.
        old_target: The old wikilink target to find (without .md extension).
        new_target: The new wikilink target to replace with (without .md extension).

    Returns:
        Updated content with wikilinks rewritten.
    """
    # Strip .md from targets for matching (wikilinks typically omit extensions)
    old_target_no_ext = old_target[:-3] if old_target.endswith(".md") else old_target
    new_target_no_ext = new_target[:-3] if new_target.endswith(".md") else new_target

    # Also compute basename variants (Obsidian often uses just the filename)
    old_basename = os.path.basename(old_target_no_ext)
    new_basename = os.path.basename(new_target_no_ext)

    def _replace_link(match: re.Match) -> str:
        target_raw = match.group(1).strip()
        display = match.group(2)

        # Split off heading anchor
        heading = ""
        target = target_raw
        if "#" in target_raw:
            parts = target_raw.split("#", 1)
            target = parts[0].strip()
            heading = parts[1].strip()

        # Check if this link matches the old target (full path or basename)
        target_normalized = target.replace("\\", "/")
        if target_normalized == old_target_no_ext or target_normalized == old_basename:
            # If original link used basename and new target is in same folder or simple,
            # keep using basename style. Otherwise use full path.
            if target_normalized == old_basename and "/" not in target_normalized:
                replacement = new_basename
            else:
                replacement = new_target_no_ext

            # Rebuild the link
            anchor = f"#{heading}" if heading else ""
            display_part = f"|{display.strip()}" if display else ""
            return f"[[{replacement}{anchor}{display_part}]]"

        return match.group(0)

    return _WIKILINK_RE.sub(_replace_link, content)


def build_backlink_index(
    notes: dict[str, str],
) -> dict[str, list[str]]:
    """Build a backlink index from note contents.

    Args:
        notes: Dict mapping relative_path -> content

    Returns:
        Dict mapping relative_path -> list of paths that link TO this note
    """
    note_paths = list(notes.keys())
    backlinks: dict[str, list[str]] = {path: [] for path in note_paths}

    for source_path, content in notes.items():
        links = extract_wikilinks(content)
        seen_targets: set[str] = set()
        for link in links:
            resolved = resolve_wikilink(
                target=link["target"],
                source_path=source_path,
                vault_path="",  # Not needed for relative resolution
                note_paths=note_paths,
            )
            if resolved and resolved != source_path and resolved not in seen_targets:
                seen_targets.add(resolved)
                if resolved in backlinks:
                    backlinks[resolved].append(source_path)

    return backlinks
