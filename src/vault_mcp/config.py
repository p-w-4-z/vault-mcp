"""Configuration management for vault-mcp.

Reads settings from environment variables with VAULT_MCP_ prefix.
Works with any markdown folder — Obsidian, Logseq, LLM wiki, plain dirs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


# Default patterns to ignore when scanning the vault
DEFAULT_IGNORE_PATTERNS: list[str] = [
    ".git",
    ".git/**",
    "node_modules",
    "node_modules/**",
    ".obsidian",
    ".obsidian/**",
    ".trash",
    ".trash/**",
    ".vault-mcp",
    ".vault-mcp/**",
    "__pycache__",
    "__pycache__/**",
    ".venv",
    ".venv/**",
]

# Default file extensions to index
DEFAULT_EXTENSIONS: list[str] = [".md"]

# 1 MB default max file size
DEFAULT_MAX_FILE_SIZE: int = 1_048_576


def _parse_list(value: str, separator: str = ",") -> list[str]:
    """Parse a comma-separated string into a list of stripped items."""
    if not value.strip():
        return []
    return [item.strip() for item in value.split(separator) if item.strip()]


@dataclass
class Config:
    """Server configuration loaded from environment variables."""

    vault_path: str
    read_only: bool
    extensions: list[str]
    ignore_patterns: list[str]
    max_file_size: int
    max_results: int
    truncate_length: int

    @classmethod
    def from_env(cls) -> Config:
        """Load configuration from environment variables.

        Required:
            VAULT_MCP_PATH: Path to the markdown vault directory

        Optional:
            VAULT_MCP_READ_ONLY: Set to 'true' for read-only mode (default: false)
            VAULT_MCP_EXTENSIONS: Comma-separated file extensions (default: .md)
            VAULT_MCP_IGNORE: Comma-separated ignore patterns (default: .git,.obsidian,node_modules)
            VAULT_MCP_MAX_FILE_SIZE: Max file size in bytes (default: 1048576)
            VAULT_MCP_MAX_RESULTS: Max search results (default: 50)
            VAULT_MCP_TRUNCATE_LENGTH: Max chars to return per note (default: 50000, 0=unlimited)
        """
        vault_path = os.environ.get("VAULT_MCP_PATH", "")
        if not vault_path:
            raise ValueError(
                "VAULT_MCP_PATH environment variable is required. "
                "Set it to the path of your markdown vault directory."
            )

        vault_path = os.path.expanduser(vault_path)
        vault_path = os.path.abspath(vault_path)

        if not os.path.isdir(vault_path):
            raise ValueError(
                f"VAULT_MCP_PATH '{vault_path}' is not a valid directory."
            )

        read_only = os.environ.get("VAULT_MCP_READ_ONLY", "false").lower() in (
            "true", "1", "yes",
        )

        extensions_str = os.environ.get("VAULT_MCP_EXTENSIONS", "")
        extensions = _parse_list(extensions_str) if extensions_str.strip() else DEFAULT_EXTENSIONS
        # Ensure extensions start with a dot
        extensions = [
            ext if ext.startswith(".") else f".{ext}"
            for ext in extensions
        ]

        ignore_str = os.environ.get("VAULT_MCP_IGNORE", "")
        ignore_patterns = (
            _parse_list(ignore_str) if ignore_str.strip() else DEFAULT_IGNORE_PATTERNS
        )

        max_file_size = int(os.environ.get("VAULT_MCP_MAX_FILE_SIZE", str(DEFAULT_MAX_FILE_SIZE)))
        max_results = int(os.environ.get("VAULT_MCP_MAX_RESULTS", "50"))
        truncate_length = int(os.environ.get("VAULT_MCP_TRUNCATE_LENGTH", "50000"))

        return cls(
            vault_path=vault_path,
            read_only=read_only,
            extensions=extensions,
            ignore_patterns=ignore_patterns,
            max_file_size=max_file_size,
            max_results=max_results,
            truncate_length=truncate_length,
        )
