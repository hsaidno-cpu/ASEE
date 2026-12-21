# Autonomous System Evolution Engine (ASEE)

Evidence-driven autonomous software engineering and system evolution. ASEE converts a bounded goal into an architecture plan, discovers required capabilities, applies constrained source changes through an explicitly configured provider, runs protected verification, preserves failures, records evidence, proposes evolution, and creates reproducible artifacts.

> **Current release: 0.1.0-alpha.** This is an early local reference engine, not a hardened production runtime or ecosystem control plane.

## Repository status

The executable Python package, local demo workspace, unit tests, and independent acceptance tests are included. The engine is runnable locally with Python 3.11+ and the standard library. It has no mandatory third-party runtime dependency. A compatible external engineering provider is optional.

## What is implemented

| Capability | Implementation | Qualification boundary |
|---|---|---|
| Goal-to-architecture | Bounded rule-based architecture compiler | Heuristic compiler, not a formal architecture optimizer |
| Capability discovery | Explicit local capability inventory | Not an HSAR registration or host capability inventory |
| Autonomous engineering | OpenAI-compatible chat-completions adapter and constrained file patch contract | Live provider execution requires a configured key and endpoint; not demonstrated by unit mocks |
| Self-testing | argv-based subprocess checks with timeout and output capture | Runs with the invoking OS user's permissions; not an OS sandbox |
| Failure recovery | Bounded verification/retry loop | Source repair requires an available provider |
| Evidence ledger | Local SQLite append-only triggers and SHA-256 hash chain | Tamper-evident, not administrator-proof or externally signed |
| Evolution engine | Evidence-linked improvement proposals | Does not self-promote or approve changes |
| Reproducible packaging | Stable source manifest and deterministic tar.gz packaging | Reproducibility is tested in the current environment; cross-platform qualification remains |

## Quick start

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e .

asee init ./my-workspace \
  --title "Example product" \
  --goal "Build a small service with a health endpoint" \
  --acceptance "The health endpoint returns HTTP 200" \
  --acceptance "All automated tests pass"

asee plan ./my-workspace
asee run ./my-workspace
asee verify-ledger ./my-workspace
asee report ./my-workspace
```

Every acceptance criterion must map to concrete output references in `acceptance_evidence_map`. Without the complete mapping, ASEE remains `UNVERIFIED`. Without a provider, ASEE may return `VERIFICATION_ONLY` if the existing product passes its protected checks and the ledger is valid.

## Optional engineering provider

Configure a dedicated, scoped, spending-limited API key and a compatible endpoint:

```bash
export ASEE_API_KEY="<your-key>"
export ASEE_API_BASE_URL="https://api.openai.com/v1"
export ASEE_MODEL="gpt-4.1-mini"
```

PowerShell:

```powershell
$env:ASEE_API_KEY = "<your-key>"
$env:ASEE_API_BASE_URL = "https://api.openai.com/v1"
$env:ASEE_MODEL = "gpt-4.1-mini"
```

ASEE sends the goal, architecture, verification feedback, and a bounded text snapshot of the workspace to the configured provider. Do not include secrets or personal data in the workspace. Only normalized workspace-contained text changes are accepted. Protected goal/acceptance files and sensitive paths are rejected.

## Execution and trust boundaries

- The provider cannot edit the root `acceptance/` or `verification/` directories, or `tests/acceptance/` and `tests/verification/`.
- The application patch gate is a defense-in-depth control, not a substitute for OS/container/VM isolation.
- Verification commands are explicit argv arrays and are invoked with `shell=False`, a timeout, and a reduced environment. They still run with the invoking OS permissions and may spawn child processes.
- No automatic Git merge, production deployment, secret provisioning, permission escalation, policy update, or GOV-01 decision is implemented.
- ASEE's local run ledger is not HSO's canonical Action Ledger; its capability catalog is not HSAR.

## Architecture, governance and assurance

- [Architecture and operating boundaries](docs/ARCHITECTURE.md)
- [Assurance matrix and qualification gaps](docs/ASSURANCE-MATRIX.md)
- [Independent acceptance suite](acceptance/)
- [Security policy](SECURITY.md)
- [Repository and synchronization baseline](docs/REPOSITORY-BASELINE.md)
- [Canonical Notion synchronization record](https://app.notion.com/p/43d99868397f818f98e0f1151578f8d5)
- [Private ASEE Orchestrator plugin](https://chatgpt.com/plugins/plugins_6b288dc05ba08191a68b3aa76c01f5af)

Notion is the architecture/decision record; this repository is the engine source of truth; the private plugin is the skills and operating-contract package. None substitutes for another.

Run tests:

```bash
python -m unittest discover -s tests -v
python -m unittest discover -s acceptance -v
```

## Success-state semantics

- `VERIFIED`: a real configured engineering backend changed product source, protected acceptance checks passed, every criterion maps to actual evidence, and the ledger integrity check passed.
- `VERIFICATION_ONLY`: the existing product passed mapped checks and the ledger integrity check, but no autonomous source change occurred.
- `UNVERIFIED`: acceptance, criterion mapping, provenance, or ledger integrity is incomplete or failed.

Engineering Success and Evolution Success are reported separately. A mocked provider test is a contract test, not live provider evidence.

## Integrations

HSMART remains the architecture/governance reference; HSO/HACP owns ecosystem-level Action identity, authorization, canonical Action Ledger and dispatch; HSAR owns canonical capability registration. ASEE remains a bounded engineering worker. Presence of a skill package does not prove a target host has indexed or invoked it.
