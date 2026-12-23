## Summary

<!-- Briefly describe what this PR changes and why. -->

## Type of Change

- [ ] Bug fix
- [ ] New feature
- [ ] Documentation
- [ ] Refactor / maintenance
- [ ] Tests / CI

## Verification

- [ ] `bash scripts/verify.sh` passes (Ruff, Pytest, graph helpers, TypeScript, Vitest, Vite build with every JS chunk `< 500 kB`)
- [ ] Added or updated tests covering the changed behavior

## Security & Project Invariants

- [ ] No secrets, API keys, tokens, personal paths, or workspace artifacts are committed or leaked in exports/logs
- [ ] Local execution (`python -I` tools and `stdio` MCP) remains gated behind `RAG_ALLOW_LOCAL_EXECUTION`
- [ ] Private/LAN provider hosts and public URL ingestion SSRF checks are preserved
- [ ] If dependencies changed, `uv.lock` / `frontend/package-lock.json` are updated (using public `registry.npmjs.org`)

## CLA

- [ ] I have read and agree to the [**Contributor License Agreement (`CLA.md`)**](../CLA.md) (first-time contributors can sign automatically by commenting `I have read the CLA Document and I hereby sign the CLA` on this PR).
