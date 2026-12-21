# ASEE Architecture and Operating Boundaries

## 1. Purpose

The Autonomous Software Engineering and System Evolution Engine (ASEE) is intended to convert a bounded software goal into a testable architecture, controlled source changes, independent verification, recoverable failure history, evidence-linked evolution proposals, and reproducible packages.

ASEE is an engineering worker. It is not a universal ecosystem control plane and does not grant itself authority to change arbitrary repositories or production systems.

## 2. Lifecycle

`Goal Contract -> Architecture Compiler -> Capability Discovery -> Engineering Backend -> Workspace Change Gate -> Independent Self-Test -> Bounded Recovery -> Evidence Ledger -> Evolution Planner -> Reproducible Package and Handoff`

The recovery stage is conditional. Failed attempts and their evidence are preserved; recovery adds new events and never silently erases the original result.

## 3. Core responsibilities

| Component | Responsibility | Boundary |
| --- | --- | --- |
| Goal Contract | Defines outcome, scope, non-goals, constraints and measurable acceptance criteria | Protected from agent edits during execution |
| Architecture Compiler | Converts the goal into components, interfaces, dependency graph and testable plan | Proposed design is not implementation evidence |
| Capability Discovery | Inventories required skills, tools, models, hosts, libraries and prerequisites | Installed is not callable; callable is not invoked |
| Engineering Backend | Invokes an actual available coding agent within bounded limits | No fabricated provider, host, credential or API |
| Workspace Change Gate | Enforces allowed paths, protected files and bounded operations | Application-level path checks are not OS sandboxing |
| Independent Self-Test | Evaluates product changes against a protected acceptance oracle | Agent self-report is not independent evidence |
| Bounded Recovery | Classifies failures and applies limited repairs while preserving history | Does not weaken acceptance criteria |
| Evidence Ledger | Binds events, exact source revision, test outputs and artifact SHA-256 digests | Local ASEE ledger is not HSO's canonical Action Ledger |
| Evolution Planner | Turns evidence-backed findings into candidate improvement proposals | Proposal is not automatic adoption |
| Reproducible Packaging | Produces verifiable handoff artifacts and reproduction instructions | Packaging is not deployment or host verification |

## 4. Ecosystem ownership

- HSMART: architecture and governance reference. ASEE does not silently mutate HSMART.
- HSO/HACP: ecosystem Action identity/state, policy and authorization, canonical Action Ledger, ecosystem dispatch and independent verification ownership.
- HSAR: canonical ecosystem capability identity and registration.
- BIM-SALABIM SYSDEV: engineering methodology and product-local skill taxonomy; presence of a skill package is not proof of target-host invocation.
- GOV-01: human approval authority for consequential governed changes in the HSMART-HSO scope.
- ASEE: bounded local goal execution, workspace changes, run state, local evidence and package output.

No second master orchestrator, canonical Action Ledger, ecosystem Capability Registry or human approval authority is introduced inside ASEE.

## 5. Capability and outcome states

Capability lifecycle:

`DISCOVERED -> ANALYZED -> IMPLEMENTED -> TESTED -> VERIFIED -> HOST_VERIFIED`

Claim strength:
- `CLAIMED`: asserted but not independently established.
- `EVIDENCE_VERIFIED`: required evidence has been checked against the stated contract.
- `PERFORMANCE_VALIDATED`: measured under a named workload, environment and repeatable method.

Execution outcome:
- `VERIFIED`: autonomous provider changed product source; protected acceptance checks passed; every criterion maps to actual test evidence; provenance and ledger integrity are valid.
- `VERIFICATION_ONLY`: an unchanged existing product passed mapped checks and ledger integrity.
- `UNVERIFIED`: acceptance, provenance, criterion mapping or evidence integrity is incomplete or failed.

Engineering Success and Evolution Success are separate dimensions. A green test suite alone does not prove autonomous engineering or successful evolution.

## 6. Execution safety

Each run must declare:
- writable and protected paths;
- allowed commands and argument arrays;
- actual host/provider identity and version;
- iteration, time, token, spend and parallelism limits;
- network and process permissions;
- disposable workspace/container/VM isolation appropriate to the risk;
- secret exclusions and artifact destinations.

A coding agent must not modify its own goal contract, acceptance oracle, evidence policy, run ledger or verification configuration. Do not mount unrelated repositories, home directories, SSH/GPG keys or cloud credentials into an untrusted run.

## 7. Evidence model

Every material evidence event should bind:
- unique event ID and monotonic sequence;
- UTC timestamp and event type;
- goal/run/capability or criterion identity;
- repository and exact source revision;
- canonical payload, command/test reference and environment;
- artifact URI, size and SHA-256 digest;
- previous digest and current event digest;
- reviewer and independent verification metadata where applicable.

A valid hash chain demonstrates internal tamper evidence. It does not, by itself, prove factual correctness, trusted authorship or independent review.

## 8. External integrations

ASEE can use only host/provider adapters that are actually available and documented in the execution environment. A skills-only plugin package does not create an execution backend. Any HSO, HSAR, Notion, GitHub, model-provider or remote-host integration requires an explicit adapter contract, least-privilege permissions, invocation receipt, exact revision and independent acceptance.

## 9. Current implementation claim

This document defines the repository architecture baseline. The GitHub repository remains BOOTSTRAP_ONLY until executable source, build metadata, dependency lock, tests, schemas and CI evidence are present and validated.
