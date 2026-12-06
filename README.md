# Local LLM Workbench

Run **Qwen4-35B-A3B Q4_K_M** with llama.cpp on a consumer NVIDIA GPU, then measure how well it handles real development tasks. The reference machine has an RTX 3060 Ti with 8 GiB VRAM and runs Ubuntu under WSL2.

The workbench serves a local chat and OpenAI-compatible API. The Streambrew benchmark sends the model a concrete task, saves its answer, and lets you inspect the resulting patch before compiling and testing it in a disposable checkout. [Measured results and tradeoffs](docs/results.md)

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

Serving defaults to one request at a time and a 16,384-token context. The launcher memory-maps the GGUFs, keeps expert weights on the CPU, and loads the large per-layer embedding table on demand. Use `--context 8192` to lower the context budget or `--gpu-layers 26` to reduce GPU placement. The prompt and generated response share the configured context.

```sh
python3 -m workbench context-check
```

The check sends four turns of Rust-oriented text and verifies that the final answer recalls an identifier from the first turn with more than 4,096 input tokens. It checks long-context behavior. The C++ benchmark below measures patch quality separately.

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
