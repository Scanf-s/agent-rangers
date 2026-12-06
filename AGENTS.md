# Agent instructions

This repository runs a local `Qwen4-35B-A3B Q4_K_M` model with `llama.cpp` and connects it to local coding agents (OpenCode and Orca).

## Repository conventions

- Keep `workbench/` pure Python 3.12 using only the standard library. Do not add third-party package dependencies.
- Keep `opencode.json` synchronized with the `llama-server` defaults in `workbench/server.py` (port `8080`, model ID `qwen4`, context `16384`).
- Keep `.local/` ignored by Git. Never commit downloaded binaries, GGUF shards, or run logs.
- Update `README.md` or `docs/` when changing CLI flags, presets, or agent roles.

## Local 16K context discipline

- Read targeted files and line ranges rather than scanning the full repository on every turn.
- Keep diffs small and verify each step with focused tests.
- Preserve unchanged conversation prefixes during a session so `llama-server` can reuse its KV prompt cache.

## Verification commands

- Run unit tests: `python3 -m unittest discover -s tests`
- Measure serving speed, VRAM, and tool calling against a running server: `python3 -m workbench bench`
- Verify long-context recall against a running server: `python3 -m workbench context-check`
