# Local LLM Workbench

Run **Qwen4-35B-A3B Q4_K_M** locally with `llama.cpp` on an 8 GiB consumer NVIDIA GPU, connect it to **OpenCode** and **Orca** as a daily coding agent, and measure throughput and VRAM usage.

[Quick start](#quick-start) | [Agent setup](#agent-setup-opencode-and-orca) | [Performance and VRAM tuning](#performance-and-vram-tuning) | [Reference machine](#reference-machine) | [Repository layout](#repository-layout)

## At a glance

| Item | Details |
| --- | --- |
| **Model** | `Qwen4-35B-A3B` (`Q4_K_M`, ~32.9 GB across three GGUF shards, revision `d41263c`) |
| **Runtime** | Pinned `llama.cpp` `b13024` (Ubuntu x64, CUDA 12.8) with `--jinja` tool-calling support and optional MTP draft |
| **Agent stack** | Local-only **OpenCode** setup ([`opencode.json`](opencode.json)), cloud + local hybrid templates ([`examples/hybrid-opencode/`](examples/hybrid-opencode/)), and **Orca Desktop** guide |
| **Reference GPU** | NVIDIA GeForce RTX 3060 Ti (8 GiB VRAM) on Ubuntu 24.04.5 LTS (WSL2) |
| **Best measured speed** | **13.28 s** median latency, **216.38 tok/s** prefill, **37.37 tok/s** decode, **746 MiB** min free VRAM (512 batch + MTP) |
| **Full measurements** | [Measured results and tuning notes](docs/results.md) |

## How it works

The workbench pairs a **local model server and profiler** (`workbench`) with a **checked-in local agent setup** (`opencode.json`, `.opencode/agents/`, `AGENTS.md`, and Orca Desktop).

```mermaid
flowchart LR
    subgraph Serving["1. Local model server (workbench)"]
        S1["setup: download and verify SHA-256"] --> S2["serve: llama-server (GPU + CPU MoE, --jinja)"]
        S2 --> S3["bench: tok/s, TTFT, VRAM, tool-call check"]
        S2 --> S4["OpenAI API (127.0.0.1:8080/v1, model: qwen4)"]
    end

    subgraph Agents["2. Coding agents (OpenCode + Orca)"]
        A1["OpenCode (opencode.json + AGENTS.md)"] --> A2["coder: scoped edits and tests"]
        A1 --> A3["reviewer: read-only exploration and review"]
        A4["Orca Desktop: Git worktrees"] -.-> A1
    end

    S4 --> A1
```

## Quick start

### Prerequisites

- **OS:** Linux x86-64 or WSL2 with a working NVIDIA driver
- **Tools:** Python 3.12+ and `curl` (plus [OpenCode](https://opencode.ai) and optional Orca Desktop for agent sessions)
- **Disk space:** About 36 GB free (about 37 GB with the optional 1.09 GB MTP draft model)

### 1. Download assets and start the server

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

## Agent setup (OpenCode and Orca)

I use local Qwen4 for targeted code exploration, small patches, and focused tests. For larger changes, a cloud agent defines the plan and reviews the diff and test results. OpenCode runs the local agents against a single 16K server on the reference 8 GiB GPU. Orca can give each task its own Git worktree.

```mermaid
flowchart LR
    E["1. Explore with reviewer (read-only)"] --> C["2. Implement small diff with coder"]
    C --> T["3. Run targeted tests (coder)"]
    T --> R["4. Review git diff with @reviewer"]
    R -->|Fix needed| C
```

### Start OpenCode

With `workbench serve` running in one terminal, launch OpenCode from the repository root:

```sh
opencode
```

OpenCode automatically reads [`opencode.json`](opencode.json), [`AGENTS.md`](AGENTS.md), and the custom agents in [`.opencode/agents/`](.opencode/agents/).

| Agent | File | Mode | Permissions | Role |
| --- | --- | --- | --- | --- |
| **`coder`** | [`.opencode/agents/coder.md`](.opencode/agents/coder.md) | `primary` (default) | File edits allowed, read-only Git and test commands allowed, other shell commands prompt | Make small, scoped patches and verify them with targeted unit tests |
| **`reviewer`** | [`.opencode/agents/reviewer.md`](.opencode/agents/reviewer.md) | `all` (`Tab` or `@reviewer`) | Read-only (`edit` and `bash` denied) | Explore codebases safely and review diffs by severity with file and line citations |

### Hybrid orchestration (cloud + local)

If you pair your local GPU with cloud frontier models, use the templates in [`examples/hybrid-opencode/`](examples/hybrid-opencode/) to keep orchestration, complex core logic, and final review in the cloud while offloading routine exploration and scoped edits to local Qwen4:

| Layer | Agents | Models and effort (with Claude fallback) |
| --- | --- | --- |
| **Orchestration** | `orchestrator` | `Claude 5.5 Opus (xhigh)` (fallback: `Gemini Neon high/xhigh`) |
| **Local fast path** | `local-explorer`, `local-coder` | **Local `Qwen4-35B-A3B`** (`--reasoning off`, 16K context, `-np 1`) |
| **Parallel / Docs / UI / Context** | `parallel-scout`, `ui-docs`, `architect-context` | **Gemini** `Hydrogen (low)`, `Carbon (medium/high)`, `Neon (high)` |
| **Complex core coding** | `coder` | `Claude 5.5 Sonnet (xhigh)` (fallback: `Gemini Neon/Carbon high`) |
| **Review gates** | `reviewer`, `final-reviewer` | `GPT 6.2 Sol (high)` and `GPT 6.2 Astra (high)` |

See [the hybrid orchestration guide](docs/agents.md#3-mode-2-hybrid-orchestration-cloud-and-local) for the routing diagram, two-failure local escalation rules, and Claude fallback details.

### Use with Orca Desktop

Open this repository in Orca and start OpenCode from a worktree terminal on the same host as `llama-server`. OpenCode uses the provider settings in that worktree. Keep one active local inference turn at a time because the server uses a single slot (`-np 1`). [Orca's OpenCode support](https://orca.dev/docs/agents/supported)

See the [verified OpenCode session](docs/agents.md#verified-opencode-session) for an example and the [agent guide](docs/agents.md#hybrid-handoff) for what I pass between local and cloud agents.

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
| **Tool calling** | `--jinja` | Keep Qwen4's native Jinja templates active for chat and tool calls. |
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
| [`opencode.json`](opencode.json) | Default local-only OpenCode provider, `qwen4` model limits, and `coder` agent |
| [`.opencode/agents/`](.opencode/agents/) | Default local OpenCode agent definitions (`coder.md` and `reviewer.md`) |
| [`examples/hybrid-opencode/`](examples/hybrid-opencode/) | Hybrid cloud + Gemini (Neon/Carbon/Hydrogen) + local Qwen4 agent templates with Claude fallback |
| [`AGENTS.md`](AGENTS.md) | Shared workspace conventions and 16K context guidelines for coding agents |
| [`workbench/`](workbench/) | Verified downloads, `llama-server` launcher, localhost client, `bench`, and `context-check` |
| [`tests/`](tests/) | Unit tests for serving benchmark metrics, SSE parsing, VRAM sampling, and tool-call checks |
| [`docs/`](docs/) | Agent setup guide ([`agents.md`](docs/agents.md)), measured results ([`results.md`](docs/results.md)), and chart assets |
| `.local/` | Git-ignored model weights, runtimes, and local logs |
