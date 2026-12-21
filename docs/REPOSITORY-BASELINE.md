# ASEE Repository Baseline — v0.1.0-alpha

Audit and integration record: 21 December 2026.

## Canonical identity

- Repository: `https://github.com/hsaidno-cpu/ASEE`
- Product package: `asee-engine` version `0.1.0`
- Engine license: MIT
- Private operating plugin: `https://chatgpt.com/plugins/plugins_6b288dc05ba08191a68b3aa76c01f5af`
- Notion synchronization baseline: `https://app.notion.com/p/43d99868397f818f98e0f1151578f8d5`

## License decision

The engine repository adopts **MIT**. The decision preserves the license explicitly carried by the original ASEE engine source archive and aligns the engine's `LICENSE` with its `pyproject.toml` SPDX metadata. The plugin's own MIT license is a separate artifact and was not used as the engine's licensing authority.

The repository's original bootstrap-only Apache-2.0 file was replaced with the MIT license for this project after the source owner selected a single consistent project license. This repository's initial scaffold had only a README, Python `.gitignore`, and license; no third-party runtime source was present in that bootstrap tree. Third-party dependencies and later contributions still require license review before acceptance.

## Engine implementation imported

The integrated engine contains:
- Python package `asee/` with goal contracts, planner, capability catalog, provider adapter, workspace change gate, verification runner, recovery loop, SQLite evidence ledger, evolution planner, reporting and reproducible packaging;
- package metadata and CLI entry point in `pyproject.toml`;
- local demo workspace under `examples/demo-workspace/`;
- existing 19 unit tests under `tests/`;
- independently authored protected acceptance/security suite under `acceptance/`;
- architecture, assurance and security documents;
- GitHub Actions CI for Python 3.11, 3.12 and 3.13.

Goal Cup prompt/compliance preparation files were deliberately excluded from the ASEE engine repository. Any competition submission must be kept as a separate product/repository and follow the current event rules.

## Security hardening added during integration

- Normalized POSIX relative paths only; Windows backslashes, drive/ADS colon syntax, absolute paths and traversal segments are rejected.
- Provider patches cannot target the goal contract or protected acceptance/verification directories.
- Symlinks in the write path are rejected.
- The full changeset is validated before any file is staged; each staged file uses a unique temporary path and atomic per-file replacement.
- Provider snapshots and source manifests exclude common key/certificate formats and secret-bearing credential directories, while retaining `.env.example` and `.env.template`.
- Generic `config.json` files are not blanket-excluded because they may be ordinary product configuration.

This is defense in depth, not hardened OS isolation. Filesystem race attacks and unrestricted child-process execution require an external container/VM boundary and further qualification.

## Qualification evidence

Local qualification in this integration session:
- Existing unit tests: 19/19 PASS.
- Independent protected acceptance tests: 22/22 PASS after final test expansion.
- Python source compile check: PASS.
- Wheel build with no third-party runtime dependencies: PASS.
- Demo execution without an API key: `VERIFICATION_ONLY`; all 3 acceptance criteria passed; 9-event ledger hash chain verified; deterministic source archive produced.

Not demonstrated:
- Live external provider request or autonomous source generation.
- Provider-backed repair through an actual API.
- Cross-platform or multi-version execution beyond local Python 3.13.
- Hardened OS sandbox/process-tree containment.
- HSO Action dispatch, HSAR registration, target-host invocation, production deployment or external attestation.

Exact CI revision and job status must be read from the associated GitHub PR/Actions before marking the GitHub gate complete.
