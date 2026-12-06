# Agent Rangers Setup (OpenCode and Orca)

This guide covers how to run **Agent Rangers** with **OpenCode** and **Orca Desktop**, backed by the local `Qwen4-35B-A3B` Command Center from the separate `qwen4-local` repository on an 8 GiB consumer GPU.

1. **Local-only mode:** Runs with zero cloud API keys using the config and the local squad (`yellow-coder` and `silver-scout`) in [`examples/local-opencode/`](../examples/local-opencode/).
2. **Hybrid orchestration (full Ranger squad):** Adds cloud frontier leaders, Gemini tier specialists, and GPT review gates via ready-to-adapt templates in [`examples/hybrid-opencode/`](../examples/hybrid-opencode/).

The Agent Rangers repository root has no OpenCode project config, so the global install decides which squad runs there.

## 1. Start the local Command Center (`qwen4 serve`)

Run the commands in this section from the root of the separate `qwen4-local` repository. Start `llama-server` with a profile that fits your VRAM budget. For the fastest single-server profile on an RTX 3060 Ti (8 GiB VRAM), use the 512-token batch with optional MTP:

```sh
python3 -m qwen4 setup --mtp
LLAMA_ARG_CACHE_RAM=512 LLAMA_ARG_CTX_CHECKPOINTS=2 \
  python3 -m qwen4 serve --context 16384 --gpu-layers all --cpu-expert-layers 36 \
  --batch-size 512 --microbatch-size 256 --mtp
```

If you share the GPU with other desktop applications, use the balanced preset without MTP:

```sh
python3 -m qwen4 serve --gpu-layers all --cpu-expert-layers 36
```

`qwen4 serve` passes `--jinja` to `llama-server` so OpenAI-style `tools` schemas translate to Qwen4's native tool-calling template. Before starting an agent session, verify throughput, VRAM headroom, and tool calling in one command:

```sh
python3 -m qwen4 bench
```

## 2. Mode 1: Local-only mode

[`examples/local-opencode/opencode.json`](../examples/local-opencode/opencode.json) connects `local-llama/qwen4` to `http://127.0.0.1:8080/v1` via `@ai-sdk/openai-compatible` and selects `yellow-coder` as the default primary Ranger.

```mermaid
flowchart LR
    W["Command Center: qwen4 serve (127.0.0.1:8080/v1, --jinja)"]
    OC["OpenCode CLI / TUI (opencode.json + AGENTS.md)"]
    Y["yellow-coder: scoped edits and unit tests"]
    S["silver-scout: read-only exploration and review"]
    ORCA["Orca Desktop: Git worktrees"]

    W --> OC
    OC --> Y
    OC --> S
    ORCA -.-> OC

    style Y fill:#fef9c3,stroke:#eab308,color:#0f172a
    style S fill:#f1f5f9,stroke:#64748b,color:#0f172a
```

Use the local squad in one of two ways:

