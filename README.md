# vault-mcp

Generic markdown vault MCP server for AI assistants. Connect any markdown folder — Obsidian, Logseq, LLM wikis, or plain directories — to Claude Desktop, Cursor, VS Code, or any MCP client.

## Features

- **19 vault tools**: Read, search, write, move, delete notes. Full note lifecycle management.
- **FTS5 full-text search with BM25 ranking**: Zero dependencies beyond `mcp` and `pyyaml`. Uses stdlib `sqlite3`, with pure-Python fallback.
- **Wikilink resolution**: Resolve `[[links]]` and discover backlinks across the vault.
- **Frontmatter queries**: Search and filter by YAML fields. Supports complex metadata workflows.
- **Tag search**: Find notes by tags (both frontmatter and inline `#tags`). Nested tag support.
- **Git integration**: Log, diff, blame, history, commit. Understand how notes evolved.
- **Provider-agnostic**: Works with any markdown folder. No vendor lock-in.
- **350+ tests**: Comprehensive test suite with high coverage.
- **Read-only mode**: Optional safety mode disables all write operations.

## Quick Start

```bash
pip install vault-mcp
```

## Configuration

Set the vault path environment variable:

```bash
export VAULT_MCP_PATH="/path/to/your/vault"
```

### All Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `VAULT_MCP_PATH` | Yes | — | Path to markdown vault directory |
| `VAULT_MCP_READ_ONLY` | No | false | Set to `true` to disable write operations |

## Client Configuration

### Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "vault": {
      "command": "vault-mcp",
      "env": {
        "VAULT_MCP_PATH": "/path/to/your/vault"
      }
    }
  }
}
```

### Claude Code

```bash
claude mcp add -e VAULT_MCP_PATH=/path/to/vault vault vault-mcp
```

### Cursor / VS Code

Add to `.cursor/mcp.json` or `.vscode/mcp.json`:

```json
{
  "mcpServers": {
    "vault": {
      "command": "vault-mcp",
      "env": {
        "VAULT_MCP_PATH": "/path/to/your/vault"
      }
    }
  }
}
```

### Running Directly

```bash
# As entry point
vault-mcp

# As module
python -m vault_mcp
```

## Tools

### Reading & Searching

| Tool | Description | Read-only? |
|------|-------------|-----------|
| `read_note` | Read a note with parsed frontmatter, headings, links, and tags | Yes |
| `list_notes` | List notes in a folder with metadata, sortable and paginated | Yes |
| `search` | Full-text search with BM25 relevance scoring | Yes |
| `search_fts` | FTS5 full-text search with advanced query syntax | Yes |
| `search_by_tag` | Find notes by tag (frontmatter or inline). Nested tags supported. | Yes |
| `search_by_frontmatter` | Query notes by YAML field and value | Yes |
| `get_tags` | List all tags in vault with note counts | Yes |
| `get_links` | Get all `[[wikilinks]]` from a note, with resolution status | Yes |
| `get_backlinks` | Find all notes linking TO a given note | Yes |
| `vault_stats` | Vault statistics: note count, word count, tag count, size, top tags | Yes |

### Writing & Management

| Tool | Description | Write? |
|------|-------------|--------|
| `create_note` | Create a new note with optional YAML frontmatter | Yes |
| `update_note` | Update note content (replace, append, or prepend) | Yes |
| `update_frontmatter` | Update YAML frontmatter without touching body | Yes |
| `delete_note` | Delete a note. Empty parent directories cleaned up. | Yes |
| `move_note` | Move or rename a note. Updates all `[[wikilinks]]` automatically. | Yes |
| `rebuild_index` | Force rebuild of FTS5 search index | Yes |

### Git Integration

| Tool | Description | Write? |
|------|-------------|--------|
| `git_log_tool` | Show commit history for vault or a file | No |
| `git_diff_tool` | Show uncommitted changes with unified diff | No |
| `git_blame_tool` | Line-by-line git blame for a file | No |
| `git_history_tool` | Show version history for a file with diffs | No |
| `git_commit_tool` | Commit changes to the vault repository | Yes |

Write tools are disabled when `VAULT_MCP_READ_ONLY=true`.

## Multiple Vaults

Run multiple instances with different names and paths:

```json
{
  "mcpServers": {
    "work-vault": {
      "command": "vault-mcp",
      "env": {
        "VAULT_MCP_PATH": "/home/user/work-notes"
      }
    },
    "personal-vault": {
      "command": "vault-mcp",
      "env": {
        "VAULT_MCP_PATH": "/home/user/personal-notes"
      }
    }
  }
}
```

## Search Capabilities

### Basic Search

Simple keyword search across note titles and content:

```
vault search "python async"
```

Returns notes ranked by BM25 relevance with snippets showing matches.

### Advanced FTS5 Search

For large vaults, use FTS5 with advanced syntax:

```
vault search_fts "exact phrase"
vault search_fts "python AND NOT deprecated"
vault search_fts "title:architecture"
vault search_fts "prefix*"
```

Supports:
- Exact phrases: `"exact phrase"`
- Boolean operators: `AND`, `OR`, `NOT`
- Field search: `field:value` (path, title, content, tags)
- Prefix matching: `word*`

## License

Dual-licensed:

- **AGPL-3.0** — free for open-source use (see [LICENSE](LICENSE))
- **Commercial** — for proprietary use (see [LICENSE-COMMERCIAL](LICENSE-COMMERCIAL))

If your project is open-source, you can use vault-mcp under AGPL-3.0 at no cost. For proprietary/closed-source use, contact hello@breact.com for a commercial license.

<!-- mcp-name: io.github.p-w-4-z/vault-mcp -->
