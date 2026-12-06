# Local Agent Setup (OpenCode and Orca)

This guide covers two ways to use the local `Qwen4-35B-A3B` server with **OpenCode** and **Orca Desktop** on an 8 GiB consumer GPU:

1. **Local-only mode (default):** Runs directly from the repository root with zero cloud API keys using [`opencode.json`](../opencode.json) and [`.opencode/agents/`](../.opencode/agents/).
2. **Hybrid orchestration (cloud + local):** Keeps high-reasoning orchestration, complex core coding, and final reviews on cloud frontier models while offloading routine exploration and scoped edits to local Qwen4, using ready-to-adapt templates in [`examples/hybrid-opencode/`](../examples/hybrid-opencode/).

## 1. Start the local model server

Start `llama-server` with a profile that fits your VRAM budget. For the fastest single-server profile on an RTX 3060 Ti (8 GiB VRAM), use the 512-token batch with optional MTP:

```sh
python3 -m workbench setup --mtp
python3 -m workbench serve --gpu-layers all --cpu-expert-layers 36 \
  --batch-size 512 --microbatch-size 256 --mtp
```

If you share the GPU with other desktop applications, use the balanced preset without MTP:

```sh
python3 -m workbench serve --gpu-layers all --cpu-expert-layers 36
```

`workbench serve` passes `--jinja` to `llama-server` so OpenAI-style `tools` schemas translate to Qwen4's native tool-calling template. Before starting an agent session, verify throughput, VRAM headroom, and tool calling in one command:

```sh
python3 -m workbench bench
```

## 2. Mode 1: Local-only mode (default)

The repository root includes a ready-to-run [`opencode.json`](../opencode.json) that connects `local-llama/qwen4` to `http://127.0.0.1:8080/v1` via `@ai-sdk/openai-compatible` and selects `coder` as the default primary agent.

```mermaid
flowchart LR
    W["workbench serve (127.0.0.1:8080/v1, --jinja)"]
    OC["OpenCode CLI / TUI (opencode.json + AGENTS.md)"]
    C["coder: edit files and run tests"]
    R["reviewer: read-only exploration and review"]
    ORCA["Orca Desktop: worktrees and assistant"]

    W --> OC
    OC --> C
    OC --> R
    W -.-> ORCA
    ORCA -.-> OC
```

Start OpenCode from the repository root:

```sh
opencode
```

### Checked-in local agents

| Agent | File | Mode | Access | Best used for |
| --- | --- | --- | --- | --- |
| **`coder`** | [`.opencode/agents/coder.md`](../.opencode/agents/coder.md) | `primary` (default) | File edits allowed, test and read-only Git commands allowed, other shell commands prompt | Scoped bug fixes, small feature patches, and targeted unit tests |
| **`reviewer`** | [`.opencode/agents/reviewer.md`](../.opencode/agents/reviewer.md) | `all` | Read-only (`edit` and `bash` denied) | Fast codebase exploration, diff review via `@reviewer`, and edge-case checks |

### Daily local workflow

1. **Explore first with `reviewer`:** Press `Tab` to switch to `reviewer` (or mention `@reviewer` inside `coder`) to find the exact files and line ranges without risking unintended edits.
2. **Implement in small diffs with `coder`:** Switch to `coder`, keep edits limited to one or two files, and run targeted unit tests immediately.
3. **Review before committing:** Call `@reviewer` on the current `git diff` to check for regressions and missing edge cases.

### Adjusting context size

`opencode.json` sets `limit.context` to `16384` to match `workbench serve`'s default `-c 16384`. If you start the server with another window size (for example `--context 32768` or `--context 8192`), update `models.qwen4.limit.context` in [`opencode.json`](../opencode.json) to match so OpenCode tracks context usage accurately.

## 3. Mode 2: Hybrid orchestration (cloud and local)

When you have access to cloud frontier models alongside your local GPU, you do not need to run every task locally. The templates in [`examples/hybrid-opencode/`](../examples/hybrid-opencode/) combine:

- **Cloud frontier reasoning** for orchestration, complex multi-file core logic, and final code review.
- **Gemini tiers (Neon, Carbon, Hydrogen)** tuned by effort level for parallel scouting, technical docs, visuals, frontend UI, and large-context synthesis.
- **Local `Qwen4-35B-A3B` (`--reasoning off`)** for zero-cost, single-slot codebase lookup and scoped 1 to 2 file edits verified by tests.

