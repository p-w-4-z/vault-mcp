"""Pytest fixtures for vault-mcp tests.

Provides temporary vault directories with sample markdown files.
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from vault_mcp.config import Config
from vault_mcp.vault import Vault


def _write_note(vault_dir: str, rel_path: str, content: str) -> str:
    """Write a note to the vault directory."""
    abs_path = os.path.join(vault_dir, rel_path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "w", encoding="utf-8") as f:
        f.write(content)
    return abs_path


@pytest.fixture
def vault_dir(tmp_path) -> str:
    """Create a temporary vault with sample notes."""
    vault = str(tmp_path / "vault")
    os.makedirs(vault)

    # Root-level notes
    _write_note(vault, "index.md", """---
title: Index
tags: [meta]
created: 2026-01-01
---
# Index

Welcome to the vault.

- [[Projects]]
- [[Daily Notes]]
- [[Research]]
""")

    _write_note(vault, "Projects.md", """---
title: Projects
tags: [meta, projects]
status: active
---
# Projects

## Active
- [[vault-mcp]] — MCP server for markdown vaults
- [[inbox-mcp]] — Email MCP server

## Archived
- Old project one
""")

    _write_note(vault, "Research.md", """---
title: Research Notes
tags: [research]
status: active
---
# Research

Various research topics.

See also: [[AI Research]] and [[Security Research]]
""")

    # Subfolder notes
    _write_note(vault, "projects/vault-mcp.md", """---
title: vault-mcp
tags: [projects, mcp, python]
status: in-progress
priority: high
---
# vault-mcp

A generic markdown vault MCP server.

## Features
- Full-text search with BM25
- Frontmatter queries
- Wikilink resolution
- Tag search

See [[Projects]] for overview.
Links to [[inbox-mcp]] as a sister project.
""")

    _write_note(vault, "projects/inbox-mcp.md", """---
title: inbox-mcp
tags: [projects, mcp, python]
status: released
priority: medium
---
# inbox-mcp

Email MCP server. Already released.
See [[Projects]] for context.
""")

    _write_note(vault, "daily/2026-04-13.md", """---
title: April 13, 2026
tags: [daily, journal]
date: 2026-04-13
---
# April 13, 2026

Today I worked on vault-mcp. Made great progress.

## Tasks
- [x] Design architecture
- [x] Write search engine
- [ ] Write tests

#todo #vault-mcp
""")

    _write_note(vault, "daily/2026-04-12.md", """---
title: April 12, 2026
tags: [daily, journal]
date: 2026-04-12
---
# April 12, 2026

Planning day. Decided to build vault-mcp.

#planning
""")

    _write_note(vault, "research/ai-research.md", """---
title: AI Research
tags: [research, ai]
status: ongoing
---
# AI Research

LLM knowledge bases and the Karpathy wiki pattern.

See [[Research]] for the main page.

The #ai field is moving fast.
""")

    _write_note(vault, "research/security-research.md", """---
title: Security Research
tags: [research, security, ciso]
status: ongoing
---
# Security Research

DORA compliance, NIS2, threat intelligence.

Related: [[Research]], [[AI Research]]

#security #compliance
""")

    # A note without frontmatter
    _write_note(vault, "scratch.md", """# Scratch Pad

Just some random thoughts.

No frontmatter here. Just plain markdown.

Some #inline-tag content.
""")

    # A note with code blocks (to test tag extraction skipping)
    _write_note(vault, "code-example.md", """---
title: Code Example
tags: [code]
---
# Code Example

Here is some code:

```python
# This is not a tag
x = 42
```

But this is a real #code-tag outside a block.

And `#not-a-tag` inside inline code should be skipped.
""")

    # Nested folder
    _write_note(vault, "deep/nested/note.md", """---
title: Deep Nested Note
tags: [nested]
---
# Deep Note

This is deeply nested. Links to [[index]].
""")

    # Create an .obsidian folder (should be ignored)
    os.makedirs(os.path.join(vault, ".obsidian"), exist_ok=True)
    _write_note(vault, ".obsidian/config.json", '{"theme": "dark"}')

    # Create a non-md file (should be ignored by default)
    _write_note(vault, "image.png", "not a real image")

    return vault


@pytest.fixture
def config(vault_dir: str) -> Config:
    """Create a Config pointing at the test vault."""
    return Config(
        vault_path=vault_dir,
        read_only=False,
        extensions=[".md"],
        ignore_patterns=[".git", ".git/**", ".obsidian", ".obsidian/**", "__pycache__", "__pycache__/**"],
        max_file_size=1_048_576,
        max_results=50,
        truncate_length=50000,
    )


@pytest.fixture
def ro_config(vault_dir: str) -> Config:
    """Create a read-only Config."""
    return Config(
        vault_path=vault_dir,
        read_only=True,
        extensions=[".md"],
        ignore_patterns=[".git", ".git/**", ".obsidian", ".obsidian/**", "__pycache__", "__pycache__/**"],
        max_file_size=1_048_576,
        max_results=50,
        truncate_length=50000,
    )


@pytest.fixture
def vault(config: Config) -> Vault:
    """Create a Vault instance for testing."""
    return Vault(config)


@pytest.fixture
def ro_vault(ro_config: Config) -> Vault:
    """Create a read-only Vault instance."""
    return Vault(ro_config)
