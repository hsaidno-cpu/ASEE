# ASEE Assurance Matrix — 0.1.0-alpha

| Capability | Test method | Current local result | Remaining qualification |
|---|---|---|---|
| Goal-to-Architecture | Contract and compiler unit tests | Unit coverage present | Validate outputs against independently authored, diverse product briefs |
| Autonomous Engineering | Provider contract and patch-gate tests | Adapter contract tests only | No live provider request in this qualification run; run provider-backed soak after credentials and spend controls are configured |
| Capability Discovery | Catalog and lifecycle tests | Local catalog unit coverage present | Map external skills only after source/runtime verification |
| Self-Testing | Subprocess integration tests plus criterion-to-output mapping | Local integration coverage present | Use hardened disposable OS sandbox and process-tree limits |
| Failure Recovery | Bounded retry loop tests | Retry path has unit coverage | Inject provider timeout, rate-limit, partial I/O and process failure |
| Evidence Ledger | Hash-chain, append-only and tamper tests | Local SQLite tests present | External anchoring/signature and independent storage |
| Evolution Engine | Evidence-linkage tests | Emits proposals only | Validate prioritization on a real failure corpus |
| Reproducible Packaging | Double-build digest comparison | Local same-environment digest tests present | Cross-platform archive determinism |
| Workspace path policy | Independent acceptance tests for traversal, symlink, sensitive-path and preflight behavior | Qualification tests added | OS-level filesystem isolation and adversarial race testing |

## Success-state semantics

- `VERIFIED`: real configured provider changed product source; protected acceptance checks pass; every criterion has matching evidence; final ledger hash chain is valid.
- `VERIFICATION_ONLY`: existing product passes mapped acceptance checks and ledger integrity, but no autonomous source change was made.
- `UNVERIFIED`: acceptance, evidence mapping or ledger integrity is incomplete or fails.
- Engineering Success and Evolution Success are reported separately from test-only success.

## Explicit non-claims

- No 24–168 hour provider soak test has been completed.
- No live model/provider request is claimed by this test run.
- The application patch gate is not an OS-level sandbox.
- No live Codex/Claude/ChatGPT host invocation has been demonstrated.
- No production deployment or cloud runtime is implemented.
- No HSMART/HSO/SYSDEV runtime integration is claimed.
- Acceptance-oracle protection is enforced at the ASEE application patch API, not against the local operator or a process with unrestricted OS permissions.
