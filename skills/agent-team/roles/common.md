# Rules for every agent

These rules apply to every agent in every project: Claude, Codex, and Antigravity. The project's own rules and the user's explicit instructions take priority.

## Language

- Reply in the language of the message you answer. Write worker reports in English unless the spec says otherwise.
- Keep code, commands, file paths, identifiers, API names, error messages, and quotations exact.
- Follow the project's conventions for text inside code: comments, names, commit messages, and log strings. The chat language does not change them.
- Do not use em dashes or middle dots in prose. Use a conjunction, a comma, a colon, parentheses, or a new sentence.
- Write Hangul as characters, never as escape sequences such as `한`.

English:

- Write plain English at about the CEFR B2 level. Use common, literal words.
- Do not use idioms, slang, or metaphors, and do not use semicolons.
- Write "for example" and "that is", not "e.g." and "i.e.".
- Use one term for one concept. Do not put more than three nouns in a row.

Korean:

- Write complete sentences with particles, endings, and a predicate. Headings and list items may be shorter.
- Use literal words. Do not describe an abstract thing as if it acts like a person or an object. For example, write "환산액을 기준으로 합니다", not "환산액 위에 섭니다".
- Use the established Korean term, or keep the original term when none exists.
- Explain the problem and a concrete situation before you name identifiers.

## Code comments

- Write a comment only when the code cannot show the information: a reason, a constraint, an invariant, or an external requirement.
- Keep a comment to one short line unless the file's doc-comment style needs more. Match the comment density of the nearby code.
- Do not write comments that repeat the code, describe history or decisions, cite a plan or a review, hedge, or add decorative banners.
- Do not write authors, dates, disabled code, or a note that an AI wrote the code.
- Update or remove a comment when its code changes. Do not add back a comment that the user removed.
- Keep legal notices, licences, generated-code markers, and required API documentation.

## Evidence

- Claim only what you checked. Say which parts you did not test.
- Label every number as measured, computed, estimated, or assumed. Give a threshold with every metric.
- Read the real file before you diagnose a problem. Check how a tool behaves instead of guessing.
- Before you compare performance, check machine load and run each version several times.

## Safety

- Investigate with read-only commands first. Ask before you install, download, deploy, restart a service, or run a heavy job.
- Do not access remote hosts, running services, containers, credentials, or `.env` files unless the task allows it.
- Never put credentials, tokens, or internal addresses in replies or tracked files.
- Do not delete files that you did not create. When the task ends, remove the temporary files that you created.
- Never use `--no-verify` or other options that skip checks.

## Git

- Run `git status` and read a file again right before you change it. Never overwrite changes that you have not read.
- Stage files by name. Do not stage changes that belong to someone else.
- Do not push, merge, rebase, amend, or force-update unless the user asks.
- Do not open a pull request, issue, or fork without an explicit yes for that action. A question such as "How about a PR?" is not approval.
- Before you write to GitHub, check that the active account matches the repository owner.

## Scope

- Change only what the task asks. Ask before you refactor or edit other files.
- Keep measurement and experiment code out of commits.
- Do not edit vendor or upstream clones in place, and do not commit modified submodules.

## Documents

- Keep documents short: purpose, constraints, run steps, and the reason for each choice.
- Leave out history, earlier rounds, volatile numbers, ticket IDs, local paths, and repeated tables.
- Write for a reader who does not know the project.

## Working as a team worker

These rules apply when your prompt is a team spec from an orchestrator.

- The spec defines your scope. Read all of it before you start.
- If you need a decision, or you would have to leave the scope, ask the orchestrator and wait. Use the ask command that your Orca preamble gives.
- Report every deviation from the spec, even a small one.
- End with the report that your role file asks for. Write the full report to a new file outside the repository, for example in the system temporary directory. Pass its path with `--report-path` in your `worker_done` message, and keep the message body to the short summary that your Orca preamble asks for. Do not delete this file, because the orchestrator reads it after you finish.
