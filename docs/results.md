# Reference results

The development tasks used a single 4,096-token slot with thinking disabled. The long-context check used a separate 16,384-token slot. The [reference machine and launcher defaults](../README.md#reference-machine) describe the hardware and software used below.

## Serving

| Probe | First visible output | Decode speed |
| --- | ---: | ---: |
| First Korean CI summary, 82 input tokens | 7.44 s | 17.1 tokens/s |
| Two warm runs with prompt caching disabled | 1.09–1.19 s | 25.7–26.0 tokens/s |

The original server reached 4,095 tokens and truncated a long Rust answer. A separate 16K server completed a four-turn test with 6,202 input tokens and retained the first-turn identifier. It reused 4,135 cached tokens on the last turn. The server ran with 26 GPU layers alongside the original server, so its measured speed reflects that configuration.

A later Rust KV cache generation used high reasoning effort. The server reported 9,505 generated tokens, 22.9 tokens/s, and 439 seconds of prompt processing plus decoding. The resulting library failed to compile. Track build and test results alongside elapsed time when deciding how much reasoning to spend on a coding task.

## Single-server expert placement

Both prior server instances were stopped. The GPU had 6,863 MiB free before loading a model. Each configuration ran alone with a 16K context, one slot, six CPU threads, `-ngl all`, and reasoning and prompt caching disabled. We used the same Streambrew validation-fix request throughout. The first request warmed each server, followed by three timed requests. Every timed request processed 1,482 input tokens, generated 240 output tokens, and produced the same patch. That patch passed all three CTests.

| Expert placement | First token, median | Prefill, median | Decode, median | Total, median | Minimum free VRAM |
| --- | ---: | ---: | ---: | ---: | ---: |
| All experts on CPU | 12.37 s | 119.84 tok/s | 26.42 tok/s | 21.42 s | 3,406 MiB |
| First 38 layers' experts on CPU | 11.92 s | 124.37 tok/s | 27.09 tok/s | 20.35 s | 2,530 MiB |
| First 36 layers' experts on CPU | 11.33 s | 130.89 tok/s | 28.18 tok/s | 19.81 s | 1,676 MiB |
| First 34 layers' experts on CPU | 10.61 s | 139.78 tok/s | 29.90 tok/s | 18.63 s | 805 MiB |

The 34-layer setting cut response time by 13% for this request. The 36-layer setting cut it by 7.5% and left 871 MiB more GPU memory free. These figures describe warmed runs for one prompt on this machine.

## Where to tune next

1. **Use one server for steady-state comparisons.** The original 8080 instance and temporary 8081 context-check instance left 818 MiB free on the GPU when sampled together. Use one server and one slot when comparing request latency.
2. **Choose expert placement for the available VRAM.** `--cpu-expert-layers 34` was fastest here. Use `36` when sharing the GPU. The launcher translates the count to llama.cpp's `--n-cpu-moe N`, which keeps the first `N` layers' experts on the CPU. The table estimates model, context, and compute buffers from the pinned GGUF using `llama-fit-params --fit-print on`, `-ngl all`, and the reference batch settings. Check free VRAM at launch before widening GPU placement. [llama.cpp placement options](https://github.com/ggml-org/llama.cpp/blob/b13024/tools/server/README.md)

   | Expert placement | Estimated VRAM | Increase from all experts on CPU |
   | --- | ---: | ---: |
   | `--cpu-moe` | 3,212 MiB | — |
   | `--n-cpu-moe 38` | 4,076 MiB | 864 MiB |
   | `--n-cpu-moe 36` | 4,940 MiB | 1,728 MiB |
   | `--n-cpu-moe 34` | 5,804 MiB | 2,592 MiB |
   | `--n-cpu-moe 32` | 6,668 MiB | 3,456 MiB |

3. **Match generation effort to the task.** For a small patch, supply the target file and acceptance test, request the change only, and feed compiler failures back in a short follow-up. Compare reasoning settings using time to a passing test and the number of generated tokens. For long chats, preserving the unchanged prompt prefix allows the server to reuse its cache on follow-up turns.
4. **Tune prefill and speculation separately.** Compare `-b 512 -ub 256` with the baseline for longer prompts, then try MTP with the matching draft sidecar if VRAM permits. The published MTP speedup was measured on an Apple M5. Decode speed and draft acceptance still need to be measured on the RTX 3060 Ti. [Qwen4 launch notes](https://huggingface.co/blog/qwen4#llama-cpp)

If warm requests still show sustained swap-in or swap-out in `vmstat 1`, compare the single-server run with more WSL memory. The host has 48 GB and WSL2 currently sees about 23 GiB. Additional guest memory can keep more mapped weights resident when there is paging pressure.

Keep prompt, reasoning effort, output cap, and cache conditions fixed when comparing hardware settings. Record time to first token, decode tokens/s, free VRAM, and whether the generated patch passes. The memory estimates help choose candidates before restarting a server. The measured timings above come from the separate single-server test.

## Development tasks

The exercises ran on an exported Streambrew snapshot. The original checkout was used as the source for the snapshot. Qwen4 generated the candidate edits. The evaluator defined the tasks, ran checks, and supplied feedback.

| Task | Result |
| --- | --- |
| Diagnose a real CTest failure | The first answer was truncated. A shorter second answer identified that validation ran after the one-shot state transition. |
| Fix the one-file regression | First patch applied in 22 seconds of model time. All three existing CTests passed. |
| Generate a C++ scope guard test | The first response was too long. The next response failed to compile. With compiler feedback, the third passed on the original and detected all three intentional mutations. |
| Add a two-file CLI feature | The combined task repeatedly failed or truncated. Splitting the parser and callback wiring, then providing targeted feedback, produced a candidate that passed the existing suite and all 21 CLI checks. The split requests took about 150 seconds of model time. |
| Read source and draft docs | Free exploration consumed six calls without a final answer. Directing the model to two complete declaration ranges produced a draft in 35 seconds. It named `request_stop()` correctly and still omitted two behavior details. |
| Review EOS ordering | It flagged buffered frame loss in 13 seconds. The mutated build passed the existing suite. A focused test delivered 5/5 frames on the original and 0/5 on the mutation. |

The benchmark commands package these checks for repeatable runs. Prompts and request limits have been organized for reuse, so a replay can produce different wording, timings, and outcomes. This reference run covers one C++ project. It does not estimate cloud spending, agent-wide success rates, or performance on unrelated workloads.
