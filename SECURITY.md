# Security Policy

## Reporting a vulnerability

Do not open a public issue for a security problem.

Use GitHub's private vulnerability reporting for this repository:
**Security -> Advisories -> Report a vulnerability** (or the **Report a vulnerability** button on the Security tab).

Please include the affected endpoint or page, steps to reproduce, and the impact you expect. You will get a reply as soon as possible. Please give a reasonable time to fix the issue before you publish details.

## Secrets

This repository must never contain real API keys, passwords, tokens, or `.env` files.
- `.env` is gitignored. Only `.env.example` with empty values is committed.
- Live deployments store secrets in the hosting provider's environment settings (for example Render environment groups).
- A CI secret scan workflow is ready in `ci/ci.yml` (see [docs/LIVE_DEPLOYMENT.md](docs/LIVE_DEPLOYMENT.md) to enable it with the `workflow` token scope). GitHub secret scanning and push protection are enabled for this public repository.
- If a key was ever exposed, rotate it at the provider first, then remove it from history.

## Deployed safety

What is already in place and the live deployment checklist are in [docs/SECURITY.md](docs/SECURITY.md) and [docs/LIVE_DEPLOYMENT.md](docs/LIVE_DEPLOYMENT.md).
No system is impossible to attack. The goal is to reduce the attack surface, keep secrets out of the code, and detect problems early.
