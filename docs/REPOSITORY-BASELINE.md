# Repository Baseline and Synchronization Record

Audit date: 2026-12-21

## Repository identity

- Repository: `hsaidno-cpu/ASEE`
- Visibility: Public
- Default branch: `main`
- Initial commit observed at audit: `2d2bcbf67dce029c3b189f2fe7737c1235f329a5`
- Current synchronization candidate branch: `chore/asee-sync-baseline-0.1.1`

## Initial default-branch inventory

The audited initial tree exposed:
- `README.md`
- `.gitignore`
- `LICENSE`

The following were not found in the inspected default-branch files:
- executable ASEE runtime source;
- `pyproject.toml` or other package/build manifest;
- dependency lock file;
- tests and acceptance fixtures;
- machine-readable schemas/contracts;
- GitHub Actions CI workflows.

This branch adds documentation and repository hygiene only. It does not import or claim to implement the engine.

## License reconciliation

The current repository `LICENSE` is Apache-2.0. The separately prepared local reference-implementation archive carries MIT licensing metadata. The ASEE Orchestrator plugin itself has its own MIT package license.

These are three separate licensing contexts. The engine source import must remain blocked until the engine repository license and package metadata are explicitly reconciled. This branch does not change `LICENSE`.

## Repository hygiene policy

The customized `.gitignore` excludes:
- Python bytecode, virtual environments and build output;
- test and static-analysis caches;
- environment secret files and common private-key formats;
- local ASEE state, transient run/log output and generated runtime artifacts;
- local database sidecars, temporary files, OS noise and IDE state.

It deliberately does not ignore `tests/`, `docs/`, `schemas/`, `fixtures/`, `evidence/`, `artifacts/`, JSON/YAML files, or lock files. Only `evidence/runtime/` and `artifacts/generated/` are ignored among the evidence/artifact namespaces.

## Cross-artifact authority

- Notion holds the architecture/operating contract, decisions and synchronization record.
- This GitHub repository holds executable implementation, tests, schemas, build metadata, CI and source-bound evidence.
- The private ASEE Orchestrator plugin holds skill instructions and routing guidance; it is not the engine runtime.
- HSO/HACP and HSAR retain their designated ecosystem ownership boundaries.

## Remaining gates

1. Resolve the engine repository license and align package metadata.
2. Import executable source only after the license gate is closed.
3. Add a build manifest and dependency lock.
4. Add protected acceptance tests and fixtures.
5. Add CI, secret scanning, dependency/security checks and reproducible packaging.
6. Bind all results to exact source commit SHA and artifact SHA-256 digests.
7. Verify actual target-host invocation separately from local tests.
8. Register an ecosystem capability in HSAR only after source identity, capability scope and evidence have been independently accepted.

## Non-claims

This baseline does not claim that ASEE is implemented, tested, autonomously executed, host-verified, integrated with HSO/HSAR, or deployed to production.
