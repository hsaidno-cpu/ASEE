# Security Policy

## Scope

ASEE is an early local engineering tool. It is not a hardened sandbox. Verification subprocesses execute with the invoking operating-system user's permissions, and process-tree isolation is not provided by this release.

## Reporting a vulnerability

Do not open a public issue containing credentials, exploit details against a live target, or private user data. Use GitHub's private vulnerability reporting for this repository when enabled, or contact the repository owner through a private channel.

Include the affected version/commit, operating system, Python version, minimal reproduction, impact, and any relevant logs after removing secrets.

## Credential handling

- Never commit API keys, access tokens, private keys, production credentials, or real customer data.
- Rotate any credential that has been committed or exposed; removing it from the current tree does not remove it from Git history.
- Run untrusted generated code in a disposable least-privilege container or VM.
- Keep provider keys out of the workspace snapshot and verification output.

## Current limitations

- The application-level workspace path gate is defense in depth, not OS-level isolation.
- Subprocess timeouts do not establish process-tree containment.
- The local evidence ledger is tamper-evident, not externally signed or administrator-proof.
- Do not grant ASEE automatic production deployment, protected-branch merge, or credential provisioning authority.
