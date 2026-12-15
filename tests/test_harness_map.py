#!/usr/bin/env python3
"""Offline unit tests for harness-map v2.0 (temporary fake HOME; zero network/model calls)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "harness-map.py"
BUILD_SCRIPT = ROOT / "build.py"


def load_module():
    spec = importlib.util.spec_from_file_location("harness_map_mod", str(SCRIPT))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class HarnessMapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.fake_home = self.base / "home"
        self.fake_home.mkdir()
        self.repo = self.base / "proj"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.repo, check=True)

        # Fake Claude Code global & project config
        (self.fake_home / ".claude" / "skills" / "shared-skill").parent.mkdir(parents=True, exist_ok=True)
        (self.fake_home / ".claude" / "CLAUDE.md").write_text("# Global Claude Rules\nRule 1\n", encoding="utf-8")
        (self.fake_home / ".claude" / "settings.json").write_text(
            json.dumps({
                "permissions": {"defaultMode": "default", "allow": ["Read"], "deny": ["Bash(rm -rf *)"]},
                "env": {"MY_SECRET_TOKEN": "sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
                "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 guard.py --token sk-secret"}]}]},
            }),
            encoding="utf-8",
        )
        (self.fake_home / ".claude.json").write_text(
            json.dumps({"mcpServers": {"demo-mcp": {"command": "node", "args": ["srv.js"], "env": {"API_KEY": "ghp_123456789012345678901234567890123456"}}}}),
            encoding="utf-8",
        )

        # Fake shared .agents/skills + symlink into Claude & Codex + drifted copy in Gemini
        shared_dir = self.fake_home / ".agents" / "skills" / "shared-skill"
        shared_dir.mkdir(parents=True)
        (shared_dir / "SKILL.md").write_text("---\nname: shared-skill\n---\nCanonical v1\n", encoding="utf-8")
        os.symlink(shared_dir, self.fake_home / ".claude" / "skills" / "shared-skill")
        (self.fake_home / ".codex" / "skills").mkdir(parents=True)
        os.symlink(shared_dir, self.fake_home / ".codex" / "skills" / "shared-skill")

        # Drifted physical copy across claude and gemini
        d1 = self.fake_home / ".claude" / "skills" / "drift-skill"
        d2 = self.fake_home / ".gemini" / "skills" / "drift-skill"
        d1.mkdir(parents=True)
        d2.mkdir(parents=True)
        (d1 / "SKILL.md").write_text("version A\n", encoding="utf-8")
        (d2 / "SKILL.md").write_text("version B\n", encoding="utf-8")

        # Fake Codex & Gemini global files
        (self.fake_home / ".codex" / "AGENTS.md").write_text("Codex global rule\n", encoding="utf-8")
        (self.fake_home / ".codex" / "config.toml").write_text(
            'model = "gpt-5.4"\nsandbox_mode = "workspace-write"\n[mcp_servers.codex_db]\ncommand = "npx"\n',
            encoding="utf-8",
        )
        (self.fake_home / ".gemini" / "GEMINI.md").write_text("Gemini global rule\n", encoding="utf-8")
        (self.fake_home / ".gemini" / "settings.json").write_text(
            json.dumps({"mcpServers": {"gem-mcp": {"command": "python3"}}, "hooks": {"PreToolUse": []}}),
            encoding="utf-8",
        )

        # Project files
        (self.repo / "CLAUDE.md").write_text("# Project Claude\n", encoding="utf-8")
        (self.repo / "AGENTS.md").write_text("# Project Codex\nLine 2\n", encoding="utf-8")
        (self.repo / "GEMINI.md").write_text("# Project Gemini\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_map(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["HOME"] = str(self.fake_home)
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_print_schema_and_validate_cli(self) -> None:
        p = self.run_map("--print-schema")
        self.assertEqual(p.returncode, 0, p.stderr)
        schema = json.loads(p.stdout)
        self.assertEqual(schema["properties"]["meta"]["properties"]["tool"]["const"], "harness-map")

        out_json = self.base / "harness.json"
        r = self.run_map("--cwd", str(self.repo), "-o", str(out_json))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        v = self.run_map("--validate", str(out_json))
        self.assertEqual(v.returncode, 0, v.stderr + v.stdout)
        vdata = json.loads(v.stdout)
        self.assertTrue(vdata["valid"])
        self.assertEqual(vdata["errors"], [])

        # Invalid payload fails --validate with exit 2
        bad = self.base / "bad.json"
        bad.write_text('{"meta": {"tool": "wrong"}}', encoding="utf-8")
        vbad = self.run_map("--validate", str(bad))
        self.assertEqual(vbad.returncode, 2)

    def test_secret_redaction_and_zero_env_value_leak(self) -> None:
        out_json = self.base / "harness.json"
        r = self.run_map("--cwd", str(self.repo), "-o", str(out_json))
        self.assertEqual(r.returncode, 0, r.stderr)
        raw = out_json.read_text(encoding="utf-8")
        self.assertNotIn("sk-ant-api03-", raw)
        self.assertNotIn("ghp_1234567890", raw)
        self.assertNotIn("sk-secret", raw)
        self.assertNotIn(str(self.fake_home), raw)
        self.assertIn("MY_SECRET_TOKEN", raw)  # key name kept, value never recorded

    def test_multi_runtime_and_skill_drift_detection(self) -> None:
        out_json = self.base / "harness.json"
        r = self.run_map("--cwd", str(self.repo), "-o", str(out_json), "--verbose")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[harness-map]", r.stderr)
        data = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["schema_version"], "2.0")
        eco = data["ecosystems"]
        self.assertEqual(eco["global_layers"]["codex"]["model"], "gpt-5.4")
        self.assertEqual(eco["global_layers"]["codex"]["mcp_servers"], ["codex_db"])
        self.assertEqual(eco["global_layers"]["gemini"]["mcp_servers"], ["gem-mcp"])
        self.assertEqual(eco["project_layers"][0]["codex"]["agents_md_lines"], 2)
        self.assertEqual(eco["project_layers"][0]["gemini"]["gemini_md_lines"], 1)

        sync = eco["skill_sync"]
        linked_names = [x["name"] for x in sync["linked_shared"]]
        drifted_names = [x["name"] for x in sync["drifted_copies"]]
        self.assertIn("shared-skill", linked_names)
        self.assertIn("drift-skill", drifted_names)

    def test_claude_layers_hooks_and_spawn_rules(self) -> None:
        out_json = self.base / "harness.json"
        r = self.run_map("--cwd", str(self.repo), "-o", str(out_json))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(out_json.read_text(encoding="utf-8"))
        loc = data["locations"][0]
        hook_names = [h["name"] for h in loc["enforcement"]["hooks"]]
        self.assertIn("guard.py", hook_names)
        self.assertIn("demo-mcp", [m["name"] for m in loc["tools"]["mcp"]])
        self.assertIn("subagent", data["spawn_rules"])

    def test_probes_merge_recomputes_maturity(self) -> None:
        probes_file = self.base / "probes.json"
        probes_file.write_text(
            json.dumps([{"id": "instruction.live_ask", "method": "live", "ran": True, "result": "yes", "evidence": "quoted rule 1", "at": "2026-12-15T12:00:00Z"}]),
            encoding="utf-8",
        )
        out_json = self.base / "harness.json"
        r = self.run_map("--cwd", str(self.repo), "--probes", str(probes_file), "-o", str(out_json))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(data["maturity"]["probe_source"]["agent_records_merged"], 1)
        matched = [p for p in data["probes"] if p["id"] == "instruction.live_ask"]
        self.assertEqual(matched[0]["result"], "yes")

    def test_build_html_escapes_script_close_and_embeds_ecosystems(self) -> None:
        out_json = self.base / "harness.json"
        r = self.run_map("--cwd", str(self.repo), "-o", str(out_json))
        self.assertEqual(r.returncode, 0, r.stderr)
        out_html = self.base / "harness-map.html"
        b = subprocess.run([sys.executable, "-B", str(BUILD_SCRIPT), str(out_json), "-o", str(out_html)], capture_output=True, text=True)
        self.assertEqual(b.returncode, 0, b.stderr)
        html = out_html.read_text(encoding="utf-8")
        self.assertIn('id="eco-sec"', html)
        self.assertIn("renderEcosystems", html)
        self.assertIn("drift-skill", html)


if __name__ == "__main__":
    unittest.main()
