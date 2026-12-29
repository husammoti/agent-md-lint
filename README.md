# agent-md-lint

Tiny, zero-dependency Python CLI to keep AI-agent Markdown instruction files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `README.md`) and project docs lean, linked, and consistent.

Inspired by practical instruction-file hygiene and Karpathy's `llm-wiki` lint pass.

## Why

Agent context files silently bloat, accumulate broken links after refactors, leave orphaned docs behind, and duplicate guidance across folders. `agent-md-lint` catches those issues in milliseconds using only the Python 3.10+ standard library.

## What It Checks

- **Size limits** (error): flags instruction files over `--max-bytes` (default `24000`) and other `.md` docs over `--doc-max-bytes` (default `35000`).
- **Broken links** (error): validates local relative links and `file:///` links, ignoring external URLs (`http://`, `https://`, `mailto:`, etc.), `#anchors`, inline code, and fenced code blocks.
- **Orphan docs** (`--check-orphans`, warning): flags `.md` files with zero inbound links from other `.md` files (exempts top-level `README.md`, `LICENSE`, `CHANGELOG.md`, `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`).
- **Duplicate docs** (`--check-dupes`, warning): detects identical normalized Markdown content via SHA-256.
- **Safe traversal**: skips default noise folders (`.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `dist`, `build`), custom `--ignore` patterns, and symlinks escaping the target root.

## Install

```bash
pip install .
```

Or run the single file directly with no installation:

```bash
python3 agent_md_lint.py .
```

## Usage

```bash
# Default checks (size limits + broken links)
agent-md-lint .

# Full hygiene pass, strict CI exit on warnings
agent-md-lint . --check-orphans --check-dupes --strict

# Custom byte limits and extra ignores
agent-md-lint . --max-bytes 16000 --doc-max-bytes 30000 --ignore archive --ignore "*.draft.md"

# Machine-readable JSON output
agent-md-lint . --check-orphans --check-dupes --json
```

Exit codes: `0` on pass, `1` if errors are found (or warnings under `--strict`).

## GitHub Actions

```yaml
name: lint-docs
on: [push, pull_request]
jobs:
  agent-md-lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install .
      - run: agent-md-lint . --check-orphans --check-dupes --strict
```

## Tests

```bash
python3 -m unittest -v
```

## License

MIT — Copyright (c) 2026 husammoti.
