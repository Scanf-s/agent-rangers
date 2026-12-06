# Agent Rangers instructions

**Agent Rangers** orchestrates color-coded coding agents across cloud frontier models, Gemini tiers, and a local `Qwen4-35B-A3B Q4_K_M` Command Center. `workbench/` installs and launches the Rangers, and the separate `qwen4-local` repository serves the local model.

## Repository conventions

- Keep `workbench/` pure Python 3.12 using only the standard library. Do not add third-party package dependencies.
- Keep `examples/local-opencode/opencode.json` and `examples/hybrid-opencode/opencode.json` synchronized with the `llama-server` defaults of `python3 -m qwen4 serve` in the `qwen4-local` repository (port `8080`, model ID `qwen4`, context `16384`).
- Use the `color-role` naming scheme for OpenCode agents (`red-lead`, `blue-coder`, `yellow-coder`, `silver-scout`, `cyan-scout`, `pink-ui`, `green-arch`, `black-review`, `white-final`).
- Keep `.local/` ignored by Git. Never commit downloaded binaries, GGUF shards, or run logs.
- Update `README.md` or `docs/` when changing CLI flags, presets, or Ranger roles.

## Local 16K context discipline (`yellow-coder`, `silver-scout`)

- Read targeted files and line ranges rather than scanning the full repository on every turn.
- Keep diffs small and verify each step with focused tests.
- Preserve unchanged conversation prefixes during a session so `llama-server` can reuse its KV prompt cache.

## Verification commands

- Run unit tests: `python3 -m unittest discover -s tests`
- Preview global OpenCode installation: `python3 -m workbench install-opencode --mode hybrid --dry-run`
