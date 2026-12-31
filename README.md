<h1 align="center">Herok Bot</h1>

<p align="center">
  <strong>Hermes Agent Kernel × Grok Bot Experience</strong><br>
  An open-source, self-hosted personal AI agent team workspace with autonomous cross-bot memory, a 135 KiB Grok-inspired PC &amp; Mobile PWA, and a strictly decoupled zero-bloat plugin architecture.
</p>

<p align="center">
  <strong>English</strong> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="docs/herok/ARCHITECTURE_PHILOSOPHY.md">Architecture Philosophy</a> ·
  <a href="personal_plugin/README.md">Plugin Reference</a> ·
  <a href="apps/personal-web/README.md">Web Client</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Kernel-Hermes%20Agent-111827?style=flat-square" alt="Hermes Agent Kernel">
  <img src="https://img.shields.io/badge/Upstream%20Code%20Patches-3%20files-10b981?style=flat-square" alt="3 Upstream Code Patches">
  <img src="https://img.shields.io/badge/Web%20Bundle-135%20KiB%20gzip-3b82f6?style=flat-square" alt="135 KiB gzip">
  <img src="https://img.shields.io/badge/Bot%20Switch-16.5%20ms-8b5cf6?style=flat-square" alt="16.5 ms Bot Switch">
  <img src="https://img.shields.io/badge/Tests-98%20Backend%20%2B%2018%20E2E-f59e0b?style=flat-square" alt="98 Backend + 18 E2E">
  <img src="https://img.shields.io/badge/License-MIT-64748b?style=flat-square" alt="MIT License">
</p>

<p align="center">
  <img src="docs/herok/screenshots/desktop-memory-inspector.png" alt="Herok Bot 3-column desktop workspace with 12 distinct bot mascots, Markdown chat, and autonomous cross-bot memory inspector" width="100%">
</p>

---

## Why Herok Bot?

**Herok Bot** fuses two ideas into one self-hosted personal AI workspace:

