<img src="brand/bigrobot-logo-256.png" width="88" height="88" alt="BigRobot logo" />

# BigRobot

**Signal Desk · An open-source AI Agent operations and safety platform for group chats**

[简体中文](README.md) | English

**Jump to:** [Preview](#preview) · [Plugins](#plugins) · [Quick start](#quick-start) · [Console theme template](#console-theme-template) · [Shell clients](#shell-clients) · [Brand and visual](#brand-and-visual) · [Security and privacy](#security-and-privacy) · [Project layout](#project-layout) · [Development and verification](#development-and-verification) · [Documentation](#documentation)

BigRobot is an open-source AI Agent operations and safety platform for group chats. Built on [LangBot](https://github.com/langbot-app/LangBot) 4.12+, it brings a plugin runtime, group safety guardrails, persona and memory, risk-tiered action auditing, the Signal Desk console and Windows / Android clients into one system. The public repository ships 7 generic plugins, 21 neutral persona cards (the default demo persona is `demo` / 小满, plus 5 classic-literary satire placeholder cards), the generic console visual template and the generic client shells. It **does not contain any private content for a real operating persona, real accounts, group IDs, personal preferences or deployment secrets**.

> Real personas (character cards, reply libraries, stance strategies, sticker assets, etc.) belong to the deployment side: keep them in your own private overlay or private build directory, and do not commit them to this repository or its history.

## Preview

The screenshots below come from the generic placeholder template in `frontend-theme/preview.html` (`DEMO CONSOLE` with demo data) and the generic connection page in `clients/desktop/setup.html`. They contain no real deployment URL, account, persona content or operational data.

| Light theme | Dark theme |
| --- | --- |
| ![Signal Desk theme, light](docs/screenshots/theme-light.png) | ![Signal Desk theme, dark](docs/screenshots/theme-dark.png) |

| Mobile layout | Desktop client connection page |
| --- | --- |
| ![Signal Desk mobile layout](docs/screenshots/theme-mobile.png) | ![BigRobot desktop client connection page](docs/screenshots/client-setup.png) |

## Plugins

| Plugin | Directory | Purpose |
| --- | --- | --- |
| Persona and quality gate | `bigrobot-persona/` | Persona card injection, image understanding, reply quality rules, persona guard, optional LLM rewrite/regenerate (1-3 rounds via `gate_max_rounds`), evaluation harness |
| Group guard | `bigrobot-guard/` | Ingress rate limit / busy lock, prompt-injection and sensitive-input guard, output leak blocking, human-like pacing, loop guard |
| Emotes and memes | `bigrobot-emotes/` | QQ face rendering, configurable sticker library, `[表情包:关键词]` tag, human-like segmented sending |
| Member impressions | `bigrobot-relations/` | Name / nickname / note memory, similar-note merge and keyword recall (`/印象 搜`, `recall_memory`), recent group context, on-demand history fetch (`onebot_config_dir`) |
| Action risk control | `bigrobot-actions/` | Action risk tiers, approvals (`/actions show` detail view), hash-chained audit log with offline export verifier, optional group card sync |
| Daily tools | `bigrobot-tools/` | Time, weather, calculator, unit conversion |
| Safe fetching | `bigrobot-webguard/` | SSRF-guarded fetching and search (public-IP pinned connections against DNS rebinding), Markdown-structured web / text / PDF / Word extraction |
| Console theme template | `frontend-theme/` | Reusable Signal Desk console visual system (light/dark tokens + static demo page), no real brand or data |

See each plugin's `README.md` for configuration details. All 7 plugins keep config parsing in `bigrobot_*_core/config.py`, with unit tests asserting parity against `manifest.yaml` defaults.

## Quick start

```bash
# Build and test inside each plugin directory
cd bigrobot-persona && python -m pytest tests -q && lbp build
cd ../bigrobot-guard && python -m pytest tests -q && lbp build
# ... repeat for the other plugins

# Install the resulting .lbpkg files in LangBot and follow each plugin README
```

- Requires LangBot 4.12+ (plugins depend on the `langbot_plugin` SDK).
- The plugin ships 21 built-in persona cards; the 5 literary satire cards use `{{slot}}` placeholders with neutral public defaults (no real brands, regions, countries or people). Override slots per card via `persona_slot_overrides` or a private overlay.
- The default demo persona `demo` (小满) only illustrates the framework. To add your own persona, create `bigrobot_persona_core/data/characters/<id>.json` and set `default_persona`.
- For custom strategies or content, keep a private overlay: override persona cards or plugin sources in a private build directory and package there, committing only generic fixes back to this repository.

## Console theme template

`frontend-theme/` ships a business-agnostic console template: `theme.css` defines light/dark tokens and component styles, and `preview.html` is a static demo page with placeholder data. Classes use the `sd-` prefix and the default brand is `DEMO CONSOLE`; replace the placeholder names and data when integrating it into your own console. See [`frontend-theme/README.md`](frontend-theme/README.md).

## Shell clients

`clients/` provides two generic client shells decoupled from any deployment (v1.2.5):

- **Desktop (`clients/desktop/`)**: Electron portable single EXE with named environment profiles, config import/export, `/healthz` diagnostics, offline recovery page, system tray, background health monitoring with exponential backoff and notifications, silent start to tray, download notifications, window state persistence and portable exe packaging.
- **Android (`clients/android/`)**: zero-dependency native WebView shell with recent URLs, file chooser, native JS dialogs, DownloadManager and `blob:` export downloads, auto-reconnect when the network returns, renderer crash recovery, a ⋮ menu for share/copy/about, adaptive icon and self-signed APK build.
- Both come with runnable unit tests. Clients only load the remote console and embed no account passwords, bot logic or business data; signing certificates and real deployment configs never enter the repository. Details: [`clients/README.md`](clients/README.md) (Chinese).

## Brand and visual

BigRobot's visual language is **Signal Desk**: ink (`#14171B`), warm paper (`#F2F0EA`), signal orange (`#EE5A2A`) and deep teal (`#2A8F7A`). Serif display headings, monospace labels, and a console that reads like a live signal desk. The logo is a geometric “团” mark inside a dark rounded square.

- Logo files: [`brand/bigrobot-logo.png`](brand/bigrobot-logo.png) (512px), [`brand/bigrobot-logo-256.png`](brand/bigrobot-logo-256.png), [`brand/bigrobot-logo.svg`](brand/bigrobot-logo.svg), [`brand/bigrobot-logo.webp`](brand/bigrobot-logo.webp), [`brand/bigrobot-favicon.ico`](brand/bigrobot-favicon.ico)
- Theme files: [`frontend-theme/theme.css`](frontend-theme/theme.css), [`frontend-theme/preview.html`](frontend-theme/preview.html)

## Security and privacy

- The public repo contains no real QQ numbers, group IDs, phone numbers, emails, IPs, API keys, tokens, passwords or group chat logs; examples and tests use placeholders only.
- Private persona content, reply libraries and real deployment configuration stay in local private directories or encrypted private backups, never in public repos or commit history.
- Before committing, check that character cards, READMEs, tests, screenshots and commit messages contain no private data.
- The repository keeps a clean single-commit history with no old projects, old screenshots, old build packages or old branches. Full cleanup details are in [`CHANGELOG.md`](CHANGELOG.md) (Chinese).

## Project layout

```text
bigrobot-persona/      persona cards + persona injection + output quality gate
bigrobot-guard/        group guard / anti-spam / injection and leak protection
bigrobot-emotes/       emotes / meme library / segmented sending
bigrobot-relations/    member impressions / recent group context / history tools
bigrobot-actions/      action risk control / approvals / audit log
bigrobot-tools/        daily tools
bigrobot-webguard/     safe fetching and search
frontend-theme/        generic console theme template (Signal Desk, placeholder data)
clients/               Windows desktop / Android shell clients (generic templates)
brand/                 BigRobot logo sources and exports
docs/screenshots/      generic template screenshots used in this README
CHANGELOG.md           cleanup and change log
README.en.md           English README
```

## Development and verification

Latest local verification (2027-01-01):

- 7 plugins: `ruff` (F/E9/B) passes; `pytest` 543 tests pass (persona 95 / guard 115 / actions 83 / emotes 64 / relations 73 / webguard 96 / tools 17); `lbp build` succeeds for all 7 `.lbpkg` packages.
- Console theme template and desktop setup page: headless Chromium screenshot review passed (light/dark, 1280×982 setup page without overflow).
- Desktop client: `cd clients/desktop && node --test test/*.test.cjs` 18 tests pass (lib 14 + version consistency 1 + bridge contract 1 + IPC sender contract 1); `node --check main.cjs / lib.cjs / preload.cjs` passes.
- Android: `ShellUtilsTest` 71 JVM assertions pass (compiled with ECJ); no Android SDK is available here, so no APK was built.

## Changelog

- **2027-01-01**: Round 19 deep check across six plugins and both clients — actions (`import_state` whitelist rebuild/sanitization, executor exception marks approval `failed` instead of stuck `executing`, approver origin spoof rejection, non-string redaction keys, huge group-card IDs); guard (immediate stats persistence, loop-guard capacity/mute sanitization/import dirty flag, throttle empty-chat cleanup, local filter-leak flag); persona (`load_state` override cap and huge timestamps, image data URLs, judge scores, cap ids, slot/card filtering); relations (member/group/recent caps and whitelists, recent off-by-one fix, precise `forget_member` last-speaker cleanup, OneBot host validation with no-proxy/no-redirect request opener); emotes (CQ-injection payload rejection, tag truncation, stats cleanup); webguard (fetch/search parameter clamping and checker-exception handling); desktop IPC restricted to the local setup page with a static contract test, `runHealthCheck` releases its busy flag in `finally`; Android only attaches cookies to same-origin downloads, disables auto-redirect on probe, reloads after clearing session; plugin tests 486 → **543 passed**, desktop 16 → **18 passed**, Android 66 → **71 checks**; client 1.2.5 (Android 125); fresh screenshot review.
- **2026-12-31**: Round 18 full scan and hand-written code replacement: `bandit` reports only low/not-applicable items and `vulture` only flags SDK callback parameters; Android `ShellUtils.isHealthPayload` hand-written JSON scanner accepted several malformed payloads and is replaced by strict `minimal-json` parsing (+8 assertions, 58 → **66 checks**); desktop `probeServer` now uses built-in `fetch` streaming with the same 4 KiB/overall-deadline limits, and `sameOrigin` no longer treats opaque `file:/about:/data:` origins as equal; webguard `_decode` now uses `charset-normalizer` plus BOM/meta charset handling (90 → 93) and both webguard/tools CA lookup uses `ssl.get_default_verify_paths()` (tools 15 → 17); total **486 passed**, desktop 16 passed, client 1.2.4 (Android 124); fresh screenshot review.
- **2026-12-31**: Round 17 client bridge hardening: Android `blob:` downloads now use a one-time random token flow (generated in the main process, passed through the injected script, constant-time checked and immediately consumed by `saveBase64`/`reportDownloadError`, cleared on page start/server switch/destroy), blocking same-page third-party iframes from calling the JS bridge directly; 8 new `ShellUtils` token assertions and 1 bridge-contract test; client 1.2.3 (Android 123); Android 58 checks, desktop 16 passed; fresh screenshot review.
- **2026-12-31**: Round 16 cleanup, stale-content removal and modularization: fixed stale client version literals (desktop preload/setup fallbacks, Android `MainActivity` User-Agent, `electron-smoke` assertion) with single-source resolution and a version-consistency test; removed unreferenced dead code in persona/guard/relations and ineffective `force` parameters in actions/emotes; extracted persona `media.py`, webguard `extractors.py`, and pure desktop window/setup helpers into `lib.cjs`; dropped unused Android string/color resources; plugin tests 476 → **481 passed**, desktop 12 → **15 passed**, Android `ShellUtilsTest` 50 checks; client version 1.2.2 (Android 122); fresh screenshot review.
- **2026-12-31**: Round 15 full-project audit: desktop and Android client probe/origin/state hardening; five plugins sanitize persisted state, imports/exports and malformed config (actions export shallow-copy audit-chain pollution, guard/relations/emotes dirty-state crashes, persona non-finite numbers); plugin tests 467 → **476 passed**, desktop 10 → **12 passed**, Android `ShellUtilsTest` 31 → **50 checks passed**; client version 1.2.1 (Android 121); fresh headless screenshot review.
- **2026-12-31**: Final hardening: webguard shares one connect-timeout budget across multi-IP retries (split evenly across remaining IPs) and accepts Atom `<feed>` search results (tests 85 → 88); tools hardened weather/time/unit input validation and added tool-component/command/manifest tests (8 → 15); actions `import_state` sanitizes malformed approvals (75 → 76); total 456 → **467 passed**.
- **2026-12-31**: webguard `search_web` now uses DNS-pinned connections (Host/SNI preserved, multi-IP retry, per-hop re-resolution, non-RSS and unsafe-scheme filtering) with 4 new search tests; relations OneBot HTTP resolution brackets IPv6 hosts and skips malformed hosts / out-of-range ports (tests 451 → **456 passed**).
- **2026-12-31**: Repo-wide cleanup and config modularization: all 7 plugins gained `core/config.py` (type-tolerant coercion, NaN/bool guards, range clamping, host-independent config parsing); fixed drifted manifest defaults in `emotes` and `webguard`; relations removed the legacy system-injection path, hidden config keys and hard-coded NapCat directory, adding `onebot_config_dir`; cleaned deployment-specific emote prompts/synonyms and dead code in guard/persona/actions/relations; aligned every plugin README with current commands and defaults (tests 440 → **451 passed**).
- **2026-12-30**: actions added `/actions show <ID>` approval detail and `scripts/verify_audit_export.py` offline verifier (tests 436 → 440 passed).
- **2026-12-30**: Completed the 10-station study and hardening pass: persona multi-round quality-gate rewrite (`gate_max_rounds`), guard normalization/hidden-text/context-bloat/PII guards and per-group serialized pacing, relations similar-note merge and keyword recall (`/印象 搜`, `recall_memory`), actions approver checks/bulk deny/audit-chain verification and Merkle proofs, emotes cooldown dilation, webguard DNS-pinned connections and Markdown-structured HTML/DOCX extraction, plugin background-task cleanup on installation revoke, desktop launch-at-login and `Ctrl+W` hide/close; plugin tests grew from 374 to 436 passed, all 7 `lbp build` packages succeed.
- **2026-12-27**: Positioning unified as “an open-source AI Agent operations and safety platform for group chats”; README gained a branded header, jump links, Chinese/English switch and generic template previews; added `README.en.md` and `docs/screenshots/`.
- **2026-12-27**: Shell clients upgraded to v1.2.0 (named profiles, config import/export, health monitoring backoff, Android downloads and overflow menu, etc.).
- **2026-12-27**: 7 plugins and the frontend dropped legacy compatibility and dead code; all checks pass.
- Earlier notes and cleanup details are in [`CHANGELOG.md`](CHANGELOG.md) (Chinese).

## Documentation

- [README.md](README.md): Chinese README
- [CHANGELOG.md](CHANGELOG.md): cleanup and change log (Chinese)
- [frontend-theme/README.md](frontend-theme/README.md): console theme template notes (Chinese)
- [clients/README.md](clients/README.md): desktop and Android shell clients (Chinese)
- Plugin docs: [persona](bigrobot-persona/README.md) · [guard](bigrobot-guard/README.md) · [emotes](bigrobot-emotes/README.md) · [relations](bigrobot-relations/README.md) · [actions](bigrobot-actions/README.md) · [tools](bigrobot-tools/README.md) · [webguard](bigrobot-webguard/README.md)
- Mirrors: [GitHub](https://github.com/badhope/bigrobot) · [Gitee](https://gitee.com/badhope/bigrobot) · [GitCode](https://gitcode.com/badhope/bigrobot)