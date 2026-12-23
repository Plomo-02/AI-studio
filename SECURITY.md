# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `0.1.x` | Yes |
| `< 0.1.0` | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Instead, report them privately using GitHub Security Advisories:

- https://github.com/Plomo-02/AI-studio/security/advisories/new

Please include as much detail as possible to help reproduce and assess the issue:
- Affected version or commit SHA
- Steps to reproduce or proof of concept
- Potential impact and suggested mitigation (if known)

We will acknowledge receipt promptly and coordinate a fix before public disclosure.

## Security Model & Scope

AI Studio is designed as a **local-first, single-user workbench** running on loopback (`127.0.0.1`) by default. Key built-in guardrails:

- **Opt-in host execution (`RAG_ALLOW_LOCAL_EXECUTION`)**: disabled by default (`0`). Custom user-authored Python tools (executed via isolated `python -I` subprocesses) and local `stdio` MCP servers are blocked unless explicitly opted in. Only enable this for trusted authors and local workstations.
- **SSRF & private-host protection**: public URL ingestion rejects private/reserved IPs and unsafe redirects. Non-loopback private LAN AI provider hosts require explicit `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=1`.
- **Encrypted local secret storage**: API keys, custom headers, OAuth tokens, and `stdio` MCP environment variables are stored in workspace-scoped encrypted stores (`0600` file permissions).
- **Zero-secret exports**: Technical Export v2 (`technical_export.py`) and Export / Deploy bundles (`deploy_export.py` for Docker Compose Snapshots and standalone Python projects) strip all API keys, bearer tokens, URL credentials, `master.key` files, and `.accounts/` directories.
- **Built-in MCP server guardrails**: `--read-only` disables write tools (`ingest_sources`, `save_flowgraph`), `resolve_allowed_paths()` restricts local `ingest_sources` directories, optional `RAGLAB_MCP_TOKEN` protects HTTP `/mcp` with constant-time Bearer checks (`hmac.compare_digest`), and `_strip_secrets()` removes credentials from provider listings.
- **Network binding & origins**: mutating endpoints enforce `TrustedHostMiddleware` and Origin validation (`RAGLAB_ALLOWED_HOSTS`, `RAGLAB_ALLOWED_ORIGINS`). Exported Docker Snapshot APIs support optional Bearer authentication via `AGENT_API_KEY`.

Deploying AI Studio or its exported APIs to shared or public networks requires placing them behind proper authentication, TLS termination, and network isolation.
