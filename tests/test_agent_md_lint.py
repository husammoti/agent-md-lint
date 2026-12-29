"""Unit tests for agent_md_lint (stdlib unittest only)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import agent_md_lint


class AgentMdLintTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write(self, rel_path: str, content: str) -> Path:
        path = self.root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _run_cli(self, *args: str) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = agent_md_lint.main([str(self.root), *args])
        return code, buf.getvalue()

    def test_oversized_instruction_file(self) -> None:
        self._write("CLAUDE.md", "x" * 200)
        self._write("docs/notes.md", "y" * 200)
        code, out = self._run_cli("--max-bytes", "100", "--doc-max-bytes", "300")
        self.assertEqual(code, 1)
        self.assertIn("ERROR [max-bytes] CLAUDE.md", out)
        self.assertNotIn("docs/notes.md", out)

    def test_broken_relative_and_file_links(self) -> None:
        good = self._write("docs/ok.md", "# OK\n")
        self._write(
            "README.md",
            "\n".join(
                [
                    "[ok](docs/ok.md#ok)",
                    "[ext](https://example.com)",
                    "[mail](mailto:test@example.com)",
                    "[anchor](#intro)",
                    "[missing-rel](./nope.md)",
                    f"[good-file]({good.as_uri()})",
                    f"[bad-file]({(self.root / 'missing.md').as_uri()})",
                ]
            ),
        )
        code, out = self._run_cli()
        self.assertEqual(code, 1)
        self.assertIn("README.md:5", out)
        self.assertIn("README.md:7", out)
        self.assertNotIn("docs/ok.md", out)
        self.assertNotIn("example.com", out)
        self.assertIn("2 errors", out)

    def test_ignores_links_in_fenced_and_inline_code(self) -> None:
        self._write(
            "README.md",
            "\n".join(
                [
                    "# Guide",
                    "```markdown",
                    "[fake](./does-not-exist.md)",
                    "```",
                    "~~~md",
                    "[tilde-fake](./also-missing.md)",
                    "~~~",
                    "Inline `[inline-fake](./nope.md)` is ignored.",
                ]
            ),
        )
        code, out = self._run_cli()
        self.assertEqual(code, 0)
        self.assertIn("0 links checked, 0 errors, 0 warnings", out)

    def test_orphan_detection_and_strict_exit(self) -> None:
        self._write("README.md", "[linked](docs/linked.md)\n")
        self._write("AGENTS.md", "# Agents\n")
        self._write("docs/linked.md", "# Linked\n")
        self._write("docs/orphan.md", "# Orphan\n")

        code, out = self._run_cli("--check-orphans")
        self.assertEqual(code, 0)
        self.assertIn("WARNING [orphan-doc] docs/orphan.md", out)
        self.assertNotIn("README.md -", out)
        self.assertNotIn("AGENTS.md", out)
        self.assertNotIn("docs/linked.md", out)

        strict_code, _ = self._run_cli("--check-orphans", "--strict")
        self.assertEqual(strict_code, 1)

    def test_duplicate_detection_normalized_sha256(self) -> None:
        self._write("README.md", "[a](docs/a.md) [b](docs/b.md)\n")
        self._write("docs/a.md", "# Same Title  \r\n\r\nBody line.\r\n")
        self._write("docs/b.md", "# Same Title\n\nBody line.\n")
        code, out = self._run_cli("--check-dupes")
        self.assertEqual(code, 0)
        self.assertIn("WARNING [duplicate-doc] docs/b.md", out)
        self.assertIn("matches docs/a.md", out)

    def test_json_output_schema(self) -> None:
        self._write("README.md", "[broken](./missing.md)\n")
        code, out = self._run_cli("--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["summary"]["files_scanned"], 1)
        self.assertEqual(data["summary"]["links_checked"], 1)
        self.assertEqual(data["summary"]["errors"], 1)
        self.assertEqual(data["summary"]["warnings"], 0)
        self.assertEqual(data["findings"][0]["rule"], "broken-link")
        self.assertEqual(data["findings"][0]["line"], 1)

    def test_skips_escaping_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = Path(outside_dir) / "secret.md"
            outside.write_text("[bad](./missing.md)\n", encoding="utf-8")
            link = self.root / "escape.md"
            link.symlink_to(outside)
            self._write("README.md", "# Clean\n")

            code, out = self._run_cli("--json")
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["summary"]["files_scanned"], 1)
            self.assertEqual(data["summary"]["errors"], 0)


if __name__ == "__main__":
    unittest.main()
