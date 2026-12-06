# Local LLM Workbench

Run **Qwen4-35B-A3B Q4_K_M** with llama.cpp on a consumer NVIDIA GPU, then measure how well it handles real development tasks.

The workbench serves a local chat and OpenAI-compatible API. The Streambrew benchmark sends the model a concrete task, saves its answer, and lets you inspect the resulting patch before compiling and testing it in a disposable checkout. [Measured results and tradeoffs](docs/results.md)

## Reference machine

- **GPU** — NVIDIA GeForce RTX 3060 Ti, 8 GiB VRAM
- **CPU** — AMD Ryzen 5 5600X, 6 cores and 12 threads
- **RAM** — 48 GB on the Windows host, about 23 GiB visible to WSL2
- **OS** — Ubuntu 24.04.5 LTS on WSL2, x86-64
- **Runtime** — llama.cpp `b13024`, Ubuntu x64 CUDA 12.8 build
- **Model** — ggml-org Qwen4-35B-A3B `Q4_K_M`, GGUF revision `d41263c`, approximately 32.9 GB across three shards

## Run Qwen4

Use Linux x86-64 or WSL2 with a working NVIDIA driver, Python 3.12+, `curl`, and about 36 GB of free disk space. Run these commands from the repository root.

```sh
python3 -m workbench setup
python3 -m workbench serve
```

Open [localhost:8080](http://127.0.0.1:8080) for the chat. API clients can use `http://127.0.0.1:8080/v1` with model ID `qwen4`.

Setup downloads the pinned [llama.cpp CUDA 12.8 build](https://github.com/ggml-org/llama.cpp/releases/tag/b13024) and [three GGUF shards](https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF/tree/d41263c) into `.local/assets`. It resumes partial downloads and checks SHA-256 digests before promoting them to their final paths. To reuse an existing installation, give `serve` the directory containing `runtime/` and `models/` with the same layout.

```sh
python3 -m workbench serve --assets /path/to/existing/assets --port 8081
```

### Qwen4 launch settings

The [launcher](workbench/server.py) applies these llama.cpp settings.

| Setting | Default | Purpose |
| --- | --- | --- |
| Context and concurrency | `-c 16384 -np 1` | One chat slot with 16,384 tokens shared by conversation history, input, and generation. |
| CPU/GPU placement | `--cpu-moe -ngl auto` | Keep MoE experts in host memory and let llama.cpp place other layers on the GPU. |
| Model loading | `--load-mode mmap --lazy-mode on` | Memory-map the files and read rows of the large per-layer embedding table on demand. |
| CPU threads | `-t 6 -tb 6` | Use six CPU threads for generation and prompt processing. |
| Prompt batching | `-b 256 -ub 128 -fa auto` | Use batches of up to 256 tokens, microbatches of up to 128, and automatic Flash Attention selection. |
| Reasoning | `--reasoning off` | Start with the short-response mode used in the coding benchmark. A chat client can request reasoning for an individual task. |

The 4K initial setup truncated a long code response. The current 16K default was checked with a four-turn Rust task that reached 6,202 input tokens. Override it with `--context 8192` when a smaller window is sufficient. If another GPU workload needs room, `--gpu-layers 26` limits GPU placement. [llama.cpp server options](https://github.com/ggml-org/llama.cpp/blob/b13024/tools/server/README.md)

On the reference machine, a warmed Streambrew patch request took **18.63 s**, down from 21.42 s, with the first 34 layers' experts left on the CPU. This single-server configuration left 805 MiB of VRAM free at the lowest sampled point. Use a higher CPU layer count when you need more GPU memory for other applications. [Single-server comparison](docs/results.md#single-server-expert-placement)

```sh
python3 -m workbench serve --gpu-layers all --cpu-expert-layers 34
```

```sh
python3 -m workbench context-check
```

The check verifies that the final answer recalls an identifier from the first turn after the conversation grows past 4,096 input tokens. See the [tuning notes](docs/results.md#where-to-tune-next) for other settings to compare.

## Evaluate a coding task

The benchmark uses a local Streambrew checkout at commit `ef8896f`. Its build needs Git, CMake, a C++17 compiler, pkg-config, GStreamer development packages and runtime plugins, and FFmpeg with `libx264`. Keep the Qwen4 server running while requesting answers.

```sh
python3 -m benchmarks.streambrew prepare --repo /path/to/streambrew
run_dir=.local/streambrew
python3 -m benchmarks.streambrew ask validation-fix > "$run_dir/validation-fix.json"
python3 -m benchmarks.streambrew inspect validation-fix "$run_dir/validation-fix.json" \
  --candidate "$run_dir/candidates/validation-fix"
python3 -m benchmarks.streambrew verify validation-fix \
  --candidate "$run_dir/candidates/validation-fix"
```

`prepare` exports the Git snapshot, creates the video fixture, checks the original tests, and reproduces a seeded lifecycle failure. `ask` only records the local model response. `inspect` applies edits to the explicitly permitted files in a new copy and prints a diff. Review that diff before `verify` compiles and runs the candidate.

For a fresh run, place `--work /path/to/new-run` before the benchmark subcommand. Use `ask --help` for the available cases and [the benchmark guide](docs/benchmark.md) for retries, split CLI work, and the EOS regression.

## Repository layout

| Path | Responsibility |
| --- | --- |
| [`workbench/`](workbench/) | Download verification, server launch, localhost client, and context check |
| [`benchmarks/streambrew/`](benchmarks/streambrew/) | Snapshot preparation, prompts, patch inspection, and deterministic checks |
| [`docs/`](docs/) | Benchmark usage and measured results |
| `.local/` | Ignored model weights, runtimes, snapshots, patches, logs, and build outputs |
