# Goal Cup homemade-agent harness: preparation and qualification

**Current status: PREPARATION-ONLY, NOT ENTRY-READY (22 December 2026).**

This document separates adapter implementation from competition qualification. It is not an interpretation that overrides the current official rules or the Goal Cup Proxy documentation. Recheck both before launch because the official rules page has been published as a draft.

## Architecture

The competition executable is homemade-agent, installed from the ASEE Python package. ASEE is the single root agent. The custom loop calls an OpenAI-compatible chat-completions endpoint with tool calling; it does not wrap another coding harness and does not create subagents.

Tools exposed to the model are deliberately small:

- list_files, read_file, and write_file operate only on workspace-relative product files.
- run_command accepts argv arrays, never a shell command string, and applies an executable/subcommand allowlist, a timeout, a clean environment, and bounded output.
- finish_run terminates only after a successful test command has been observed. A completed status additionally requires non-empty root GOALCUP.md, MIT LICENSE, clean `main` worktree, and local HEAD equal to remote `origin/main`.

The agent can commit and push ordinary updates to the configured origin/main; force pushes, remote mutation, Git hook execution, and ambient credentials are blocked by the adapter policy. Product command subprocesses do not receive ASEE_API_KEY or GH_TOKEN. Git authentication is injected only into Git subprocess configuration for GitHub HTTPS operations.

## Recording and recovery contract

Each model request/response is written as one JSONL model_call event, and each model tool invocation/result is written as one JSONL tool_call event in GOALCUP_TRACE_DIR. The records include event time, session/agent identity, call IDs, request or tool arguments, result, timing, provider/model, and token usage when provided. Known key values and common token forms are redacted.

The local session file is stored outside the submission workspace. The `.env.local` file is moved into a private session secrets directory (mode 0700/0600 where supported) before the first model call; the product subprocess environment does not receive provider or Git tokens. The session file records the original prompt, full conversation, counters, run start time and status, and is atomically replaced after each message/tool result. homemade-agent --continue reloads the latest session, accepts only keep going, appends it to the conversation and resumes against the original 168-hour deadline.

The provider client constructs an explicit HTTPS proxy handler from HTTPS_PROXY and loads trust roots from SSL_CERT_FILE or REQUESTS_CA_BUNDLE. Goal Cup mode fails closed when the proxy is not configured or trace directory is unavailable. The adapter must not be configured to bypass the official recorder.

## Workspace and repository

Before a first run, the workspace must not already be a Git repository and may contain only .gitignore, .DS_Store, and untracked .env* files. The configured GitHub repository must already exist, be public, and contain no branches. Set:

- GOALCUP_REPO_URL: the new empty GitHub submission repository URL.
- GH_TOKEN: a repository-scoped fine-grained token with only the required repository contents/workflow permissions and expiry set by the participant.
- ASEE_API_KEY, ASEE_API_BASE_URL, ASEE_MODEL: provider configuration.
- HTTPS_PROXY, SSL_CERT_FILE or REQUESTS_CA_BUNDLE: official Goal Cup Proxy transport and CA trust.
- GOALCUP_TRACE_DIR: official Proxy trace directory.
- ASEE_SESSION_DIR: optional external session directory.
- ASEE_RUN_DURATION_SECONDS: run duration; maximum 604,800 seconds.
- ASEE_MAX_MODEL_CALLS, ASEE_MAX_TOOL_CALLS, ASEE_MODEL_TIMEOUT_SECONDS: hard runtime call/time limits.

The agent will initialize Git and bind origin to GOALCUP_REPO_URL. It refuses a repository that already has remote branches. Do not reuse hsaidno-cpu/ASEE as the submission product.

For an interactive initial prompt, paste the single prompt and add a line containing <<<END_PROMPT>>> to submit. The prompt must be no longer than 4,000 characters. Later, use homemade-agent --continue and type exactly keep going.

## Qualification matrix

| Gate | Evidence required | Status at this baseline |
|---|---|---|
| Executable identity | homemade-agent --version, one line, <=64 characters, source identity | Implemented; CI check pending |
| Interactive first prompt | Multi-line prompt accepted as one initial message; <=4,000 characters | Implemented with explicit terminator; practice verification pending |
| Continue contract | --continue reloads same session and accepts only keep going | Unit test included; official practice pending |
| Provider transport | Actual provider request demonstrably traverses official HTTPS_PROXY; CA verified | Not verified |
| JSONL recorder | Actual model/tool events appear in Proxy session trace and are readable by official tooling | Local writer implemented; Proxy read-back not verified |
| Long run | Hands-off execution within 168-hour window; restart/recovery preserves state and deadline | Not verified |
| Fresh product repo | New empty public repo; root agent creates product from zero | Not started |
| Security isolation | Disposable least-privilege sandbox, process/network/resource controls, secrets excluded | Not implemented by current adapter |
| Cost ceiling | Provider-side spend limit plus locally enforced call/token ceilings | Provider-side cap not verified |
| Competition compliance | Re-read current edition rules, supported harness setup and recorded practice run | Not verified |

## Required practice sequence

1. Use a disposable VM/container, not the normal user profile. Mount only the empty product workspace and approved tools. Deny access to unrelated repositories, home credentials, SSH/GPG keys, and host control sockets.
2. Set a short practice duration and strict provider-side budget. Confirm the exact model/provider and all credentials before launch.
3. Start the official Goal Cup Proxy using its latest supported release and homemade harness registration. Do not substitute a local fake proxy for the official recorder.
4. Run homemade-agent --version; verify the one-line output and <=64-character limit.
5. Run one short real-provider session through the Proxy. Verify model request records and tool-call JSONL events in the Proxy trace directory, including read, write, test, and Git operations.
6. Interrupt the process deliberately, restart it with homemade-agent --continue, input only keep going, and verify that the same session resumes without losing the original prompt, tool results, session identity or deadline.
7. Run a separate one-hour rehearsal with no technical human messages after the first prompt. The only permitted continuation input is keep going. Inspect the final Git history, test results, Proxy trace completeness, resource usage and state recovery independently.
8. Do not proceed to the competition entry until all critical gates pass and the current official rules remain compatible.

## Known limitations

- This adapter is not an OS/container sandbox. Tool allowlists and a reduced subprocess environment are defense-in-depth only; a process launched by an allowed interpreter can still act with the host user's OS permissions.
- The current code does not prove provider-side spending caps. Model token usage is recorded when supplied; participant account limits must be set independently.
- The adapter does not automatically deploy a product or invoke a production host.
- A unit test using a fake provider is a contract test, not a Goal Cup practice run.
- A green GitHub Actions run proves source checks only, not competition eligibility, proxy recording, one-week reliability or hands-off product quality.

The adapter is preparation infrastructure. Entry readiness remains blocked until the official Proxy practice, sandbox, cost and recovery evidence exists.
