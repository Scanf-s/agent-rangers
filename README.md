# Agent Rangers

Color-coded coding agent orchestration combining cloud frontier models, Gemini tier specialists, and a local **Qwen4-35B-A3B Q4_K_M** Command Center (`llama.cpp`) on an 8 GiB consumer NVIDIA GPU.

[Meet the Rangers](#meet-the-rangers) | [Quick start](#quick-start) | [OpenCode and Orca](#opencode-and-orca) | [Performance and VRAM tuning](#performance-and-vram-tuning) | [Reference machine](#reference-machine) | [Repository layout](#repository-layout)

## At a glance

| Item | Details |
| --- | --- |
| **Core purpose** | Route coding work across specialized `color-role` agents in **OpenCode** and **Orca Desktop**, offloading routine lookup and small patches to local GPU inference |
| **Local Command Center** | Pinned `llama.cpp` `b13024` (CUDA 12.8, `--jinja`) serving `Qwen4-35B-A3B` (`Q4_K_M`, ~32.9 GB, revision `d41263c`) with optional `Q4_0` MTP draft |
| **Default local squad** | [`yellow-coder`](.opencode/agents/yellow-coder.md) (edit and test) and [`silver-scout`](.opencode/agents/silver-scout.md) (read-only explore and review) via [`opencode.json`](opencode.json) |
| **Full hybrid squad** | 9 Rangers in [`examples/hybrid-opencode/`](examples/hybrid-opencode/), with Claude as Red's primary model and OpenAI as its startup fallback |
| **Best local speed** | **13.28 s** median latency, **216.38 tok/s** prefill, **37.37 tok/s** decode, **746 MiB** min free VRAM (512 batch + MTP on RTX 3060 Ti) |
| **Full measurements** | [Measured results and tuning notes](docs/results.md) |

## Meet the Rangers

Each Ranger owns a clear slice of the coding workflow so high-reasoning cloud models focus on architecture and review gates while local Qwen4 handles fast, zero-cost exploration and scoped fixes.

![Agent Rangers hybrid roster](docs/assets/agent-rangers-roster.svg)

```mermaid
flowchart LR
    subgraph Command["Local Command Center (workbench)"]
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

- **OS:** Linux x86-64 or WSL2 with a working NVIDIA driver
- **Tools:** Python 3.12+ and `curl` (plus [OpenCode](https://opencode.ai) and optional Orca Desktop)
- **Disk space:** About 36 GB free (about 37 GB with the optional 1.09 GB MTP draft model)

### 1. Start the local Command Center

Run these commands from the repository root:

```sh
python3 -m workbench setup
python3 -m workbench serve
```

- **Local chat UI:** [http://127.0.0.1:8080](http://127.0.0.1:8080)
- **OpenAI-compatible API:** `http://127.0.0.1:8080/v1` with model ID `qwen4`

`setup` downloads the pinned [llama.cpp CUDA 12.8 build](https://github.com/ggml-org/llama.cpp/releases/tag/b13024) and [three GGUF shards](https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF/tree/d41263c) into `.local/assets`. It resumes partial downloads and verifies SHA-256 digests before moving files into place.

### 2. Benchmark speed, VRAM, and tool calling

While the server is running, measure TTFT, prefill tok/s, decode tok/s, peak and minimum free VRAM (via `nvidia-smi`), and OpenAI tool-calling readiness in one command:

```sh
python3 -m workbench bench
```

Pass `--json` to save structured metrics, or run `python3 -m workbench context-check` to verify four-turn recall past 4,096 input tokens.

### 3. Reuse existing assets or change the port (optional)

If you already downloaded the files elsewhere, point `serve` to a directory that contains `runtime/` and `models/` in the same layout:

```sh
python3 -m workbench serve --assets /path/to/existing/assets --port 8081
```

## OpenCode and Orca

Out of the box, the repository root runs in **local-only mode** with zero cloud API keys using [`yellow-coder`](.opencode/agents/yellow-coder.md) and [`silver-scout`](.opencode/agents/silver-scout.md). For larger changes, adopt [`examples/hybrid-opencode/`](examples/hybrid-opencode/) so `red-lead` plans work and `black-review` / `white-final` verify the diff and test results.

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

### Start OpenCode (local squad)

With `workbench serve` running in one terminal, launch OpenCode from the repository root:

```sh
opencode
```

OpenCode automatically loads [`opencode.json`](opencode.json), [`AGENTS.md`](AGENTS.md), and the local Rangers in [`.opencode/agents/`](.opencode/agents/).

| Local Ranger | File | Mode | Permissions | Role |
| --- | --- | --- | --- | --- |
| **`yellow-coder`** | [`.opencode/agents/yellow-coder.md`](.opencode/agents/yellow-coder.md) | `primary` (default) | File edits allowed, read-only Git and test commands allowed, other shell commands prompt | Make small, scoped patches and verify them with targeted unit tests |
| **`silver-scout`** | [`.opencode/agents/silver-scout.md`](.opencode/agents/silver-scout.md) | `all` (`Tab` or `@silver-scout`) | Read-only (`edit` and `bash` denied) | Explore codebases safely and review diffs by severity with file and line citations |

### Install globally for all repositories

By default, `opencode.json` and `.opencode/agents/` apply only inside this repository. To use Agent Rangers in any repository, install them into `~/.config/opencode/`:

```sh
# Local squad (yellow-coder, silver-scout) in every project
python3 -m workbench install-opencode --mode local

# Full 9-Ranger hybrid squad (preserves existing cloud providers in opencode.json)
python3 -m workbench install-opencode --mode hybrid --set-default
```

Add `--dry-run` to preview changes first, `--copy` to copy files instead of symlinking, or `--uninstall` to remove the managed Rangers and `provider.local-llama` entry cleanly.

After the hybrid install, run `python3 -m workbench red-lead` to start a fresh Red session. The launcher checks for Claude first, then an OpenAI fallback. Plain `opencode` uses the repository's local-first default. [Model selection and provider checks](docs/agents.md#select-red-and-check-model-access)

### Use with Orca Desktop

Open this repository in Orca and start OpenCode from a worktree terminal on the same host as `llama-server`. OpenCode uses the provider settings in that worktree. Keep one active local inference turn at a time because the server uses a single slot (`-np 1`). [Orca's OpenCode support](https://orca.dev/docs/agents/supported)

See the [verified OpenCode session](docs/agents.md#verified-opencode-session) for an example and the [agent guide](docs/agents.md#hybrid-handoff) for what to pass between local and cloud Rangers.

## Performance and VRAM tuning

On an 8 GiB GPU, keeping all MoE experts on the CPU leaves generous VRAM headroom. Moving later layers' experts onto the GPU, increasing prompt batch size, and enabling optional multi-token prediction (MTP) cut response times sharply.

The chart shows the single-server expert placement comparison with the default 256/128 batch and MTP off.

![Single-server expert placement on RTX 3060 Ti](docs/assets/expert-placement.svg)

### Choose a launch command

Pick a preset based on how much GPU memory you want to keep free for other applications. Measured figures come from a fixed coding patch prompt (1,482 input tokens, 240 output tokens) on the reference RTX 3060 Ti.

| Goal | Command | Median latency | Decode speed | Min free VRAM |
| --- | --- | ---: | ---: | ---: |
| **Safe default** (all experts on CPU) | `python3 -m workbench serve` | 21.42 s | 26.42 tok/s | 3,406 MiB |
| **Shared GPU** (balanced) | `python3 -m workbench serve --gpu-layers all --cpu-expert-layers 36` | 19.81 s (-7.5%) | 28.18 tok/s | 1,676 MiB |
| **Dedicated GPU** (large batch) | `python3 -m workbench serve --gpu-layers all --cpu-expert-layers 34 --batch-size 512 --microbatch-size 256` | 14.58 s | 30.16 tok/s | 628 MiB |
| **Fastest profile** (large batch + MTP) | See command below | **13.28 s** | **37.37 tok/s** | 746 MiB |

For the fastest measured profile, download the optional 1.09 GB MTP draft model and keep the first 36 layers' experts on the CPU to leave room for the draft buffers:

```sh
python3 -m workbench setup --mtp
LLAMA_ARG_CACHE_RAM=512 LLAMA_ARG_CTX_CHECKPOINTS=2 \
  python3 -m workbench serve --context 16384 --gpu-layers all --cpu-expert-layers 36 \
  --batch-size 512 --microbatch-size 256 --mtp
```

If you need a smaller context window or more room for another GPU workload, pass `--context 8192` or `--gpu-layers 26`. See the [expert placement comparison](docs/results.md#single-server-expert-placement) and the [batching and MTP comparison](docs/results.md#prompt-batching-and-multi-token-prediction) for full measurement details.

### Default llama.cpp settings

The [launcher](workbench/server.py) starts `llama-server` with these defaults. For full flag descriptions, see the [llama.cpp server options](https://github.com/ggml-org/llama.cpp/blob/b13024/tools/server/README.md).

| Area | Default flags | Purpose |
| --- | --- | --- |
| **Tool calling** | `--jinja` | Enable Qwen4's native Jinja chat and tool-calling templates required by OpenCode and Orca. |
| **Context and slots** | `-c 16384 -np 1` | One chat slot with 16,384 tokens shared by history, tool schemas, input, and output. |
| **CPU/GPU placement** | `--cpu-moe -ngl auto` | Keep MoE experts in host memory and let `llama.cpp` place other layers on the GPU. |
| **Model loading** | `--load-mode mmap --lazy-mode on` | Memory-map the GGUF shards and read rows of the large per-layer embedding table on demand. |
| **CPU threads** | `-t 6 -tb 6` | Use six CPU threads for generation and prompt processing. |
| **Prompt batching** | `-b 256 -ub 128 -fa auto` | Use batches up to 256 tokens, microbatches up to 128, and automatic Flash Attention selection. |
| **Reasoning** | `--reasoning off` | Keep routine agent tool calls and edits fast instead of spending tokens on long chain-of-thought. |

## Reference machine

| Component | Specification |
| --- | --- |
| **GPU** | NVIDIA GeForce RTX 3060 Ti, 8 GiB VRAM |
| **CPU** | AMD Ryzen 5 5600X, 6 cores and 12 threads |
| **RAM** | 48 GB on the Windows host, about 23 GiB visible to WSL2 |
| **OS** | Ubuntu 24.04.5 LTS on WSL2, x86-64 |
| **Runtime** | `llama.cpp` `b13024`, Ubuntu x64 CUDA 12.8 build |
| **Model** | `ggml-org` Qwen4-35B-A3B `Q4_K_M`, GGUF revision `d41263c` (~32.9 GB across three shards, plus optional 1.09 GB `Q4_0` MTP draft) |

## Repository layout

| Path | Responsibility |
| --- | --- |
| [`opencode.json`](opencode.json) | Default local-only OpenCode provider, `qwen4` model limits, compaction, and `yellow-coder` default |
| [`.opencode/agents/`](.opencode/agents/) | Default local Ranger definitions (`yellow-coder.md` and `silver-scout.md`) |
| [`examples/hybrid-opencode/`](examples/hybrid-opencode/) | Full 9-Ranger hybrid templates (`red-lead` through `white-final`) |
| [`AGENTS.md`](AGENTS.md) | Shared workspace conventions and 16K context guidelines for all Rangers |
| [`workbench/`](workbench/) | Local Command Center: verified downloads, `llama-server` launcher, `bench`, `context-check`, and global `install-opencode` |
| [`tests/`](tests/) | Unit tests for serving benchmark metrics, SSE parsing, VRAM sampling, and tool-call checks |
| [`docs/`](docs/) | Agent Rangers guide ([`agents.md`](docs/agents.md)), measured results ([`results.md`](docs/results.md)), and SVG charts |
| `.local/` | Git-ignored model weights, runtimes, and local logs |
