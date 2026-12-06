# Streambrew benchmark

The benchmark runs against a local checkout at commit `ef8896fd6df1b4e0528a0c6a27417549be834a1b`. It exports the commit into an independent directory and generates a small silent H.264 fixture. It also verifies that its deliberately seeded bug causes a real CTest failure before asking the model to fix it.

See the [README](../README.md#evaluate-a-coding-task) for prerequisites and the first patch walkthrough. The default run directory is `.local/streambrew`. Case inputs are saved as JSON in its `jobs/` directory, so each prompt can be inspected before making an API call.

| Case | Evaluation |
| --- | --- |
| `diagnosis` | Identify the state transition that caused the observed CTest failure. Compare the explanation with the source and test output. |
| `validation-fix` | Restore the lifecycle invariant and run the full suite. Only `frame_pipeline.cpp` can change. |
| `scope-exit-test` | Compile the generated C++ test with `NDEBUG`. It must pass against the original helper and fail against each of three deliberate mutations. |
| `frame-limit` | Add `--max-frames` to the demo. Check the original suite and 21 CLI invocations, including invalid input, stopping at the limit, and early EOS. |
| `frame-limit-parser` and `frame-limit-main` | Request the same feature in two steps with a shared interface. Inspect and verify them as `frame-limit-split`. |
| `api-docs` | Let the model request bounded read-only ranges of two headers. Compare API names, behavior, and citations with the tool results. |
| `eos-review` | Ask the model to review a patch that changes the ordering of EOS detection and buffer draining. A separate command reproduces the frame loss. |

## Use verification feedback

Read the output or build log, take the relevant error excerpt, and save it as a text file inside `.local/`. Pass it with the original case so the repair request preserves the initial requirements.

```sh
run_dir=.local/streambrew
python3 -m benchmarks.streambrew ask validation-fix --feedback "$run_dir/feedback.txt" \
  > "$run_dir/validation-fix-retry.json"
python3 -m benchmarks.streambrew inspect validation-fix "$run_dir/validation-fix-retry.json" \
  --candidate "$run_dir/candidates/validation-fix-retry"
```

A response that reaches its output limit is rejected at inspection. Use a smaller task or request shorter edits before retrying. Each candidate gets a new directory, so previous attempts remain available for comparison.

## Split the CLI feature

```sh
run_dir=.local/streambrew
python3 -m benchmarks.streambrew ask frame-limit-parser > "$run_dir/parser.json"
python3 -m benchmarks.streambrew ask frame-limit-main > "$run_dir/main.json"
python3 -m benchmarks.streambrew inspect frame-limit-split "$run_dir/parser.json" "$run_dir/main.json" \
  --candidate "$run_dir/candidates/frame-limit-split"
python3 -m benchmarks.streambrew verify frame-limit-split \
  --candidate "$run_dir/candidates/frame-limit-split"
```

## Prove the EOS review finding

```sh
python3 -m benchmarks.streambrew verify-review
```

This applies the review mutation to a fresh copy and verifies the existing tests still pass. It then runs the focused test against both builds. The original delivers all five queued frames after the EOS signal. The mutated build delivers zero.

`prepare.log`, each candidate's `*-checks/verify.log`, and `eos-review.log` hold the deterministic checks. Model JSON records include request time, token usage, finish reason, and any source ranges returned by tools. [Reference run](results.md)
