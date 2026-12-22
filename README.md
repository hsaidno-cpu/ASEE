# Autonomous System Evolution Engine (ASEE)

Evidence-driven autonomous software engineering and system evolution. ASEE converts a bounded goal into an architecture plan, discovers required capabilities, applies constrained source changes through an explicitly configured provider, runs protected verification, preserves failures, records evidence, proposes evolution, and creates reproducible artifacts.

> **Current engine baseline: 0.1.0-alpha.** The Goal Cup custom harness adapter is under qualification and is not yet an approved competition entry.

## Repository status

The executable Python package, local demo workspace, unit tests, and independent acceptance tests are included. The engine is runnable locally with Python 3.11+ and the standard library. A compatible external engineering provider is optional.

## What is implemented

| Capability | Implementation | Qualification boundary |
|---|---|---|
| Goal-to-architecture | Bounded rule-based architecture compiler | Heuristic compiler, not a formal architecture optimizer |
| Capability discovery | Explicit local capability inventory | Not an HSAR registration or host capability inventory |
| Autonomous engineering | OpenAI-compatible provider adapter and constrained file patch contract | Live provider execution requires a configured key and endpoint; not demonstrated by unit mocks |
| Self-testing | argv-based subprocess checks with timeout and output capture | Runs with the invoking OS user's permissions; not an OS sandbox |
| Failure recovery | Bounded verification/retry loop | Source repair requires a provider |
| Evidence ledger | Local SQLite append-only triggers and SHA-256 hash chain | Tamper-evident, not administrator-proof or externally signed |
| Reproducible packaging | Stable source manifest and deterministic tar.gz packaging | Cross-platform qualification remains |
| Goal Cup harness | homemade-agent, tool-calling loop, crash-recoverable session, model/tool JSONL recorder | Preparation code only until official Proxy practice run, hands-off recovery and sandbox acceptance pass |

## Quick start

    python -m venv .venv
    python -m pip install -e .
    asee init ./my-workspace --title "Example product" --goal "Build a small service with a health endpoint"
    asee plan ./my-workspace
    asee run ./my-workspace
    asee verify-ledger ./my-workspace
    asee report ./my-workspace

Every acceptance criterion must map to concrete output references in acceptance_evidence_map. Without the complete mapping, ASEE remains UNVERIFIED. Without a provider, ASEE may return VERIFICATION_ONLY if the existing product passes its protected checks and the ledger is valid.

## Goal Cup homemade-agent harness

