"""Markdown utilities — truncation, summaries, word counting.

All functions are pure and stateless. No vault or file operations here.
"""

from __future__ import annotations

import re


def truncate_content(content: str, max_length: int) -> str:
    """Truncate content to max_length chars, breaking at a paragraph or line boundary.

    Returns the content with a truncation notice appended if truncated.
    If max_length is 0 or negative, returns content unchanged.
    """
    if max_length <= 0 or len(content) <= max_length:
        return content

    # Find last good break point before max_length
    truncated = content[:max_length]

    # Prefer paragraph break
    last_para = truncated.rfind("\n\n")
    if last_para > max_length * 0.5:
        truncated = truncated[:last_para]
    else:
        # Fall back to line break
        last_line = truncated.rfind("\n")
        if last_line > max_length * 0.5:
            truncated = truncated[:last_line]

    remaining = len(content) - len(truncated)
    return f"{truncated}\n\n[...truncated, {remaining} more characters]"


def word_count(text: str) -> int:
    """Count words in text."""
    return len(text.split())


def extract_heading(content: str) -> str | None:
    """Extract the first H1 heading from markdown content.

    Returns the heading text without the # prefix, or None.
    """
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("##"):
            return stripped[2:].strip()
    return None


def extract_headings(content: str) -> list[dict[str, str | int]]:
    """Extract all headings from markdown content.

    Returns list of dicts with 'level' (int) and 'text' (str).
    """
    headings: list[dict[str, str | int]] = []
    heading_re = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
    for match in heading_re.finditer(content):
        headings.append({
            "level": len(match.group(1)),
            "text": match.group(2).strip(),
        })
    return headings


def summarize_note(content: str, max_lines: int = 5) -> str:
    """Generate a brief summary of a note.

    Takes the first N non-empty, non-heading lines from the body.
    """
    lines: list[str] = []
    for line in content.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        # Skip headings and frontmatter delimiters
        if stripped.startswith("#") or stripped == "---":
            continue
        # Skip very short lines (likely list markers or fragments)
        if len(stripped) < 10:
            continue
        lines.append(stripped)
        if len(lines) >= max_lines:
            break
    return "\n".join(lines)


def note_title_from_path(path: str) -> str:
    """Derive a note title from its file path.

    Strips extension and replaces separators.
    'folder/My Note.md' -> 'My Note'
    """
    import os
    basename = os.path.basename(path)
    name, _ = os.path.splitext(basename)
    return name


def normalize_path(path: str) -> str:
    """Normalize a vault-relative path.

    Strips leading/trailing slashes and normalizes separators.
    """
    import os
    path = path.replace("\\", "/")
    path = path.strip("/")
    # Normalize .. and . components
    parts = []
    for part in path.split("/"):
        if part == "..":
            if parts:
                parts.pop()
        elif part and part != ".":
            parts.append(part)
    return "/".join(parts)
