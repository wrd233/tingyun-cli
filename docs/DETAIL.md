# Tingyun APM for DSH

Self-contained DSH bundle providing read-only Tingyun APM investigation (`tingyun_read`), right-sidebar login & sanitized API recording, built-in Agent investigation instructions, and an authenticated local gateway across Windows, macOS, and Linux.

## Prerequisites

- **DSH**: `>=0.2.1-rc.2 <0.4.0`
- **Node.js**: `>=22.15` (`^24.22.3 || >=26.13.1` for DSH 0.3.x)
- **Python**: official Python `3.9+` (pure standard library; no `pip install` needed)

## Quick Start

1. Start `dsh web` and open **Tingyun APM** from the right sidebar.
2. Click **Settings**, enter your trusted Tingyun origin (`https://host[:port]`, no path/query), read-only account, and password, then save.
3. Click **Auto-fill** (or fill manually) and sign in. Once a business API request succeeds, the status switches to **Token captured**.
4. Click **Verify tool** to confirm `tingyun_read` is configured, then ask the agent to investigate any business system.

> Tip: For SSO or frontends that block iframe embedding, restart with `TY_MODE=managed` (requires Playwright and Chrome or Edge).

## What This Plugin Adds

- **Read-only tool `tingyun_read`** supports discovery, collection, investigation and local navigation. Gateway v2 adds a searchable `recipes` catalog and `help` for individual modes and charts. Where compact views are available, `view:"full"` restores the original format.
- **On-demand guidance** covers transactions and dependencies, instance and host resources, and configuration and alert evidence. The tool works without the skills service. Use `help` with `target:"analyze"` for eight local analyses of finalized Runs without new upstream reads.
- **Right Sidebar UI (`dsh web`)**: Isolated `*.localhost` reverse proxy with strict CSP, one-click form fill, token capture, and sanitized protocol capture + diff.
- **Authorization Flow (`听云 APM`)**: Works in both `dsh web` and non-Web CLI/TUI profiles.

## Security & Data Locations

- Credentials live in DSH's `ctx.credentials` grant and are served to the local gateway only over a private loopback TCP endpoint (`~/.ty-gateway/provider*.json`) authenticated by a 256-bit random secret.
- Gateway commands require a separate 256-bit bearer key (`~/.ty-gateway/gateway.key`).
- In standalone package mode, immutable investigation runs default to `~/.ty-gateway/runs` and sanitized captures default to `~/.ty-gateway/captures` (never written into `node_modules`). Override with `TINGYUN_DATA_ROOT`.

## Upgrading

Stop running `dsh web` (and any standalone gateway), then update from the DSH **Plugins** page (or run `dsh plugin --profile web remove dsh-plugin-tingyun` followed by installing the new version). Your saved credentials, `gateway.key`, and historical runs are preserved.
