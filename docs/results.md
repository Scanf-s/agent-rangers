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

## Prompt batching and multi-token prediction

The follow-up used the same request, single 16K slot, and warm-up protocol. The server used `--cache-ram 512 --ctx-checkpoints 2`. Prompt caching and reasoning were disabled for each timed request. Every run produced the same 240-token patch as the expert-placement comparison. MTP used a Q4_0 draft model on the GPU, up to three draft tokens, and a draft microbatch of 128 tokens. It kept the first 36 layers' experts on the CPU to make room for the draft buffers. [Pinned draft model](https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF/blob/d41263c/mtp-Qwen4-35B-A3B-Q4_0.gguf)

| Expert layers on CPU | Batch / microbatch | MTP | First token, median | Prefill, median | Decode, median | Total, median | Minimum free VRAM |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 34 | 256 / 128 | Off | 11.01 s | 134.68 tok/s | 29.90 tok/s | 19.16 s | 569 MiB |
| 34 | 512 / 256 | Off | 6.80 s | 218.02 tok/s | 30.16 tok/s | 14.58 s | 628 MiB |
| 36 | 256 / 128 | On | 11.45 s | 129.47 tok/s | 37.63 tok/s | 17.80 s | 600 MiB |
| 36 | 512 / 256 | On | 6.85 s | 216.38 tok/s | 37.37 tok/s | 13.28 s | 746 MiB |

Doubling the batch and microbatch cut time to first token by 38% and total latency by 24% at the same expert placement. The combined profile cut total latency by 31% from the follow-up baseline and accepted 160 of 237 draft tokens (68%) in each timed run. Each run of the combined profile produced the patch that passed all three CTests. The first three configurations had 6,683 MiB free before the series began. The combined profile was measured in a second series with 6,422 MiB free before launch. Minimum free VRAM includes other host GPU usage, which varied during sampling.

On the combined profile, the same 6,104-token Rust follow-up correctly recalled the initial tracking ID in both runs. The request with `cache_prompt=true` reused 4,076 tokens and took 7.21 s. With caching disabled, the server processed all 6,104 input tokens and took 22.72 s. This was one paired check on an unchanged conversation prefix.

To reproduce the combined server settings with the workbench launcher, set the cache limits through llama.cpp's environment variables.

```sh
LLAMA_ARG_CACHE_RAM=512 LLAMA_ARG_CTX_CHECKPOINTS=2 \
  python3 -m workbench serve --gpu-layers all --cpu-expert-layers 36 \
  --batch-size 512 --microbatch-size 256 --mtp
```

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
4. **Tune the batch for your prompt size.** The [follow-up comparison](#prompt-batching-and-multi-token-prediction) measures prompt batching and optional MTP on the 3060 Ti. When changing either setting, recheck VRAM and latency at the longest prompt you expect to use.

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