- Install it for every project with `python3 -m workbench install-opencode --mode local --set-default`. See [How to install globally](#how-to-install-globally-all-repositories).
- Copy `examples/local-opencode/opencode.json` and `examples/local-opencode/.opencode/` into a project root. In that project, these files take precedence over the global install.

Then start OpenCode from the project root:

```sh
opencode
```

### Local Ranger templates

| Ranger | File | Mode | Access | Best used for |
| --- | --- | --- | --- | --- |
| **`yellow-coder`** | [`yellow-coder.md`](../examples/local-opencode/.opencode/agents/yellow-coder.md) | `primary` (default) | File edits allowed, test and read-only Git commands allowed, other shell commands prompt | Scoped bug fixes, small feature patches, and targeted unit tests |
| **`silver-scout`** | [`silver-scout.md`](../examples/local-opencode/.opencode/agents/silver-scout.md) | `all` (`Shift+Tab` or `@silver-scout`) | Read-only (`edit` and `bash` denied) | Fast codebase exploration, diff review, and edge-case checks |

### Daily local workflow

1. **Explore first with `silver-scout`:** Press `Shift+Tab` to switch to `silver-scout` (or mention `@silver-scout` inside `yellow-coder`) to locate the exact files and line ranges without risking unintended edits.
2. **Implement in small diffs with `yellow-coder`:** Switch to `yellow-coder`, keep edits limited to one or two files, and run targeted unit tests immediately.
3. **Review before committing:** Call `@silver-scout` on the current `git diff` to check for regressions and missing edge cases.

### Adjusting context size

`examples/local-opencode/opencode.json` sets `limit.context` to `16384` (with `compaction.reserved` and `compaction.preserve_recent_tokens` at `4096`) to match `qwen4 serve`'s default `-c 16384`. If you start the server with another window size (for example `--context 32768` or `--context 8192`), update `models.qwen4.limit.context` in your copy of [`opencode.json`](../examples/local-opencode/opencode.json) to match. For a global install, pass the same value to `install-opencode --context`.

## 3. Mode 2: Hybrid orchestration (cloud and local)

The full **Agent Rangers** squad in [`examples/hybrid-opencode/`](../examples/hybrid-opencode/) assigns each Ranger color to a distinct model tier and responsibility:

![Agent Rangers hybrid roster](assets/agent-rangers-roster.svg)

```mermaid
flowchart TD
    R["red-lead: Claude 5.5 Opus (xhigh) / Fallback: OpenAI Sol"]

    R -->|"16K single lookup or scoped fix"| L["yellow-coder & silver-scout: Local Qwen4"]
    R -->|"Parallel scan or >16K logs"| CY["cyan-scout: Gemini Hydrogen (low)"]
    R -->|"Docs, visuals, routine UI"| P["pink-ui: Gemini Carbon (medium / high)"]
    R -->|"Large-context spec or UI architecture"| G["green-arch: Gemini Neon (high)"]
    R -->|"Complex core logic"| B["blue-coder: Claude 5.5 Sonnet (xhigh) / Fallback: Neon"]

    L -->|"Fails tests twice"| B
    L -->|"Tests pass"| BK["black-review: GPT 6.2 Sol (high)"]
    B --> BK
    P -->|"UI code changed"| BK
    G -->|"Spec ready"| R
    BK -->|"Core or high-risk change"| WH["white-final: GPT 6.2 Astra (high)"]

    style R fill:#fee2e2,stroke:#dc2626,color:#0f172a
    style B fill:#dbeafe,stroke:#2563eb,color:#0f172a
    style L fill:#fef9c3,stroke:#eab308,color:#0f172a
    style CY fill:#cffafe,stroke:#06b6d4,color:#0f172a
    style P fill:#fce7f3,stroke:#ec4899,color:#0f172a
    style G fill:#dcfce7,stroke:#16a34a,color:#0f172a
    style BK fill:#e2e8f0,stroke:#1e293b,color:#0f172a
    style WH fill:#ffffff,stroke:#94a3b8,color:#0f172a
```

### Full Ranger roster and effort matrix

| Ranger | Template | Primary model and effort | Fallback if Claude is unavailable | Responsibility |
| --- | --- | --- | --- | --- |
| **`red-lead`** | [`red-lead.md`](../examples/hybrid-opencode/.opencode/agents/red-lead.md) | `Claude 5.5 Opus (xhigh)` | **GPT‑6.2 Sol or GPT‑6.1 Sol at startup** | Leader and orchestrator: task breakdown, routing, escalation |
| **`blue-coder`** | [`blue-coder.md`](../examples/hybrid-opencode/.opencode/agents/blue-coder.md) | `Claude 5.5 Sonnet (xhigh)` | **Gemini Neon (`high`)** or **Carbon (`high`)** | Core backend and multi-file logic, escalations after 2 local failures |
| **`yellow-coder`** | [`yellow-coder.md`](../examples/hybrid-opencode/.opencode/agents/yellow-coder.md) | **Local `Qwen4-35B-A3B`** (`--reasoning off`) | Same (local) | Fast scoped 1 to 2 file edits, unit tests, lint or simple build fixes |
| **`silver-scout`** | [`silver-scout.md`](../examples/hybrid-opencode/.opencode/agents/silver-scout.md) | **Local `Qwen4-35B-A3B`** (`--reasoning off`) | Same (local) | Read-only file lookup and short diff summaries within 16K context |
| **`cyan-scout`** | [`cyan-scout.md`](../examples/hybrid-opencode/.opencode/agents/cyan-scout.md) | **Gemini Hydrogen (`low`)** | Same | 3+ parallel read-only scans or >16K log triage (avoids local `-np 1` queuing) |
| **`pink-ui`** | [`pink-ui.md`](../examples/hybrid-opencode/.opencode/agents/pink-ui.md) | **Gemini Carbon (`medium` / `high`)** | Same | README, technical guides, Mermaid and SVG visuals (`medium`), frontend UI (`high`) |
| **`green-arch`** | [`green-arch.md`](../examples/hybrid-opencode/.opencode/agents/green-arch.md) | **Gemini Neon (`high`)** | Same | On-demand large-context specs, complex UI architecture, cross-family design checks |
| **`black-review`** | [`black-review.md`](../examples/hybrid-opencode/.opencode/agents/black-review.md) | `GPT 6.2 Sol (high)` | Same | First-pass code review for bugs, edge cases, and missing tests |
| **`white-final`** | [`white-final.md`](../examples/hybrid-opencode/.opencode/agents/white-final.md) | `GPT 6.2 Astra (high)` | Same | Sixth Ranger final merge gate for core logic, concurrency, security, and regressions |

### Cloud fallbacks

- **`red-lead` -> OpenAI Sol:** The [Red launcher](#select-red-and-check-model-access) prefers Claude if its model is listed for the target project, then GPT‑6.2 Sol, then GPT‑6.1 Sol. The choice applies when a new session starts. If a provider fails during a session, use `/models` to switch the current session manually.
- **`blue-coder` -> Gemini Neon (`high`):** Handles complex multi-file logic and escalations from `@yellow-coder` (or use **Gemini Carbon (`high`)** for faster, medium-complexity edits).

Apply Blue's fallback by editing its `model` and `variant` fields. The review agents use their configured OpenAI models when available.

### Routing and effort rules

- **Start small, summon `cyan-scout` only when needed:** Most personal repositories run comfortably with 6 to 7 Rangers. Add `cyan-scout` when parallel scanning or >16K logs hit the local single-slot boundary.
- **Avoid over-spending effort on small tiers:** Prefer `Carbon (medium)` over `Hydrogen (high)` when structured output quality matters, and keep `green-arch` (`Neon high`) on demand for large-context architecture rather than routine edits.
- **Escalate fast after 2 local failures:** If `@yellow-coder` fails tests twice on the same task, `@red-lead` hands the failure log directly to `@blue-coder` rather than looping locally.
- **Skip `white-final` on fast-track tasks:** Docs-only edits (`@pink-ui`) and trivial local fixes (`@yellow-coder`) that pass unit tests cleanly do not need the full two-stage cloud review.

### How to install globally (all repositories)

Use the installer to make the Rangers available across projects. It writes to OpenCode's user config directory, normally `~/.config/opencode/`.

```sh
# Preview changes without modifying any files
python3 -m workbench install-opencode --mode hybrid --dry-run

# Install the full 9-Ranger hybrid squad globally, set red-lead as default, and hide build and plan
python3 -m workbench install-opencode --mode hybrid --set-default

# Install the local 2-Ranger squad globally and set yellow-coder as default
python3 -m workbench install-opencode --mode local --set-default
```

What `install-opencode` does safely:

- Merges `provider.local-llama` into the existing `opencode.jsonc` or `opencode.json` and preserves the other providers. If JSONC comments or trailing commas need normalization, the installer prints the path to a backup of the original file.
- Updates the global `default_agent` when `--set-default` is passed or a config file is created. A project's own default takes precedence.
- In hybrid mode with `--set-default`, adds `hidden: true` to the built-in `build` and `plan` agents, so `red-lead` is the only agent in the `Shift+Tab` cycle. It also removes a root `model` that points to `local-llama`, because agents without their own model, such as `general` and `explore`, use the root model. Local mode removes the hidden flags again.
- Symlinks the chosen Ranger `.md` files into `~/.config/opencode/agents/` (pass `--copy` to copy instead), refuses to overwrite non-managed files without `--force`, and cleans up stale Ranger links when switching between `local` and `hybrid`.
- Supports `--uninstall` to remove only the managed Ranger files, `provider.local-llama`, a `local-llama` root model, and the hidden flags.

### Select Red and check model access

After the hybrid install with `--set-default`, run `opencode` in any project that does not set its own `default_agent`. OpenCode 2 starts a new session with `red-lead` and the model in its template: `claude-agent/opus` with the `xhigh` variant. `claude-agent` is the provider ID of OpenCode's Claude Agent integration, and `opus` follows the newest Opus model that the integration offers. `blue-coder` uses `claude-agent/sonnet` in the same way. If you use an Anthropic API key instead, change these models to `anthropic/claude-opus-5-5` and `anthropic/claude-sonnet-5-5`.

If Claude is not connected, use the launcher from the Agent Rangers checkout. It selects the first model that `opencode models` lists for the project, in this order: `claude-agent/opus`, `anthropic/claude-opus-5-5`, `openai/gpt-6.2-sol`, and `openai/gpt-6.1-sol`, each with the `xhigh` variant. The OpenCode 2 TUI has no `--agent` or `--model` flag, so the launcher creates the session with `opencode api session.create` and then opens it with `opencode --session`. Point `--project` at the repository you want to work on.

```sh
python3 -m workbench red-lead --project /path/to/project --dry-run
python3 -m workbench red-lead --project /path/to/project
```

For an Orca worktree terminal, run the same launcher with `PYTHONPATH` pointing at the Agent Rangers checkout. The current directory is the project if `--project` is omitted.

```sh
PYTHONPATH=/path/to/agent-rangers python3 -m workbench red-lead
```

Use these OpenCode 2 commands to check the setup:

- `opencode debug agents` shows the resolved mode, visibility, and model of each agent.
- `opencode models` lists the model IDs that the current project can use.
- `opencode auth login` connects a provider. `cyan-scout`, `pink-ui`, and `green-arch` need a Google connection.
- `opencode reload` makes the background service read the config again. Run it if `opencode debug agents` still shows an old model after you edit a Ranger template.

If a subagent's provider is not connected, the subagent fails with `Model unavailable`, and `red-lead` must do that work itself or skip that review gate. An existing session keeps its selected agent and model. See [OpenCode agent selection](https://opencode.ai/docs/agents/#selection) and [OpenCode models](https://opencode.ai/docs/models/).

## Hybrid handoff

When handing work between cloud Rangers (`red-lead`, `blue-coder`, `black-review`) and local Qwen4 Rangers (`silver-scout`, `yellow-coder`), keep each handoff compact so the local 16K context stays focused on code:

- **Cloud -> Local (`red-lead` -> `silver-scout` or `yellow-coder`):** Pass the exact goal, the 1 to 2 target files or line ranges, explicit constraints, and the exact verification command (for example `python3 -m unittest discover -s tests`). Do not paste full conversation history or unrelated diffs.
- **Local -> Cloud (`silver-scout` / `yellow-coder` -> `red-lead` / `black-review`):** Return exact file paths, line numbers, a `git diff`, and the exact command output. If `@yellow-coder` fails tests twice, pass only the failing diff and relevant traceback lines to `@blue-coder` for escalation.

## Verified OpenCode session

Before relying on a local server profile in daily coding work, verify both raw serving metrics and live OpenCode tool execution:

1. Run `python3 -m qwen4 bench --max-tokens 128` against the running server to confirm TTFT, prefill/decode tok/s, free VRAM headroom, and the `read_file` tool-calling format check (see `docs/results.md` in the `qwen4-local` repository for measured output).
2. Start `opencode` in a project that uses the local squad. Press `Shift+Tab` to switch to `silver-scout` (read-only) and confirm targeted file reads without edits. Then switch to `yellow-coder`, apply a small patch, and run `python3 -m unittest discover -s tests`.
3. Keep `compaction.reserved` and `compaction.preserve_recent_tokens` at `4096` (as set in [`opencode.json`](../examples/local-opencode/opencode.json)) so multi-turn sessions compact before hitting the 16,384-token server ceiling.

## 4. Connect Orca Desktop

**Orca Desktop** (`orca.dev`) orchestrates CLI coding agents across separate Git worktrees and provides a built-in assistant panel. It works with both local-only and hybrid OpenCode configurations:

1. **Run OpenCode inside Orca worktrees:** Open the repository in Orca Desktop and launch `opencode` in a worktree terminal. OpenCode loads the global Rangers, `AGENTS.md`, and any project `opencode.json` and `.opencode/agents/*.md` from the worktree root, and it talks to `qwen4 serve` on `127.0.0.1:8080`.
2. **Connect Orca's built-in assistant to local Qwen4:** In Orca Desktop, open **Settings > AI & agents**, select the local `llama-server` detected at `http://127.0.0.1:8080/v1` (or enter it manually), pick `qwen4`, and click **Use**.

### Practical tips for an 8 GiB GPU

- **Respect single-slot (`-np 1`) local concurrency:** `qwen4 serve` runs one slot to preserve VRAM for MoE layers and KV cache. Do not dispatch `@silver-scout` and `@yellow-coder` at the same instant. Instead, run one local Ranger alongside cloud Rangers (for example, local lookup while `@pink-ui` drafts documentation).
- **Keep sessions focused for prompt caching:** Start a fresh session when switching tasks, and preserve the prompt prefix within a task so `llama-server` reuses KV cache (7.21 s with caching vs 22.72 s without caching at 6,104 input tokens in the `qwen4-local` reference results).
- **Keep local reasoning off by default:** `qwen4 serve` uses `--reasoning off` so routine tool calls and small fixes stay fast instead of spending thousands of tokens on internal chain-of-thought.
