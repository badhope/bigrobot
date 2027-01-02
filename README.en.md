![BigRobot logo](brand/bigrobot-logo-96.png)

# BigRobot

**Signal Desk · An open-source AI Agent operations and safety platform for group chats**

[简体中文](README.md) | English

![runtime](docs/badges/runtime.svg) ![plugins](docs/badges/plugins.svg) ![pytest](docs/badges/tests.svg) ![license](docs/badges/license.svg)

Group messages pass through guardrails, persona and memory, then a quality gate and the emotes pipeline before reaching the group. BigRobot turns this flow into 7 LangBot plugins, with the Signal Desk console and Windows / Android shell clients.

## Architecture

![BigRobot secure group-chat agent architecture](docs/diagrams/architecture.en.png)

**Inbound → Guard → Context → LLM → Quality → Guard → Delivery**: `guard` protects both ends, `persona` / `relations` own context and quality, and `emotes` handles delivery; `actions`, `webguard` and `tools` are called on demand.

## Message flow

![BigRobot group message journey](docs/diagrams/pipeline.en.png)

## Security boundaries

![BigRobot four security boundaries](docs/diagrams/security.en.png)

## Preview

| Signal Desk · Light | Signal Desk · Dark |
| --- | --- |
| ![Signal Desk theme, light](docs/screenshots/theme-light.png) | ![Signal Desk theme, dark](docs/screenshots/theme-dark.png) |

| Mobile layout | Desktop client connection page |
| --- | --- |
| ![Signal Desk mobile layout](docs/screenshots/theme-mobile.png) | ![BigRobot desktop client connection page](docs/screenshots/client-setup.png) |

The console template lives in `frontend-theme/` (`sd-` classes, light/dark tokens, placeholder brand `DEMO CONSOLE`). The Electron desktop app and native Android WebView app are generic shells that load a remote console and ship no accounts, bot logic or operational data. All screenshots use placeholder data.

## Plugins

| Plugin | What it does |
| --- | --- |
| [`persona/`](bigrobot-persona/) | **Persona and quality gate**: persona cards, vision, quality rules, 1–3 rewrite/regenerate rounds and an evaluation harness |
| [`guard/`](bigrobot-guard/) | **Group guard**: rate limit/busy lock, injection and sensitive input, leak/PII output blocking, human-like pacing, loop guard |
| [`emotes/`](bigrobot-emotes/) | **Emotes and memes**: QQ faces, sticker library with `[表情包:关键词]`, human-like segmented sending; 18 protocols with automatic emoji fallback outside OneBot |
| [`relations/`](bigrobot-relations/) | **Member impressions**: names, nicknames and notes, similar-note merge and keyword recall, recent group context, on-demand history (local fallback outside OneBot) |
| [`actions/`](bigrobot-actions/) | **Action risk control**: risk tiers, human approvals, hash-chained audit log and offline export verifier; multi-protocol checks and group-card sync |
| [`tools/`](bigrobot-tools/) | **Daily tools**: time, weather, calculator, unit conversion |
| [`webguard/`](bigrobot-webguard/) | **Safe fetching**: SSRF-guarded fetch/search (pinned public IPs against DNS rebinding), web/text/PDF/Word extraction |

Config parsing lives in each plugin's `bigrobot_*_core/config.py`, with unit tests keeping defaults aligned with `manifest.yaml`; see each plugin README for options.

**Multi-protocol**: `actions` / `emotes` / `relations` support all 18 built-in LangBot chat protocols. The default `protocol: auto` follows the current bot adapter and switches automatically; you can also switch per plugin in config or via `/actions protocol`, `/emote protocol`, `/印象 协议`. See [`docs/protocols.md`](docs/protocols.md).

## Quick start

```bash
# Test and package each plugin, then install the .lbpkg files in LangBot
cd bigrobot-persona && python -m pytest tests -q && lbp build
cd ../bigrobot-guard && python -m pytest tests -q && lbp build
# repeat for the other plugins
```

- Runtime: [LangBot](https://github.com/langbot-app/LangBot) 4.12+ (plugins depend on the `langbot_plugin` SDK).
- Default persona: `demo` (小满) is demo-only; 21 neutral persona cards ship in total, with 5 `{{slot}}` template cards. Add your own card under `bigrobot_persona_core/data/characters/<id>.json` and set `default_persona`.
- Private content: keep character scripts, real accounts and deployment config in your own private overlay or build directory; never commit them here.

## Clients

`clients/` ships two deployment-agnostic shells (v1.2.5):

- **Windows desktop (`clients/desktop/`)**: portable single-file Electron app with named profiles and config import/export, `/healthz` diagnostics, offline recovery page, tray, backoff health monitoring, silent start, window-state persistence and portable exe packaging.
- **Android (`clients/android/`)**: zero-dependency native WebView shell with recent URLs, file uploads, JS dialogs, DownloadManager and `blob:` export, reconnect on network recovery, renderer crash recovery, share/copy/about menu and self-signed APK build.
- Both ship unit tests; see [`clients/README.md`](clients/README.md).

## Development and verification

| Area | Latest result (2027-01-02) |
| --- | --- |
| Plugins | 7 plugins: `pytest` **564 passed** (persona 95 / guard 115 / actions 91 / emotes 71 / relations 79 / webguard 96 / tools 17); `ruff` and `lbp build` pass |
| Desktop | `node --test` **18 passed**; `node --check` passes |
| Android | `ShellUtilsTest` **71 checks passed** (ECJ); no Android SDK, APK not built |
| Visuals | Signal Desk light/dark and desktop setup page verified by headless screenshots |

## Docs and mirrors

- Docs: [中文 README](README.md) · [Changelog](CHANGELOG.md) · [Multi-protocol](docs/protocols.md) · [Console theme](frontend-theme/README.md) · [Clients](clients/README.md)
- Plugins: [persona](bigrobot-persona/README.md) · [guard](bigrobot-guard/README.md) · [emotes](bigrobot-emotes/README.md) · [relations](bigrobot-relations/README.md) · [actions](bigrobot-actions/README.md) · [tools](bigrobot-tools/README.md) · [webguard](bigrobot-webguard/README.md)
- Brand: logo sources and favicon live in [`brand/`](brand/); ink `#14171B`, paper `#F2F0EA`, signal orange `#EE5A2A`, deep teal `#2A8F7A`; serif headings, monospace labels.
- Mirrors: [GitHub](https://github.com/badhope/bigrobot) · [Gitee](https://gitee.com/badhope/bigrobot) · [GitCode](https://gitcode.com/badhope/bigrobot)

> The public repository contains no real QQ IDs, group IDs, phone numbers, emails, IPs, API keys, tokens, passwords or chat logs; tests and screenshots use placeholders. See [`CHANGELOG.md`](CHANGELOG.md) for full cleanup and update history.