ASEE implements its own root-agent loop and installs it as \`homemade-agent\`. Goal Cup Proxy already bundles the \`homemade\` connector; do not add a second connector or wrap Claude Code/Codex. This code is the agent itself.

### Prepare ASEE before a run

Clone the public source and install the editable package so \`homemade-agent --version\` can report the source commit:

    git clone https://github.com/hsaidno-cpu/ASEE.git
    cd ASEE
    python -m venv .venv
    # macOS/Linux:
    source .venv/bin/activate
    python -m pip install -e .
    homemade-agent --version

Set the provider credentials in the same terminal that will run \`goalcup\`:

    export ASEE_API_KEY="<provider key>"
    export ASEE_API_BASE_URL="https://api.openai.com/v1"
    export ASEE_MODEL="<supported tool-calling model>"

The provider must support OpenAI-compatible chat completions with function/tool calling. Do not put the provider key in the product workspace or in \`.env.local\`. Goal Cup supplies \`HTTPS_PROXY\`, CA trust variables and \`GOALCUP_TRACE_DIR\` when it starts the harness. ASEE refuses to make a model call when the recording proxy is absent.

### Practice run

Install the official Goal Cup Proxy release, then select the bundled homemade harness:

    goalcup setup --harness homemade --yes
    mkdir -p /tmp/asee-practice
    cd /tmp/asee-practice
    goalcup start --practice

A practice run does not need a GitHub repository or \`GH_TOKEN\`. ASEE builds and tests only in the temporary practice workspace; it does not initialize a remote or push. Paste the complete objective as one multiline message. Later human messages must be exactly \`keep going\`.

Use another terminal to inspect Goal Cup's recorder:

    goalcup status
The published [Edition 01 Rules](https://docs.agentcommunity.org/goalcup/rules) are still marked draft and currently say to run `goalcup login` and `goalcup prep`, while the Proxy v1.2.0 [participant guide](https://github.com/agentcommunity/goal-cup-proxy/blob/main/docs/PARTICIPANT-GUIDE.md) and [homemade harness contract](https://github.com/agentcommunity/goal-cup-proxy/blob/main/docs/harnesses/homemade-cli.md) prescribe `goalcup setup --harness homemade --yes` for this custom loop. For practice, follow the current Proxy homemade connector contract; before the official entry, resolve this documentation conflict against the final event rules because the Rules page declares itself authoritative.


A healthy practice run must show model requests written in the current part and at least one session/trace file. The custom loop writes one JSONL event per model request and one per tool invocation under the connector-provided \`GOALCUP_TRACE_DIR\`. Each new run gets a new file; a continuation appends to the same run's file.
The short practice run is only the initial smoke test. Edition 01 rules require a **one-hour test run before the start window** for a participant's own/other harness to prove Proxy recording works. For ASEE, that rehearsal must use the same `homemade-agent` build and provider transport intended for the event, remain hands-off after the first prompt, and be checked against the official Proxy record. A passing unit test or a self-written JSONL file is not this evidence. The minimum read-back is `goalcup status` showing model requests written in the current part and a non-zero `Session files in this part` count, followed by a successful sealed/uploaded practice record.

As checked on 22 December 2026, the latest public Proxy release is `v1.2.0`; its [homemade harness contract](https://github.com/agentcommunity/goal-cup-proxy/blob/main/docs/harnesses/homemade-cli.md) marks the connector as recorded on the standard path but always not verified until a particular user loop is proven. Recheck the latest release and rules before the actual start.


### Competition run

A competition submission is not the existing ASEE repository. Create a new empty public GitHub repository before the event start. Do not add a README, license or \`.gitignore\` on GitHub. Create the repository-scoped fine-grained token required by the current official guide and place only the required \`GH_TOKEN=...\` line in the fresh workspace's \`.env.local\`; make sure \`.gitignore\` contains \`.env*\`. The agent must never read, print, move, overwrite or commit \`.env.local\`.

Start from a new workspace and let Goal Cup Proxy compose the first message. It includes the **push block** with the repository, Git initialization, identity, credential helper and push instructions, followed by a blank line and the actual product prompt. ASEE extracts the repository identity from that initial message but does not preconfigure Git itself. The agent must execute the provided push block through its own tools. Only pushes to \`main\` are judged.

The direct product prompt is limited to 4,000 characters, excluding the Goal Cup push block. After the first message, no human may provide product instructions, code, approvals or hints. The only allowed continuation is \`keep going\`. Goal Cup starts the 168-hour clock on the server's start event and controls the hard stop.

### Harness and verification boundaries

- \`homemade-agent --version\` prints the engine version, source commit short SHA and public source URL in one line, within the 64-character limit.
- The first prompt is accepted as one bracketed multiline paste via \`prompt_toolkit\`; no private prompt terminator is required.
- \`homemade-agent --continue\` loads the same conversation. It also recognizes \`keep going\` as the first message when Goal Cup restarts the program without \`--continue\` after a short failed resume.
- The same-session state is stored under the isolated homemade connector home, outside the product workspace. The trace uses JSONL files under Goal Cup's native-recorded trace directory.
- Model calls use the HTTPS recorder proxy and supplied CA trust. ASEE never changes the provider base URL to bypass the recorder.
- Product tools are argv-based, bounded and allowlisted. Git bootstrap follows the official push block; force-push, remote mutation and force-add are rejected.
- The application-level tool policy is **not an OS sandbox**. An allowed Python/Node process still runs with the user's OS permissions. Do not use the competition harness on a normal workstation containing unrelated credentials. A disposable least-privilege VM/container, host filesystem isolation, network policy and process/resource limits remain required.
- The local call ceilings are safety backstops, not provider billing limits. Set provider-side spend/usage limits before a real run.
- The official Proxy practice run and its trace read-back, crash/continue rehearsal, sandbox review and long-duration rehearsal are not proven by unit tests or GitHub Actions.

**Qualification status: PREPARATION-ONLY, NOT ENTRY-READY.** The adapter implementation and source tests are in this PR. A real Goal Cup Proxy practice run from the participant's machine remains the required next qualification gate. Do not claim a 168-hour autonomous run until it has actually occurred and its official record is inspectable.

See [Goal Cup harness qualification gates](docs/GOAL-CUP-HARNESS.md).

## Optional engineering provider

Configure a dedicated, scoped, spending-limited API key and a compatible endpoint:

    export ASEE_API_KEY="<your-key>"
    export ASEE_API_BASE_URL="https://api.openai.com/v1"
    export ASEE_MODEL="gpt-4.1-mini"

PowerShell:

    $env:ASEE_API_KEY = "<your-key>"
    $env:ASEE_API_BASE_URL = "https://api.openai.com/v1"
    $env:ASEE_MODEL = "gpt-4.1-mini"

ASEE sends the goal, architecture, verification feedback, and a bounded text snapshot of the workspace to the configured provider. Do not include secrets or personal data in the workspace. Only normalized workspace-contained text changes are accepted. Protected goal/acceptance files and sensitive paths are rejected.

## Execution and trust boundaries

- The provider cannot edit the root acceptance/ or verification/ directories, or tests/acceptance/ and tests/verification/.
- The application patch gate is a defense-in-depth control, not a substitute for OS/container/VM isolation.
- Verification commands are explicit argv arrays and are invoked with shell=False, a timeout, and a reduced environment. They still run with the invoking OS permissions and may spawn child processes.
- No automatic production deployment, secret provisioning, permission escalation, policy update, or GOV-01 decision is implemented.
- ASEE's local run ledger is not HSO's canonical Action Ledger; its capability catalog is not HSAR.

## Architecture, governance and assurance

- Architecture and operating boundaries: docs/ARCHITECTURE.md
- Assurance matrix and qualification gaps: docs/ASSURANCE-MATRIX.md
- Independent acceptance suite: acceptance/
- Security policy: SECURITY.md
- Repository and synchronization baseline: docs/REPOSITORY-BASELINE.md
- Canonical Notion synchronization record: https://app.notion.com/p/43d99868397f818f98e0f1151578f8d5
- Private ASEE Orchestrator plugin: https://chatgpt.com/plugins/plugins_6b288dc05ba08191a68b3aa76c01f5af

Notion is the architecture/decision record; this repository is the engine source of truth; the private plugin is the skills and operating-contract package. None substitutes for another.

Run tests:

    python -m unittest discover -s tests -v
    python -m unittest discover -s acceptance -v

## Success-state semantics

- VERIFIED: a real configured engineering backend changed product source, protected acceptance checks passed, every criterion maps to actual evidence, and the ledger integrity check passed.
- VERIFICATION_ONLY: the existing product passed mapped checks and the ledger integrity check, but no autonomous source change occurred.
- UNVERIFIED: acceptance, criterion mapping, provenance, or ledger integrity is incomplete or failed.

Engineering Success and Evolution Success are reported separately. A mocked provider test is a contract test, not live provider evidence.

## Integrations

HSMART remains the architecture/governance reference; HSO/HACP owns ecosystem-level Action identity, authorization, canonical Action Ledger and dispatch; HSAR owns canonical capability registration. ASEE remains a bounded engineering worker. Presence of a skill package does not prove a target host has indexed or invoked it.
