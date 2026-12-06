# Agent Rangers

Color-coded coding agent orchestration combining cloud frontier models, Gemini tier specialists, and a local **Qwen4-35B-A3B Q4_K_M** Command Center (`llama.cpp`) on an 8 GiB consumer NVIDIA GPU.

[Meet the Rangers](#meet-the-rangers) | [Quick start](#quick-start) | [OpenCode and Orca](#opencode-and-orca) | [Repository layout](#repository-layout)

## At a glance

| Item | Details |
| --- | --- |
| **Core purpose** | Route coding work across specialized `color-role` agents in **OpenCode** and **Orca Desktop**, offloading routine lookup and small patches to local GPU inference |
| **Local Command Center** | `Qwen4-35B-A3B` (`Q4_K_M`) on pinned `llama.cpp` `b13024`, served by the separate `qwen4-local` repository at `http://127.0.0.1:8080/v1` (model ID `qwen4`) |
| **Local squad** | [`yellow-coder`](examples/local-opencode/.opencode/agents/yellow-coder.md) (edit and test) and [`silver-scout`](examples/local-opencode/.opencode/agents/silver-scout.md) (read-only explore and review) in [`examples/local-opencode/`](examples/local-opencode/) |
| **Full hybrid squad** | 9 Rangers in [`examples/hybrid-opencode/`](examples/hybrid-opencode/), with Claude Opus 5.5 (`claude-agent/opus`) as Red's primary model and OpenAI as its startup fallback |

## Meet the Rangers

Each Ranger owns a clear slice of the coding workflow so high-reasoning cloud models focus on architecture and review gates while local Qwen4 handles fast, zero-cost exploration and scoped fixes.

![Agent Rangers hybrid roster](docs/assets/agent-rangers-roster.svg)

```mermaid
flowchart LR
    subgraph Command["Local Command Center (qwen4-local)"]
        W1["setup: download and verify SHA-256"] --> W2["serve: llama-server (GPU + CPU MoE, --jinja)"]
        W2 --> W3["bench: tok/s, TTFT, VRAM, tool-call check"]
        W2 --> W4["OpenAI API (127.0.0.1:8080/v1, model: qwen4)"]
    end

    subgraph Squad["Agent Rangers (OpenCode + Orca)"]
        R["red-lead: Orchestrator"] --> Y["yellow-coder: Local edits & tests"]
        R --> S["silver-scout: Local explore"]
        R --> CY["cyan-scout: Parallel & >16K"]
        R --> P["pink-ui: Docs, visuals, UI"]
        R --> G["green-arch: Large-context spec"]
        R --> B["blue-coder: Core logic"]
        Y -->|"2 failures"| B
        Y --> BK["black-review: 1st review"]
        B --> BK
        BK --> WH["white-final: Final gate"]
    end

    W4 --> Y
    W4 --> S

    style R fill:#fee2e2,stroke:#dc2626,color:#0f172a
    style B fill:#dbeafe,stroke:#2563eb,color:#0f172a
    style Y fill:#fef9c3,stroke:#eab308,color:#0f172a
    style S fill:#f1f5f9,stroke:#64748b,color:#0f172a
    style CY fill:#cffafe,stroke:#06b6d4,color:#0f172a
    style P fill:#fce7f3,stroke:#ec4899,color:#0f172a
    style G fill:#dcfce7,stroke:#16a34a,color:#0f172a
    style BK fill:#e2e8f0,stroke:#1e293b,color:#0f172a
    style WH fill:#ffffff,stroke:#94a3b8,color:#0f172a
```

| Ranger | Tier | Primary model and effort (with Claude fallback) | Role |
| --- | --- | --- | --- |
| **`red-lead`** | Cloud Leader | `Claude 5.5 Opus (xhigh)` (fallback: GPT‑6.2 Sol or GPT‑6.1 Sol) | Task breakdown, routing, escalation |
| **`blue-coder`** | Cloud Core | `Claude 5.5 Sonnet (xhigh)` (fallback: `Gemini Neon/Carbon high`) | Multi-file core logic and escalations after 2 local failures |
| **`yellow-coder`** | Local GPU | **Local `Qwen4-35B-A3B`** (`--reasoning off`, 16K) | Scoped 1 to 2 file edits and targeted unit tests |
| **`silver-scout`** | Local GPU | **Local `Qwen4-35B-A3B`** (`--reasoning off`, 16K) | Read-only file lookup and short diff review |
| **`cyan-scout`** | Cloud Fast | **Gemini Hydrogen (`low`)** | 3+ parallel scans and >16K log triage |
| **`pink-ui`** | Cloud UI/Docs | **Gemini Carbon (`medium` / `high`)** | README, guides, Mermaid/SVG visuals, frontend UI |
| **`green-arch`** | Cloud Context | **Gemini Neon (`high`)** | On-demand large-context architecture and design checks |
| **`black-review`** | Review Gate | `GPT 6.2 Sol (high)` | First-pass review for bugs, edge cases, and test gaps |
| **`white-final`** | Final Gate | `GPT 6.2 Astra (high)` | Sixth Ranger approval gate for high-risk core changes |

See [the hybrid orchestration guide](docs/agents.md#3-mode-2-hybrid-orchestration-cloud-and-local) for full routing rules, Claude fallback details, and how to adopt [`examples/hybrid-opencode/`](examples/hybrid-opencode/).

## Quick start

### Prerequisites

- **Tools:** Python 3.12+ and [OpenCode](https://opencode.ai) (plus optional Orca Desktop)
- **Local model:** The local squad needs the Qwen4 server from the separate `qwen4-local` repository

### Start the local Command Center

Run these commands from the `qwen4-local` repository root:

```sh
python3 -m qwen4 setup
python3 -m qwen4 serve
```

The server provides an OpenAI-compatible API at `http://127.0.0.1:8080/v1` with model ID `qwen4`. The `qwen4-local` README describes launch presets for your VRAM budget, the `bench` and `context-check` commands, and the measured results.

## OpenCode and Orca

The repository root has no OpenCode project config, so the global Agent Rangers install applies here as it does in other repositories. Choose one of two squads:

- **Hybrid squad (recommended):** [`examples/hybrid-opencode/`](examples/hybrid-opencode/). `red-lead` plans the work, delegates scoped tasks, and sends changes to `black-review` and `white-final`.
- **Local squad:** [`examples/local-opencode/`](examples/local-opencode/). `yellow-coder` and `silver-scout` run with zero cloud API keys.

### Install globally for all repositories

Install the Rangers into `~/.config/opencode/` so that every repository can use them:

```sh
# Full 9-Ranger hybrid squad (preserves existing cloud providers in opencode.json)
python3 -m workbench install-opencode --mode hybrid --set-default

# Local squad (yellow-coder, silver-scout) in every project
python3 -m workbench install-opencode --mode local --set-default
```

`--set-default` sets the global `default_agent`. In hybrid mode, it also hides the built-in `build` and `plan` agents, so `red-lead` is the only agent in the `Shift+Tab` cycle. A project's own `default_agent` still takes precedence.

Add `--dry-run` to preview changes first, `--copy` to copy files instead of symlinking, or `--uninstall` to remove the managed Rangers, the `provider.local-llama` entry, and the hidden flags cleanly.

### Start Red

After the hybrid install, run `opencode` in any project. OpenCode 2 starts with `red-lead` on Claude Opus 5.5 (`claude-agent/opus`, `xhigh`) through the Claude Agent integration.

If Claude is not connected, run `python3 -m workbench red-lead --project /path/to/project` instead. The launcher checks for Claude first, then an OpenAI fallback. [Model selection and provider checks](docs/agents.md#select-red-and-check-model-access)

### Use the local squad

The local squad follows this loop:

```mermaid
flowchart LR
    E["1. Explore with @silver-scout (read-only)"] --> C["2. Implement small diff with @yellow-coder"]
    C --> T["3. Run targeted tests (@yellow-coder)"]
    T --> R["4. Review git diff with @silver-scout"]
    R -->|Fix needed| C

    style E fill:#f1f5f9,stroke:#64748b,color:#0f172a
    style C fill:#fef9c3,stroke:#eab308,color:#0f172a
    style T fill:#fef9c3,stroke:#eab308,color:#0f172a
    style R fill:#f1f5f9,stroke:#64748b,color:#0f172a
```

Use the local squad in one of two ways. Run `python3 -m qwen4 serve` in another terminal first.

- Install it globally with `install-opencode --mode local --set-default`.
- Copy [`examples/local-opencode/opencode.json`](examples/local-opencode/opencode.json) and its `.opencode/` directory into a project root. In that project, its `opencode.json` and agent files take precedence over the global install.

| Local Ranger | File | Mode | Permissions | Role |
| --- | --- | --- | --- | --- |
| **`yellow-coder`** | [`yellow-coder.md`](examples/local-opencode/.opencode/agents/yellow-coder.md) | `primary` (default) | File edits allowed, read-only Git and test commands allowed, other shell commands prompt | Make small, scoped patches and verify them with targeted unit tests |
| **`silver-scout`** | [`silver-scout.md`](examples/local-opencode/.opencode/agents/silver-scout.md) | `all` (`Shift+Tab` or `@silver-scout`) | Read-only (`edit` and `bash` denied) | Explore codebases safely and review diffs by severity with file and line citations |

### Use with Orca Desktop

Open this repository in Orca and start OpenCode from a worktree terminal on the same host as `llama-server`. OpenCode uses the global Agent Rangers install and any project config in that worktree. Keep one active local inference turn at a time because the server uses a single slot (`-np 1`). [Orca's OpenCode support](https://orca.dev/docs/agents/supported)

See the [verified OpenCode session](docs/agents.md#verified-opencode-session) for an example and the [agent guide](docs/agents.md#hybrid-handoff) for what to pass between local and cloud Rangers.

## Repository layout

| Path | Responsibility |
| --- | --- |
| [`examples/local-opencode/`](examples/local-opencode/) | Local-only OpenCode config (`qwen4` provider, model limits, compaction, `yellow-coder` default) and the 2 local Ranger templates |
| [`examples/hybrid-opencode/`](examples/hybrid-opencode/) | Full 9-Ranger hybrid templates (`red-lead` through `white-final`) and a config that makes `red-lead` the only primary agent |
| [`AGENTS.md`](AGENTS.md) | Shared workspace conventions and 16K context guidelines for all Rangers |
| [`workbench/`](workbench/) | Global `install-opencode` command and the `red-lead` launcher |
| [`tests/`](tests/) | Unit tests for the OpenCode installer and Red's model selection |
| [`docs/`](docs/) | Agent Rangers guide ([`agents.md`](docs/agents.md)) and the roster SVG chart |
