#!/usr/bin/env python3
"""Lint AI-agent Markdown instruction files and project docs using stdlib only."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence
from urllib.parse import unquote, urlparse

DEFAULT_MAX_BYTES = 24000
DEFAULT_DOC_MAX_BYTES = 35000
DEFAULT_IGNORES = (
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
)
INSTRUCTION_FILES = frozenset({"agents.md", "claude.md", "gemini.md", "readme.md"})
ORPHAN_EXEMPT_ROOT = frozenset(
    {
        "readme.md",
        "license",
        "license.md",
        "changelog.md",
        "contributing.md",
        "agents.md",
        "claude.md",
        "gemini.md",
    }
)
EXTERNAL_SCHEMES = frozenset(
    {"http", "https", "mailto", "tel", "data", "javascript", "ftp"}
)
FENCE_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


@dataclass(frozen=True)
class Finding:
    severity: str
    rule: str
    path: str
    message: str
    line: int | None = None


def _is_ignored(rel_path: Path, patterns: Sequence[str]) -> bool:
    rel_posix = rel_path.as_posix()
    name = rel_path.name
    return any(
        fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_posix, pat)
        for pat in patterns
    )


def _collect_markdown_files(root: Path, ignores: Sequence[str]) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur_dir = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not _is_ignored((cur_dir / d).relative_to(root), ignores)
        )
        for fname in sorted(filenames):
            if not fname.lower().endswith(".md"):
                continue
            full = cur_dir / fname
            rel = full.relative_to(root)
            if _is_ignored(rel, ignores):
                continue
            try:
                resolved = full.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue
            files.append(full)
    return files


def _strip_fenced_blocks(text: str) -> list[str]:
    lines_out: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if fence_char is None:
            if m:
                marker = m.group(1)
                fence_char, fence_len = marker[0], len(marker)
                lines_out.append("")
            else:
                lines_out.append(line)
        else:
            if m:
                marker = m.group(1)
                if marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char, fence_len = None, 0
            lines_out.append("")
    return lines_out


def _parse_link_target(raw: str) -> str:
    s = raw.strip()
    if s.startswith("<") and ">" in s:
        return s[1 : s.index(">")].strip()
    return s.split()[0] if s else ""


def _normalize_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in normalized.splitlines()).strip()


def _resolve_local_target(
    target: str, source: Path, root: Path
) -> tuple[Path | None, str | None]:
    """Return (resolved_path_or_none, kind) where kind is 'file', 'relative', or None."""
    if not target or target.startswith("#"):
        return None, None

    parsed = urlparse(target)
    scheme = parsed.scheme.lower()
    if scheme in EXTERNAL_SCHEMES:
        return None, None
    if scheme == "file":
        if parsed.netloc not in ("", "localhost"):
            return None, None
        local_path = unquote(parsed.path)
        return (Path(local_path), "file") if local_path else (None, None)
    if scheme and len(scheme) > 1:
        # Unknown non-local URI scheme (e.g., custom app links).
        return None, None

    rel_part = unquote(parsed.path)
    if not rel_part:
        return None, None
    if rel_part.startswith("/"):
        return root / rel_part.lstrip("/"), "relative"
    return source.parent / rel_part, "relative"


def lint_directory(
    root_dir: Path,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    doc_max_bytes: int = DEFAULT_DOC_MAX_BYTES,
    ignores: Sequence[str] = (),
    check_orphans: bool = False,
    check_dupes: bool = False,
) -> tuple[dict[str, int], list[Finding]]:
    root = root_dir.resolve()
    ignore_patterns = (*DEFAULT_IGNORES, *ignores)
    md_files = _collect_markdown_files(root, ignore_patterns)
    resolved_set = {p.resolve() for p in md_files}
    inbound_links: set[Path] = set()
    dupes_map: dict[str, list[str]] = defaultdict(list)
    findings: list[Finding] = []
    links_checked = 0

    for md_path in md_files:
        rel_str = md_path.relative_to(root).as_posix()
        size = md_path.stat().st_size
        limit = max_bytes if md_path.name.lower() in INSTRUCTION_FILES else doc_max_bytes
        if size > limit:
            findings.append(
                Finding(
                    severity="error",
                    rule="max-bytes",
                    path=rel_str,
                    message=f"File size {size} bytes exceeds limit of {limit} bytes.",
                )
            )

        text = md_path.read_text(encoding="utf-8", errors="replace")
        if check_dupes:
            normalized = _normalize_text(text)
            if normalized:
                digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
                dupes_map[digest].append(rel_str)

        source_resolved = md_path.resolve()
        for lineno, line in enumerate(_strip_fenced_blocks(text), start=1):
            cleaned = INLINE_CODE_RE.sub("", line)
            for match in LINK_RE.finditer(cleaned):
                raw_target = _parse_link_target(match.group(1))
                candidate, kind = _resolve_local_target(raw_target, md_path, root)
                if candidate is None or kind is None:
                    continue
                links_checked += 1
                try:
                    exists = candidate.exists()
                except OSError:
                    exists = False
                if not exists:
                    findings.append(
                        Finding(
                            severity="error",
                            rule="broken-link",
                            path=rel_str,
                            line=lineno,
                            message=f"Broken {kind} link: {raw_target}",
                        )
                    )
                    continue
                try:
                    target_resolved = candidate.resolve(strict=True)
                except OSError:
                    continue
                if target_resolved in resolved_set and target_resolved != source_resolved:
                    inbound_links.add(target_resolved)

    if check_orphans:
        for md_path in md_files:
            rel = md_path.relative_to(root)
            if len(rel.parts) == 1 and rel.name.lower() in ORPHAN_EXEMPT_ROOT:
                continue
            if md_path.resolve() not in inbound_links:
                findings.append(
                    Finding(
                        severity="warning",
                        rule="orphan-doc",
                        path=rel.as_posix(),
                        message="No inbound links from other Markdown files.",
                    )
                )

    if check_dupes:
        for paths in dupes_map.values():
            if len(paths) < 2:
                continue
            canonical = paths[0]
            for dup_path in paths[1:]:
                findings.append(
                    Finding(
                        severity="warning",
                        rule="duplicate-doc",
                        path=dup_path,
                        message=f"Duplicate normalized content matches {canonical}.",
                    )
                )

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    summary = {
        "files_scanned": len(md_files),
        "links_checked": links_checked,
        "errors": errors,
        "warnings": warnings,
    }
    return summary, findings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-md-lint",
        description="Check AI-agent Markdown instructions and project docs for bloat, broken links, orphans, and duplicates.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=".",
        help="Target directory to scan (default: .)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help=f"Max bytes for instruction files (AGENTS.md, CLAUDE.md, GEMINI.md, README.md; default: {DEFAULT_MAX_BYTES})",
    )
    parser.add_argument(
        "--doc-max-bytes",
        type=int,
        default=DEFAULT_DOC_MAX_BYTES,
        help=f"Max bytes for other Markdown docs (default: {DEFAULT_DOC_MAX_BYTES})",
    )
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        help="Repeatable directory name or glob pattern to ignore.",
    )
    parser.add_argument(
        "--check-orphans",
        action="store_true",
        help="Warn on Markdown files with zero inbound links.",
    )
    parser.add_argument(
        "--check-dupes",
        action="store_true",
        help="Warn on identical normalized Markdown files (SHA-256).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 on warnings as well as errors.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    target = Path(args.target)
    if not target.exists() or not target.is_dir():
        print(f"error: target directory not found: {args.target}", file=sys.stderr)
        return 1

    summary, findings = lint_directory(
        target,
        max_bytes=args.max_bytes,
        doc_max_bytes=args.doc_max_bytes,
        ignores=args.ignore,
        check_orphans=args.check_orphans,
        check_dupes=args.check_dupes,
    )

    if args.json:
        payload = {
            "root": str(target.resolve()),
            "summary": summary,
            "findings": [asdict(f) for f in findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(
            "agent-md-lint: "
            f"{summary['files_scanned']} files scanned, "
            f"{summary['links_checked']} links checked, "
            f"{summary['errors']} errors, "
            f"{summary['warnings']} warnings"
        )
        for finding in findings:
            loc = f"{finding.path}:{finding.line}" if finding.line else finding.path
            print(f"{finding.severity.upper()} [{finding.rule}] {loc} - {finding.message}")

    if summary["errors"] > 0:
        return 1
    if args.strict and summary["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
