# ASEE Architecture and Operating Boundaries

## Purpose

ASEE is a bounded engineering worker that turns a structured software goal into a plan, capability inventory, bounded provider-generated file changes, protected verification, recoverable failure history, an evidence ledger, evolution proposals, and reproducible packaging.

## Lifecycle

`Goal Contract -> Architecture Compiler -> Capability Discovery -> Engineering Backend -> Workspace Change Gate -> Protected Verification -> Bounded Recovery -> Evidence Ledger -> Evolution Planner -> Reproducible Package`

## Components

| Component | Responsibility | Boundary |
|---|---|---|
| Goal Contract | Defines outcome, scope, constraints and measurable criteria | Root `goal.json` is protected from provider patches |
| Architecture Compiler | Derives a bounded modular-monolith plan and required gates | Rule-based heuristic, not an optimizer |
| Capability Discovery | Emits an explicit local capability inventory | No HSAR registration or external host discovery claim |
| Engineering Backend | Optional OpenAI-compatible provider adapter | Only available when configured; not live-verified here |
| Workspace Change Gate | Validates relative paths, protected paths, symlinks and secret paths | Defense in depth, not OS sandboxing |
| Self-Testing | Executes declared argv checks using `shell=False` and timeouts | Commands still execute with caller's OS permissions |
| Failure Recovery | Bounded retry/recovery loop that appends ledger history | Cannot repair source without provider |
| Evidence Ledger | SQLite append-only triggers and SHA-256 hash-chain events | Local, tamper-evident; no external signing/anchoring |
| Evolution Engine | Emits evidence-linked recommendations | No autonomous adoption or approval |
| Reproducible Packaging | Source manifest and normalized tar.gz output | Cross-platform reproducibility still needs qualification |

## Ownership and non-duplication

- HSMART: architecture and governance reference.
- HSO/HACP: ecosystem Action identity/state, policy/authorization, canonical Action Ledger, ecosystem orchestration and dispatch.
- HSAR: canonical ecosystem capability registry.
- BIM-SALABIM SYSDEV: engineering methods and product-local skill taxonomy; package presence does not prove host invocation.
- GOV-01: human approval authority for consequential HSMART-HSO changes.
- ASEE: bounded goal workspace, local run state, local evidence and reproducible package output.

ASEE must not introduce another ecosystem master orchestrator, Action Ledger, Capability Registry, or approval authority.

## Capability and outcome states

Capability lifecycle: `DISCOVERED -> ANALYZED -> IMPLEMENTED -> TESTED -> VERIFIED -> HOST_VERIFIED`.

Claim strength: `CLAIMED`, `EVIDENCE_VERIFIED`, `PERFORMANCE_VALIDATED`.

Execution outcomes:
- `VERIFIED`: real provider-driven source change, protected acceptance pass, full criterion evidence mapping, and valid evidence ledger.
- `VERIFICATION_ONLY`: unchanged product passed the mapped checks and ledger integrity validation.
- `UNVERIFIED`: any required acceptance/evidence/provenance check is incomplete or failed.

## Safety boundaries

Each run declares scope and acceptance criteria. The provider cannot modify goal and protected acceptance directories. Change paths are portable normalized POSIX paths; absolute paths, traversal, Windows-specific ambiguous paths, symlinks, and sensitive files are rejected. Changesets are preflighted before writes and staged through unique temporary files.

This application-level gate is not a hardened sandbox. Run untrusted or long-lived coding agents inside a disposable least-privilege container or VM. Verification commands are user-declared code and run with the invoking OS user's permissions.

## Evidence model

Evidence events bind a sequence, UTC timestamp, event type, canonical payload, previous digest and SHA-256 event digest. Artifacts are separately hashed. A valid chain detects certain forms of alteration but does not prove factual correctness, trusted authorship, independent review, or external immutability.

## External integrations

No verified HSO Action dispatch, HSAR registration, ChatGPT/Codex/Claude host invocation, remote MCP endpoint, production deployment, or external attestation is included in v0.1.0-alpha. Each requires an explicit adapter, permission boundary, exact invocation receipt and independent acceptance.
