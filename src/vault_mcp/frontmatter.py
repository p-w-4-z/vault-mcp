"""YAML frontmatter parser for markdown files.

Handles parsing and serializing YAML frontmatter blocks delimited by ---.
Zero external dependencies — uses only the stdlib yaml module.
"""

from __future__ import annotations

import re
from typing import Any

# Match YAML frontmatter: starts with ---, ends with ---, content between
_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\r?\n(.*?)^---[ \t]*\r?\n",
    re.MULTILINE | re.DOTALL,
)


def _safe_yaml_load(text: str) -> dict[str, Any]:
    """Load YAML safely, returning empty dict on failure."""
    try:
        # Use stdlib yaml if available (it's in stdlib)
        import yaml
        result = yaml.safe_load(text)
        if isinstance(result, dict):
            return result
        return {}
    except Exception:
        return {}


def _yaml_dump(data: dict[str, Any]) -> str:
    """Dump dict to YAML string."""
    import yaml
    return yaml.dump(
        data,
        default_flow_style=False,
        allow_unicode=True,
        sort_keys=False,
    ).rstrip("\n")


def parse_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter from markdown content.

    Returns:
        Tuple of (frontmatter_dict, body_content).
        If no frontmatter is found, returns ({}, full_content).
    """
    match = _FRONTMATTER_RE.match(content)
    if not match:
        return {}, content

    yaml_text = match.group(1)
    body = content[match.end():]
    metadata = _safe_yaml_load(yaml_text)
    return metadata, body


def has_frontmatter(content: str) -> bool:
    """Check if content has YAML frontmatter."""
    return _FRONTMATTER_RE.match(content) is not None


def set_frontmatter(content: str, metadata: dict[str, Any]) -> str:
    """Set or replace YAML frontmatter in markdown content.

    If content already has frontmatter, replaces it.
    If not, prepends new frontmatter.
    """
    _, body = parse_frontmatter(content)
    yaml_str = _yaml_dump(metadata)
    return f"---\n{yaml_str}\n---\n{body}"


def update_frontmatter(content: str, updates: dict[str, Any]) -> str:
    """Merge updates into existing frontmatter.

    Existing keys are overwritten. New keys are added.
    Keys with None values are removed.
    """
    existing, body = parse_frontmatter(content)
    for key, value in updates.items():
        if value is None and key in existing:
            del existing[key]
        elif value is not None:
            existing[key] = value
    yaml_str = _yaml_dump(existing)
    return f"---\n{yaml_str}\n---\n{body}"


def extract_tags_from_frontmatter(metadata: dict[str, Any]) -> list[str]:
    """Extract tags from frontmatter metadata.

    Supports common tag formats:
    - tags: [tag1, tag2]
    - tags: tag1, tag2
    - tags: tag1
    - tag: tag1
    """
    tags: list[str] = []
    for key in ("tags", "tag"):
        value = metadata.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            tags.extend(str(t).strip() for t in value if t)
        elif isinstance(value, str):
            # Could be comma-separated or single
            if "," in value:
                tags.extend(t.strip() for t in value.split(",") if t.strip())
            else:
                tags.append(value.strip())
    return tags
