# Changelog

## 1.0.0 (2026-04-13)

### Added
- Initial release
- 12 MCP tools: read_note, list_notes, search, search_by_tag, search_by_frontmatter, get_tags, get_backlinks, get_links, vault_stats, create_note, update_note, update_frontmatter
- Pure-Python BM25 full-text search — no SQLite FTS, no vector DB
- YAML frontmatter parsing and querying
- [[Wikilink]] resolution with 4-level fallback (exact, relative, filename, case-insensitive)
- Backlink tracking across the entire vault
- Inline #tag extraction (skips code blocks)
- Smart content truncation at paragraph boundaries
- Read-only mode support
- Configurable file extensions, ignore patterns, size limits
- Works with any markdown folder: Obsidian, Logseq, LLM wikis, plain directories
- 80+ tests