```mermaid
flowchart TD
    O["orchestrator: Claude 5.5 Opus (xhigh)"]

    O -->|"16K single lookup or scoped fix"| L["local-explorer / local-coder: Local Qwen4"]
    O -->|"Parallel scan or >16K logs"| H["parallel-scout: Gemini Hydrogen (low)"]
    O -->|"Docs, diagrams, routine UI"| C["ui-docs: Gemini Carbon (medium / high)"]
    O -->|"Large-context spec or UI architecture"| N["architect-context: Gemini Neon (high)"]
    O -->|"Complex core logic"| S["coder: Claude 5.5 Sonnet (xhigh)"]

    L -->|"Fails tests twice"| S
    L -->|"Tests pass"| R1["reviewer: GPT 6.2 Sol (high)"]
    S --> R1
    C -->|"UI code changed"| R1
    N -->|"Spec ready"| O
    R1 -->|"Core or high-risk change"| FR["final-reviewer: GPT 6.2 Astra (high)"]
```

### Hybrid role and effort matrix

| Agent | Template | Primary model and effort | Fallback if Claude is unavailable | Responsibility |
| --- | --- | --- | --- | --- |
| **`orchestrator`** | [`orchestrator.md`](../examples/hybrid-opencode/.opencode/agents/orchestrator.md) | `Claude 5.5 Opus (xhigh)` | **Gemini Neon (`high` / `xhigh`)** | Break down tasks, choose the lightest reliable path, and escalate failures |
| **`local-explorer`** | [`local-explorer.md`](../examples/hybrid-opencode/.opencode/agents/local-explorer.md) | **Local `Qwen4-35B-A3B`** (`--reasoning off`) | Same (local) | Read-only file lookup and short diff summaries within 16K context |
| **`local-coder`** | [`local-coder.md`](../examples/hybrid-opencode/.opencode/agents/local-coder.md) | **Local `Qwen4-35B-A3B`** (`--reasoning off`) | Same (local) | Scoped 1 to 2 file fixes, unit tests, and lint or simple build fixes |
| **`parallel-scout`** | [`parallel-scout.md`](../examples/hybrid-opencode/.opencode/agents/parallel-scout.md) | **Gemini Hydrogen (`low`)** | Same | 3+ parallel read-only scans or >16K log analysis (avoids local `-np 1` queuing) |
| **`ui-docs`** | [`ui-docs.md`](../examples/hybrid-opencode/.opencode/agents/ui-docs.md) | **Gemini Carbon (`medium` / `high`)** | Same | README, technical guides, Mermaid and SVG visuals (`medium`), frontend UI (`high`) |
| **`architect-context`** | [`architect-context.md`](../examples/hybrid-opencode/.opencode/agents/architect-context.md) | **Gemini Neon (`high`)** | Same | On-demand large-context synthesis, complex UI architecture, and cross-family design checks |
| **`coder`** | [`coder.md`](../examples/hybrid-opencode/.opencode/agents/coder.md) | `Claude 5.5 Sonnet (xhigh)` | **Gemini Neon (`high`)** or **Carbon (`high`)** | Core backend and multi-file logic, plus escalations after 2 local failures |
| **`reviewer`** | [`reviewer.md`](../examples/hybrid-opencode/.opencode/agents/reviewer.md) | `GPT 6.2 Sol (high)` | Same | First-pass review for bugs, edge cases, and missing tests |
| **`final-reviewer`** | [`final-reviewer.md`](../examples/hybrid-opencode/.opencode/agents/final-reviewer.md) | `GPT 6.2 Astra (high)` | Same | Final merge gate for core logic, concurrency, security, and regressions |

### Claude fallback (Gemini + GPT + Local)

If Claude is unavailable due to quota limits, outages, or personal account setup, switch only two files (`orchestrator.md` and `coder.md`) to Gemini:

- **`orchestrator` -> Gemini Neon (`high` or `xhigh`):** Preserves strong task decomposition and large-context coordination across files.
- **`coder` -> Gemini Neon (`high`):** Handles complex multi-file logic and escalations from `@local-coder` (or use **Gemini Carbon (`high`)** for faster, medium-complexity edits).
- **Cross-family review stays intact:** Because `reviewer` (`GPT 6.2 Sol`) and `final-reviewer` (`GPT 6.2 Astra`) remain on GPT, code written by Gemini or local Qwen4 is still verified by an independent model family.

### Routing and effort rules