- **Hermes** ([`NousResearch/hermes-agent`](https://github.com/NousResearch/hermes-agent)) — a battle-tested, model-agnostic multi-profile AI agent kernel with toolsets, cron automations, skills, and prompt-cache discipline.
- **Grok Bot** — a calm, instant, consumer-grade multi-bot messenger interface across desktop and mobile where specialized assistants collaborate quietly behind the scenes.

Instead of maintaining a fragile monolithic fork with dozens of merge conflicts, **Herok Bot** is engineered as a **strictly decoupled 3-layer system**:

1. **Pure SDK Plugin (`personal_plugin/`)** — All personal intelligence (autonomous cross-bot memory distillation, team event bus, bot studio, handoff briefs, proactive triage, Web Push, and social connectors) lives inside a standard Hermes SDK plugin with **0 private core imports**.
2. **Independent Lightweight PWA (`apps/personal-web/`)** — A standalone React 19 + TypeScript + Vite web client (`135.4 KiB` gzipped vs. `2.82 MiB` upstream Desktop) with enforced zero-coupling checks so upstream Desktop, CLI, and Gateway remain completely untouched.
3. **Hard Upstream Patch Budget (`patches/manifest.yaml`)** — Automated CI gates cap upstream file modifications (`max_upstream_files: 5`; only 3 minimal code patches today), making rebasing onto the latest `NousResearch/hermes-agent` a 5-minute routine.

Read the full design rationale in [**Architecture & Engineering Philosophy**](docs/herok/ARCHITECTURE_PHILOSOPHY.md).

---

## Visual Tour

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/desktop-dark-chat.png" alt="Dark mode proactive report with inline chart and 12 mascots" width="100%">
      <br><sub><b>Proactive Reports &amp; 12 Distinct Mascots (Dark)</b> — Synthetic cron triggers stay hidden; only clean reports &amp; inline charts appear.</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/desktop-light-theme.png" alt="Light theme desktop workspace" width="100%">
      <br><sub><b>Adaptive Light &amp; Dark Themes</b> — Crisp typography, high-contrast surfaces, and 12 unique character avatars.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/quote-annotations.png" alt="T3-Code-inspired selection quote and multi-annotation tray" width="100%">
      <br><sub><b>Quote &amp; Multi-Annotation UX</b> — Select any passage to reply with structured quotes or stack multiple targeted annotations before sending.</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/herok/screenshots/connect-apps.png" alt="Connect Apps modal with X, Reddit, Bilibili, Douyin" width="100%">
      <br><sub><b>Connect Apps &amp; Media Sources</b> — Unified OAuth app connectors plus built-in X, Reddit, Bilibili, and Douyin shared-cache readers.</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/herok/screenshots/mobile-chat.png" alt="Herok Bot Mobile PWA chat screen" width="32%">&nbsp;&nbsp;
  <img src="docs/herok/screenshots/mobile-inspector.png" alt="Herok Bot Mobile inspector drawer" width="32%">
  <br><sub><b>Mobile-First 2-Screen PWA</b> — Native-feeling roster-to-chat navigation, Markdown tables, inline media lightbox, and Web Push support.</sub>
</p>

---

## Key Capabilities

### 1. AI-Native Autonomous Cross-Bot Memory
- **Three-Tier Memory Store**: `SharedCore` (cross-bot user facts & auto-expiring upcoming events), `TeamEventBus` (directed cross-bot milestones with TTL), and `PrivateMemory` (versioned per-bot domain notes with rollback).
- **Zero-Babysitting Distiller**: Runs automatically via `Plugin.idle_task` and after every 3 user turns to incrementally extract shared facts, schedules, and cross-bot signals across your whole bot roster.
- **Zero Token Waste & Prompt-Cache Safe**: Exits immediately at zero LLM cost when no new messages exist, never mutates the system prompt mid-conversation, and respects deletion tombstones (`suppressed_facts`) so revoked facts stay gone.
- **Full User Control**: Inspect, edit, manually trigger, roll back, or revoke any memory directly from the Right Inspector's **Memory** tab.

### 2. Instant Multi-Bot Switching (Decoupled Read vs. Boot)
- Switching assistants loads chat history immediately through a read-only REST endpoint (`/chat/history`) instead of blocking on WebSocket `session.resume` or agent cold-starts.
- A background WebSocket LRU pool keeps up to 3 active bots warm with a 30-second idle grace period.

### 3. Grok-Bot-Inspired Consumer Craft
- **Clean Proactive Streams**: Internal cron and monitor trigger prompts are suppressed consistently across chat history, sidebar previews, and memory distillation—you only see the assistant's clean message.
- **Rich Chat Composer**: Floating `+` attachment menu for real file/image uploads, paste, drag-and-drop, and cross-bot delegation—plus T3-Code-inspired text selection quoting and multi-passage annotations.
- **Bot Desktop Live Preview**: Inspect and toggle a bot's live virtual desktop (`display.status` / `display.thumbnail` / `display.start` / `display.stop`) right inside the inspector panel.
- **4-Platform Read-Only Connectors**: Shared cross-bot cache and subscription deduplication for **X (Twitter)**, **Reddit**, **Bilibili**, and **Douyin** (`fetch_media` tool + UI manager).

---

## Architecture & Verified Benchmarks

Every metric below is measured live against an isolated multi-profile Hermes gateway by [`scripts/verify_personal.py`](scripts/verify_personal.py) (`just verify-personal`):

| Metric | Herok Bot v2 (Measured) | Budget / Baseline |
|---|---:|---|
| Upstream code patches | **3 files** (`approval/smart.py`, `cron/scheduler_delivery.py`, `justfile`) | `≤ 5` total upstream files |
| Private core imports in plugin | **0** | `0` (SDK-only boundary) |
| Frontend entry JS (gzip) | **135.4 KiB** | `< 350 KiB` (vs. ~2.82 MiB Desktop) |
| Bot switch latency (median) | **16.5 ms** | `< 150 ms` |
| Cold switch history render (with 2.5 s simulated agent delay) | **363.7 ms** | Instant REST decoupled path |
| Long-chat streaming frame interval (P95, 120 msgs) | **16.7 ms** | `< 50 ms` |
| Historical message DOM mutations during streaming | **0** | `0` (virtualized / keyed stream) |
| Automated verification suite | **98 Python + 18 Playwright E2E** | All 5 gates passing |

---

## 2-Minute Local Quickstart

Try Herok Bot locally in a completely isolated temporary workspace (touches nothing in `~/.hermes`, requires no paid API key):

```bash
git clone https://github.com/TequilaPlum/herok-bot.git
cd herok-bot

# Launch an isolated demo gateway with 3 bots + 4 connectors + personal-web UI
scripts/run-in-hermes-env python -m personal_plugin.quickstart --demo
```

To run the non-interactive smoke test or the full 5-gate verification suite:

```bash
# Quick end-to-end smoke test
scripts/run-in-hermes-env python -m personal_plugin.quickstart --smoke

# Full 5-gate harness: patch budget, SDK surface, 98 Python tests, frontend build, 18 Playwright E2E
just verify-personal
```

> **Note for users with custom PyPI mirrors**: If your `~/.pip/pip.conf` points to a mirror lacking PEP 700 `upload-time` metadata, prefix commands with `UV_DEFAULT_INDEX=https://pypi.org/simple`.

---

## Self-Hosted Production Deployment (Caddy Coexistence)

Herok Bot runs side-by-side with standard Hermes CLI, Gateway, and Desktop using your existing `~/.hermes` profiles without migrating or losing any data:

1. **Enable the plugin** in your Hermes profile's `config.yaml`:
   ```yaml
   plugins:
     enabled:
       - hermes-personal
   ```
   Link `personal_plugin/` into `~/.hermes/plugins/hermes-personal` (or run `python -m personal_plugin.install_dev`).

2. **Build the static PWA** (`apps/personal-web/dist/`):
   ```bash
   cd apps/personal-web
   pnpm install --ignore-workspace --frozen-lockfile
   pnpm run build
   ```

3. **Serve behind Caddy** (one-origin proxy for static PWA + Hermes Gateway API/WebSocket):
   ```caddyfile
   bot.example.com {
       encode zstd gzip

       @api path /api/* /auth/* /ws /ws/*
       handle @api {
           reverse_proxy 127.0.0.1:9119
       }

       handle {
           root * /opt/herok-bot/apps/personal-web/dist
           try_files {path} /index.html
           file_server
       }
   }
   ```

---

## Tracking Upstream Hermes Agent

Because all custom capabilities live inside `personal_plugin/` and `apps/personal-web/` while core touches are strictly bounded by [`patches/manifest.yaml`](patches/manifest.yaml):

```bash
git remote add upstream https://github.com/NousResearch/hermes-agent.git
git fetch upstream
git rebase upstream/main
just verify-personal
```

---

## Repository Layout

```text
herok-bot/
├── personal_plugin/          # Layer 1: Pure Hermes SDK plugin (memory, studio, handoff, proactive, connectors)
├── apps/personal-web/        # Layer 2: Standalone Grok-inspired React 19 + Vite PWA + 18 Playwright E2E tests
├── patches/                  # Layer 3: Hard patch budget manifest & upstream diff audit
├── scripts/verify_personal.py# Unified 5-gate verification harness (`just verify-personal`)
├── docs/herok/               # Architecture philosophy & showcase screenshots
└── ...                       # Clean upstream NousResearch/hermes-agent kernel
```

---

## Credits & License

- Built on top of [**Hermes Agent**](https://github.com/NousResearch/hermes-agent) by [Nous Research](https://nousresearch.com).
- UI interaction craft inspired by **Grok Bot** and **T3 Code**.
- Released under the [MIT License](LICENSE).
