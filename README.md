# Local LLM Workbench

Run **Qwen4-35B-A3B Q4_K_M** locally with `llama.cpp` on a consumer NVIDIA GPU, then evaluate how well it handles real C++ development tasks.

[Quick start](#quick-start) | [Performance and VRAM tuning](#performance-and-vram-tuning) | [Evaluate a coding task](#evaluate-a-coding-task) | [Reference machine](#reference-machine) | [Repository layout](#repository-layout)

## At a glance

| Item | Details |
| --- | --- |
| **Model** | `Qwen4-35B-A3B` (`Q4_K_M`, ~32.9 GB across three GGUF shards, revision `d41263c`) |
| **Runtime** | Pinned `llama.cpp` `b13024` (Ubuntu x64, CUDA 12.8), served with a local chat UI and OpenAI-compatible API |
| **Reference GPU** | NVIDIA GeForce RTX 3060 Ti (8 GiB VRAM) on Ubuntu 24.04.5 LTS (WSL2) |
| **Default context** | 16,384 tokens, 1 slot, MoE experts kept in host RAM (`--cpu-moe`) |
| **Measured patch speed** | **13.28 s** median and 37.37 tok/s decode with a 512-token batch and MTP, down from 19.16 s in the follow-up comparison |
| **Full findings** | [Measured results and tradeoffs](docs/results.md) |

## How it works

The repository has two parts: a **local model server** (`workbench`) and a **review-gated coding benchmark** (`benchmarks.streambrew`).

```mermaid
flowchart LR
    subgraph Serving["1. Local model server (workbench)"]
        S1["setup: download and verify SHA-256"] --> S2["serve: llama-server (GPU + CPU MoE)"]
        S2 --> S3["Chat UI (127.0.0.1:8080)"]
        S2 --> S4["OpenAI API (/v1, model: qwen4)"]
    end

    subgraph Bench["2. Streambrew benchmark (benchmarks.streambrew)"]
        B1["prepare: snapshot and fixture"] --> B2["ask: save JSON response"]
        B2 --> B3["inspect: patch copy and diff"]
        B3 --> B4{"Review diff"}
        B4 --> B5["verify: build and CTest"]
    end

    S4 -.-> B2
```

## Quick start

### Prerequisites

- **OS:** Linux x86-64 or WSL2 with a working NVIDIA driver
- **Tools:** Python 3.12+ and `curl`
- **Disk space:** About 36 GB free (runtime archives plus three model shards)

### 1. Download assets and start the server

Run these commands from the repository root:

```sh
python3 -m workbench setup
python3 -m workbench serve
```

- **Local chat UI:** [http://127.0.0.1:8080](http://127.0.0.1:8080)
- **OpenAI-compatible API:** `http://127.0.0.1:8080/v1` with model ID `qwen4`

`setup` downloads the pinned [llama.cpp CUDA 12.8 build](https://github.com/ggml-org/llama.cpp/releases/tag/b13024) and [three GGUF shards](https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF/tree/d41263c) into `.local/assets`. It resumes partial downloads and verifies SHA-256 digests before moving files into place.

### 2. Reuse existing assets or change the port (optional)

If you already downloaded the files elsewhere, point `serve` to a directory that contains `runtime/` and `models/` in the same layout:

```sh
python3 -m workbench serve --assets /path/to/existing/assets --port 8081
```

### 3. Verify long-context recall (optional)

While the server is running, verify that the 16K context window keeps earlier instructions intact:

```sh
python3 -m workbench context-check
```

This four-turn Rust check grows past 4,096 input tokens (6,202 input tokens on the reference run) and confirms that the final response recalls an identifier from the first turn.

## Performance and VRAM tuning

On an 8 GiB GPU, keeping all MoE experts on the CPU leaves generous VRAM headroom. Moving the experts of later layers onto the GPU speeds up both prompt processing and decoding at the cost of VRAM.

The chart shows the initial comparison with the default batch and MTP off.

![Single-server expert placement on RTX 3060 Ti](docs/assets/expert-placement.svg)

### Choose a launch command

Pick a preset based on how much GPU memory you want to keep free for other applications. Measured figures come from a warmed Streambrew `validation-fix` request (1,482 input tokens, 240 output tokens) on the reference RTX 3060 Ti.

| Goal | Command | Median latency | Decode speed | Min free VRAM |
| --- | --- | ---: | ---: | ---: |
| **Safe default** (all experts on CPU) | `python3 -m workbench serve` | 21.42 s | 26.42 tok/s | 3,406 MiB |
| **Shared GPU** (balanced) | `python3 -m workbench serve --gpu-layers all --cpu-expert-layers 36` | 19.81 s (-7.5%) | 28.18 tok/s | 1,676 MiB |
| **Dedicated GPU** | `python3 -m workbench serve --gpu-layers all --cpu-expert-layers 34 --batch-size 512 --microbatch-size 256` | 14.58 s | 30.16 tok/s | 628 MiB |

For the fastest measured profile, download the optional 1.09 GB MTP draft and start the server with the larger batch. The draft proposes up to three tokens for the main model to verify. Keeping the first 36 layers' experts on the CPU makes room for the draft. This profile delivered **13.28 s** median latency at **37.37 tok/s** decode with a minimum of **746 MiB** free VRAM during the run.

```sh
python3 -m workbench setup --mtp
python3 -m workbench serve --gpu-layers all --cpu-expert-layers 36 \
  --batch-size 512 --microbatch-size 256 --mtp
```

If you need a smaller context window or more room for another GPU workload, pass `--context 8192` or `--gpu-layers 26`. See the [expert placement comparison](docs/results.md#single-server-expert-placement) and the [batching and MTP comparison](docs/results.md#prompt-batching-and-multi-token-prediction) for measurement conditions.

### Default llama.cpp settings

The [launcher](workbench/server.py) starts `llama-server` with these defaults. For full flag descriptions, see the [llama.cpp server options](https://github.com/ggml-org/llama.cpp/blob/b13024/tools/server/README.md).

| Area | Default flags | Purpose |
| --- | --- | --- |
| **Context and slots** | `-c 16384 -np 1` | One chat slot with 16,384 tokens shared by history, input, and output. (The earlier 4K setup truncated a long code answer.) |
| **CPU/GPU placement** | `--cpu-moe -ngl auto` | Keep MoE experts in host memory and let `llama.cpp` place other layers on the GPU. |
| **Model loading** | `--load-mode mmap --lazy-mode on` | Memory-map the GGUF shards and read rows of the large per-layer embedding table on demand. |
| **CPU threads** | `-t 6 -tb 6` | Use six CPU threads for generation and prompt processing. |
| **Prompt batching** | `-b 256 -ub 128 -fa auto` | Use batches up to 256 tokens, microbatches up to 128, and automatic Flash Attention selection. |
| **Reasoning** | `--reasoning off` | Start in the short-response mode used in the coding benchmark. Clients can request reasoning per task. |

## Evaluate a coding task

The Streambrew benchmark isolates every step so you can inspect the exact diff before compiling or executing any model-generated code.

```mermaid
flowchart LR
    P["1. prepare: snapshot and seeded bug"] --> A["2. ask: query local Qwen4"]
    A --> I["3. inspect: patch copy and print diff"]
    I --> R{"Human diff review"}
    R -->|Approved| V["4. verify: build and run CTests"]
    R -->|Retry with feedback| A
```

### Benchmark prerequisites

- Keep the local Qwen4 server running (`python3 -m workbench serve`).
- Have a local Streambrew checkout at commit `ef8896f`.
- Install Git, CMake, a C++17 compiler, `pkg-config`, GStreamer development packages and runtime plugins, and FFmpeg with `libx264`.

### Run the first task (`validation-fix`)

```sh
# 1. Export a clean snapshot, build baseline tests, and verify the seeded failure
python3 -m benchmarks.streambrew prepare --repo /path/to/streambrew

run_dir=.local/streambrew

# 2. Request a patch from the local model (does not modify any source files)
python3 -m benchmarks.streambrew ask validation-fix > "$run_dir/validation-fix.json"

# 3. Apply edits only to permitted files in a disposable copy and print the diff
python3 -m benchmarks.streambrew inspect validation-fix "$run_dir/validation-fix.json" \
  --candidate "$run_dir/candidates/validation-fix"

# 4. After reviewing the diff, build the candidate and run the CTest suite
python3 -m benchmarks.streambrew verify validation-fix \
  --candidate "$run_dir/candidates/validation-fix"
```

### What each stage does

| Command | Action | Outputs in `.local/streambrew/` |
| --- | --- | --- |
| `prepare` | Exports commit `ef8896f`, creates the video fixture, verifies baseline tests, and reproduces a seeded lifecycle failure. | `base/`, `validation-regression/`, `jobs/*.json`, `prepare.log` |
| `ask` | Calls the local server and prints the recorded JSON response (no files are patched). | Saved JSON response (for example `validation-fix.json`) |
| `inspect` | Copies the snapshot, applies edits only to explicitly allowed files, and prints the diff for review. | `candidates/<name>/` |
| `verify` | Compiles the inspected candidate and runs deterministic CTest checks. | `candidates/<name>-checks/verify.log` |

- **Start a separate run:** Place `--work /path/to/new-run` before the benchmark subcommand.
- **List available cases:** Run `python3 -m benchmarks.streambrew ask --help`.
- **Retries, split CLI work, and EOS review checks:** See [the benchmark guide](docs/benchmark.md) and [measured results](docs/results.md).

## Reference machine

| Component | Specification |
| --- | --- |
| **GPU** | NVIDIA GeForce RTX 3060 Ti, 8 GiB VRAM |
| **CPU** | AMD Ryzen 5 5600X, 6 cores and 12 threads |
| **RAM** | 48 GB on the Windows host, about 23 GiB visible to WSL2 |
| **OS** | Ubuntu 24.04.5 LTS on WSL2, x86-64 |
| **Runtime** | `llama.cpp` `b13024`, Ubuntu x64 CUDA 12.8 build |
| **Model** | `ggml-org` Qwen4-35B-A3B `Q4_K_M`, GGUF revision `d41263c` (~32.9 GB across three shards) |

## Repository layout

| Path | Responsibility |
| --- | --- |
| [`workbench/`](workbench/) | Download verification, server launch, localhost client, and context check |
| [`benchmarks/streambrew/`](benchmarks/streambrew/) | Snapshot preparation, prompts, patch inspection, and deterministic checks |
| [`docs/`](docs/) | Benchmark usage, measured results, and visualization assets |
| `.local/` | Git-ignored model weights, runtimes, snapshots, patches, logs, and build outputs |