- **Start small, add `parallel-scout` only when needed:** For most personal repositories, you can start with 6 to 7 agents and add `parallel-scout` only when large logs or multi-branch exploration hit the local 16K / `-np 1` boundary.
- **Avoid over-spending effort on small tiers:** Prefer `Carbon (medium)` over `Hydrogen (high)` when structured output quality matters, and reserve `Neon (high)` for on-demand large-context architecture rather than everyday edits.
- **Escalate fast after 2 local failures:** If `@local-coder` fails tests twice on the same task, `orchestrator` hands the failure log directly to `@coder` (`Sonnet`) rather than looping locally.
- **Skip `final-reviewer` on fast-track tasks:** Docs-only edits and trivial local fixes that pass unit tests cleanly do not need the full two-stage cloud review.

### How to adopt the hybrid templates

Copy [`examples/hybrid-opencode/opencode.json`](../examples/hybrid-opencode/opencode.json) and [`examples/hybrid-opencode/.opencode/agents/`](../examples/hybrid-opencode/.opencode/agents/) into your target project (or `~/.config/opencode/`), then update the `model:` field in each cloud agent file to match the exact provider and model IDs configured in your OpenCode environment. The two local agents (`local-explorer` and `local-coder`) already point to `local-llama/qwen4`.

## Hybrid handoff

When handing work between cloud agents (`orchestrator`, `coder`, `reviewer`) and local `qwen4` agents (`local-explorer`, `local-coder`), keep each handoff compact so the local 16K context stays focused on code:

- **Cloud -> Local (`orchestrator` -> `local-explorer` or `local-coder`):** Pass the exact goal, the 1 to 2 target files or line ranges, explicit constraints, and the exact verification command (for example `python3 -m unittest discover -s tests`). Do not paste full conversation history or unrelated diffs.
- **Local -> Cloud (`local-explorer` / `local-coder` -> `orchestrator` / `reviewer`):** Return exact file paths, line numbers, a `git diff`, and the exact command output. If `@local-coder` fails tests twice, pass only the failing diff and relevant traceback lines to `@coder` for escalation.

## Verified OpenCode session

Before relying on a local server profile in daily coding work, verify both raw serving metrics and live OpenCode tool execution:

1. Run `python3 -m workbench bench --max-tokens 128` against the running server to confirm TTFT, prefill/decode tok/s, free VRAM headroom, and the `read_file` tool-calling format check (see [measured bench output](results.md#reproduce-metrics-on-your-machine)).
2. Start `opencode` in the repository root, switch to `reviewer` (read-only) to confirm targeted file reads without edits, then switch to `coder` to apply a small patch and run `python3 -m unittest discover -s tests`.
3. Keep `compaction.reserved` and `compaction.preserve_recent_tokens` at `4096` (as set in [`opencode.json`](../opencode.json)) so multi-turn sessions compact before hitting the 16,384-token server ceiling.

## 4. Connect Orca Desktop

**Orca Desktop** (`orca.dev`) orchestrates CLI coding agents across separate Git worktrees and provides a built-in assistant panel. It works with both local-only and hybrid OpenCode configurations:

1. **Run OpenCode inside Orca worktrees:** Open the repository in Orca Desktop and launch `opencode` in a worktree terminal. OpenCode automatically loads `opencode.json`, `AGENTS.md`, and `.opencode/agents/*.md` from the worktree root and talks to `workbench serve` on `127.0.0.1:8080`.
2. **Connect Orca's built-in assistant to local Qwen4:** In Orca Desktop, open **Settings > AI & agents**, select the local `llama-server` detected at `http://127.0.0.1:8080/v1` (or enter it manually), pick `qwen4`, and click **Use**.

### Practical tips for an 8 GiB GPU

- **Respect single-slot (`-np 1`) local concurrency:** `workbench serve` runs one slot to preserve VRAM for MoE layers and KV cache. Do not fire `@local-explorer` and `@local-coder` at the same instant. Instead, run one local request alongside cloud agents (for example, local lookup while `ui-docs` drafts documentation).
- **Keep sessions focused for prompt caching:** Start a fresh session when switching tasks, and preserve the prompt prefix within a task so `llama-server` reuses KV cache (7.21 s with caching vs 22.72 s without caching at 6,104 input tokens in [reference results](results.md)).
- **Keep local reasoning off by default:** `workbench serve` uses `--reasoning off` so routine tool calls and small fixes stay fast instead of spending thousands of tokens on internal chain-of-thought.
