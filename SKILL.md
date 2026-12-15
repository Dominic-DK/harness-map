---
name: harness-map
description: >
  Read-only multi-runtime harness assembly mapper and maturity auditor for Claude Code, Codex, Gemini CLI, and shared .agents skills.
  Inspects instruction files, auto-memory, MCP servers, hooks, permissions, spawn inheritance rules, and cross-CLI skill symlink/drift status without ever recording secret values or file bodies, then builds a self-contained interactive HTML map.
  Use when the user asks to map their agent harness, inspect CLAUDE.md/AGENTS.md/GEMINI.md inheritance, check cross-CLI skill drift, or audit Claude Code harness maturity ("harness-map", "하네스 지도", "하네스 조립도", "스킬 드리프트 점검").
---

# harness-map (v2.0)

`harness-map` reads your local agent harness configuration (read-only, zero secrets recorded) and emits a schema-validated `harness.json` plus a single-file interactive `harness-map.html`.

## Quick Run

```bash
# 1. Extract harness assembly & multi-runtime skill sync to JSON (auto-validates v2.0 schema)
python3 harness-map.py --cwd "$PWD" -o harness.json

# 2. Optional: print output JSON Schema or validate an existing file
python3 harness-map.py --print-schema
python3 harness-map.py --validate harness.json

# 3. Optional: inspect agent-run maturity probes and merge probes.json
python3 harness-map.py --probe-plan
python3 harness-map.py --cwd "$PWD" --probes harness-map-output/probes.json -o harness.json

# 4. Build standalone HTML map
python3 build.py harness.json -o harness-map.html
```

## Safety & Privacy Invariants
- Never run as `root` (`sudo`) — the script refuses execution to avoid reading the wrong home directory.
- Never records env values, API keys, MCP command arguments/headers, hook arguments, or instruction file contents.
- Every output JSON is checked against `validate_harness_payload` and `_SECRET_RE` before writing.
