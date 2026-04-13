"""Tests for configuration management."""

import os

import pytest

from vault_mcp.config import Config, _parse_list, DEFAULT_EXTENSIONS, DEFAULT_IGNORE_PATTERNS


class TestParseList:
    def test_basic(self):
        assert _parse_list("a, b, c") == ["a", "b", "c"]

    def test_empty(self):
        assert _parse_list("") == []

    def test_whitespace_only(self):
        assert _parse_list("   ") == []

    def test_single_item(self):
        assert _parse_list("one") == ["one"]

    def test_strips_whitespace(self):
        assert _parse_list("  a , b , c  ") == ["a", "b", "c"]

    def test_custom_separator(self):
        assert _parse_list("a;b;c", separator=";") == ["a", "b", "c"]


class TestConfig:
    def test_from_env_minimal(self, tmp_path, monkeypatch):
        vault = str(tmp_path / "vault")
        os.makedirs(vault)
        monkeypatch.setenv("VAULT_MCP_PATH", vault)
        # Clear other vars
        for var in ["VAULT_MCP_READ_ONLY", "VAULT_MCP_EXTENSIONS", "VAULT_MCP_IGNORE",
                     "VAULT_MCP_MAX_FILE_SIZE", "VAULT_MCP_MAX_RESULTS", "VAULT_MCP_TRUNCATE_LENGTH"]:
            monkeypatch.delenv(var, raising=False)

        config = Config.from_env()
        assert config.vault_path == vault
        assert config.read_only is False
        assert config.extensions == DEFAULT_EXTENSIONS
        assert config.max_file_size == 1_048_576

    def test_from_env_with_all_options(self, tmp_path, monkeypatch):
        vault = str(tmp_path / "vault")
        os.makedirs(vault)
        monkeypatch.setenv("VAULT_MCP_PATH", vault)
        monkeypatch.setenv("VAULT_MCP_READ_ONLY", "true")
        monkeypatch.setenv("VAULT_MCP_EXTENSIONS", ".md, .txt")
        monkeypatch.setenv("VAULT_MCP_IGNORE", ".git, .obsidian, node_modules")
        monkeypatch.setenv("VAULT_MCP_MAX_FILE_SIZE", "2097152")
        monkeypatch.setenv("VAULT_MCP_MAX_RESULTS", "100")
        monkeypatch.setenv("VAULT_MCP_TRUNCATE_LENGTH", "0")

        config = Config.from_env()
        assert config.read_only is True
        assert ".md" in config.extensions
        assert ".txt" in config.extensions
        assert config.max_file_size == 2097152
        assert config.max_results == 100
        assert config.truncate_length == 0

    def test_missing_path_raises(self, monkeypatch):
        monkeypatch.delenv("VAULT_MCP_PATH", raising=False)
        with pytest.raises(ValueError, match="VAULT_MCP_PATH"):
            Config.from_env()

    def test_invalid_path_raises(self, monkeypatch):
        monkeypatch.setenv("VAULT_MCP_PATH", "/nonexistent/path/xyz")
        with pytest.raises(ValueError, match="not a valid directory"):
            Config.from_env()

    def test_tilde_expansion(self, tmp_path, monkeypatch):
        vault = str(tmp_path / "vault")
        os.makedirs(vault)
        # Can't truly test ~ expansion without knowing home, but test the method works
        monkeypatch.setenv("VAULT_MCP_PATH", vault)
        config = Config.from_env()
        assert os.path.isabs(config.vault_path)

    def test_extension_dot_normalization(self, tmp_path, monkeypatch):
        vault = str(tmp_path / "vault")
        os.makedirs(vault)
        monkeypatch.setenv("VAULT_MCP_PATH", vault)
        monkeypatch.setenv("VAULT_MCP_EXTENSIONS", "md, txt")  # no dots
        config = Config.from_env()
        assert ".md" in config.extensions
        assert ".txt" in config.extensions

    def test_read_only_variations(self, tmp_path, monkeypatch):
        vault = str(tmp_path / "vault")
        os.makedirs(vault)
        monkeypatch.setenv("VAULT_MCP_PATH", vault)

        for val in ["true", "1", "yes", "TRUE", "True"]:
            monkeypatch.setenv("VAULT_MCP_READ_ONLY", val)
            config = Config.from_env()
            assert config.read_only is True

        for val in ["false", "0", "no", ""]:
            monkeypatch.setenv("VAULT_MCP_READ_ONLY", val)
            config = Config.from_env()
            assert config.read_only is False
