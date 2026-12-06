# Reference results

These measurements came from Qwen4-35B-A3B Q4_K_M, llama.cpp b13024, a Ryzen 5 5600X, and an RTX 3060 Ti with 8 GiB VRAM. The host had 48 GB RAM. WSL2 exposed 23 GiB to the server. The development tasks used a single 4,096-token slot with thinking disabled. The long-context check used a separate 16,384-token slot.

## Serving

| Probe | First visible output | Decode speed |
| --- | ---: | ---: |
| First Korean CI summary, 82 input tokens | 7.44 s | 17.1 tokens/s |
| Two warm runs with prompt caching disabled | 1.09–1.19 s | 25.7–26.0 tokens/s |

The original server reached 4,095 tokens and truncated a long Rust answer. A separate 16K server completed a four-turn test with 6,202 input tokens and retained the first-turn identifier. It reused 4,135 cached tokens on the last turn. The server ran with 26 GPU layers alongside the original server, so its measured speed reflects that configuration.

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
