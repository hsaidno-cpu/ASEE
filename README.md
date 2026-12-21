# ASEE

An evidence-driven autonomous software engineering and system evolution engine that turns bounded goals into architecture, software changes, verified capabilities, recoverable workflows, and reproducible releases.

## Current status

**Repository state: BOOTSTRAP_ONLY.**

The current synchronization baseline adds architecture and repository documentation. It does not yet contain the ASEE engine runtime or a testable Python package. No runtime implementation, `pyproject.toml`, dependency lock, test suite, machine-readable contracts, or CI workflow has been accepted into this repository yet.

Do not infer that the engine is implemented, verified, host-integrated, or production-ready from this repository's existence or from the separate private skills package.

## Responsibilities and artifact boundaries

| Artifact | Responsibility |
| --- | --- |
| This repository | Canonical executable source, schemas, tests, dependency metadata, CI, releases, and source-bound evidence |
| Notion architecture baseline | Architecture, operating contract, decisions, requirements, ownership and synchronization record |
| ASEE Orchestrator plugin | Private skill package containing lifecycle routing and engineering operating instructions; not the engine runtime |

- Internal Notion working baseline: [ASEE Architecture, Repository & Plugin Synchronization Baseline](https://app.notion.com/p/43d99868397f818f98e0f1151578f8d5).
- Private operating plugin: [ASEE Orchestrator](https://chatgpt.com/plugins/plugins_6b288dc05ba08191a68b3aa76c01f5af).

The Notion page is access-controlled. Public repository users should rely on the versioned documentation committed under `docs/`.

## Architecture at a glance

`Goal Contract -> Architecture Compiler -> Capability Discovery -> Engineering Backend -> Workspace Change Gate -> Independent Self-Test -> Bounded Recovery -> Evidence Ledger -> Evolution Planner -> Reproducible Package`

See:
- [Architecture and operating boundaries](docs/ARCHITECTURE.md)
- [Repository baseline and known blockers](docs/REPOSITORY-BASELINE.md)

## Non-negotiable boundaries

- ASEE is a bounded engineering worker, not an ecosystem master orchestrator or approval authority.
- HSO/HACP owns ecosystem-level Action identity/state, authorization, canonical Action Ledger, and governed dispatch.
- HSAR owns canonical ecosystem capability registration. ASEE's local capability map is not an HSAR registration.
- HSMART provides architecture and governance reference boundaries.
- GOV-01 remains the human approval authority for consequential HSMART-HSO changes.
- ASEE's local run/evidence ledger does not replace the HSO Action Ledger.
- A skill being present does not prove host indexing or invocation. A plan, mock test, or package does not prove a live runtime integration.

## License

The repository currently carries the Apache License 2.0 in `LICENSE`. Engine source import is gated on reconciling this repository license with the licensing metadata of the separately generated reference-implementation package. The license of the private ASEE Orchestrator plugin is a separate matter and does not determine this repository's license.

## Development status

Until runtime source is added:
- Build/test status: NOT_RUN (no package/build target present).
- Autonomous provider execution: NOT_RUN.
- Target-host invocation: NOT_VERIFIED.
- HSO/HSAR integration: NOT_IMPLEMENTED / NOT_VERIFIED.
- Production deployment: NOT_DEPLOYED.

Every future acceptance claim must identify the exact source commit, environment, test oracle, test result, artifact digest, and independent verification status.
