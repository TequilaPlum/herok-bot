# Herok Bot Architecture & Engineering Philosophy

> **Herok Bot** = **Hermes Agent** (autonomous multi-profile agent kernel) × **Grok Bot** (calm, instant, consumer-grade multi-bot workspace).

This document distills the architectural principles behind Herok Bot v2: how we moved from ad-hoc patches on a monolithic fork to a **strictly decoupled, harness-verified personal AI team platform** that tracks upstream `NousResearch/hermes-agent` cleanly.

---

## 1. The Problem With Monolithic Agent Forks

When you customize a fast-moving open-source agent framework by editing core files directly, three failure modes compound quickly:

1. **Whack-a-mole maintenance**: Fixing one UI quirk or prompt issue leaks into core gateway, CLI, or desktop files. Every upstream upgrade turns into a multi-day merge conflict.
2. **Developer console ≠ daily companion**: Full desktop workbenches ship multi-megabyte bundles optimized for debugging, logs, and configuration—not for checking in with 8–12 specialized assistants on a phone in 200 milliseconds.
3. **Siloed bots with manual babysitting**: Multi-profile isolation protects privacy, but without an autonomous cross-bot memory layer, users end up copy-pasting schedules, preferences, and milestones between assistants by hand.

Herok Bot solves all three by enforcing **hard architectural boundaries** backed by automated gates.

---

## 2. The Three-Layer Decoupled Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│  Layer 2 · Independent Client (`apps/personal-web/`, ~135 KiB gzip)  │
│  Grok-Bot-inspired PC 3-column + Mobile 2-screen PWA                 │
│  • Decoupled REST history + background WS LRU (3 warm bots)          │
│  • 12 distinct mascots, inline media, + attachments, T3-style quotes │
│  • Enforced zero-coupling to upstream Desktop (`check-boundary.mjs`) │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTP/REST + WebSocket + Web Push
┌───────────────────────────────▼──────────────────────────────────────┐
│  Layer 1 · First-Class SDK Plugin (`personal_plugin/`)               │
│  0 private core imports · Registered purely via Hermes Plugin SDK    │
│  • Memory & Autonomous Distiller (SharedCore + EventBus + Private)   │
│  • Bot Studio (blueprints, clean clone, profile metadata)            │
│  • Cross-Bot Handoff Briefs & Proactive Triage / Web Push            │
│  • 4-Platform Read-Only Connectors (X, Reddit, Bilibili, Douyin)     │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ Official Plugin SDK hooks & RPC
┌───────────────────────────────▼──────────────────────────────────────┐
│  Layer 0 · Upstream Kernel (`NousResearch/hermes-agent`)             │
│  Multi-profile Gateway · Turn Loop · Toolsets · Cron · State DB      │
│  Layer 3 · Patch Budget (`patches/manifest.yaml`: ≤ 5 upstream files)│
└──────────────────────────────────────────────────────────────────────┘
```

### Layer 1: Personal Capabilities Live in a Pure SDK Plugin (`personal_plugin/`)

Every personal subsystem is packaged as a standard Hermes plugin (`personal_plugin/plugin.yaml`) using **only public SDK primitives**:

- `Plugin.system_prompt_section`: Automatically injects team awareness, shared facts, upcoming events, and unread team milestones into every bot—without editing any bot's `SOUL.md`.
- `Plugin.idle_task` & `Plugin.on("turn.end")`: Drives autonomous background memory distillation when bots are idle or after every 3 user turns.
- `Plugin.tool`: Exposes `share_to_team`, `dispatch_task`, `queue_todo`, and `fetch_media` cleanly to models.
- `Plugin.rpc("cron.before_delivery")`: Intercepts proactive reports for priority triage, quiet hours, and Web Push routing.

An automated static gate verifies **zero private core imports** (`personal_plugin` never reaches into internal engine modules).

### Layer 2: A Purpose-Built Client (`apps/personal-web/`)

Instead of patching upstream `apps/desktop/` (a ~2.82 MiB monolithic workbench), Herok Bot ships an independent React 19 + TypeScript + Vite PWA under `apps/personal-web/`:

- **95% smaller entry bundle**: `135.4 KiB` gzipped (budget: `< 350 KiB`).
- **One mounted chat view at a time**: Strict DOM discipline prevents hidden-tab memory bloat.
- **Boundary enforcement**: `scripts/check-boundary.mjs` fails CI if `apps/personal-web/` imports anything from upstream `apps/desktop/` or workspace internals.
- **Zero-disruption coexistence**: Deployed on its own path or domain behind Caddy while upstream Hermes Desktop / CLI / Gateway remain 100% intact.

### Layer 3: Enforced Patch Budget (`patches/manifest.yaml`)

Core edits are treated as debt with an explicit budget (`max_upstream_files: 5`). Every touched upstream file must declare:

- `reason`: Why the plugin SDK cannot express it yet.
- `exit_condition`: When the patch can be deleted.
- `upstream_pr_candidate`: Whether the minimal hook belongs upstream.

Currently, Herok Bot modifies only **3 code files** (`approval/smart.py`, `cron/scheduler_delivery.py`, `justfile`) plus the two top-level READMEs. Rebasing onto the latest `NousResearch/hermes-agent` takes minutes.

---

## 3. AI-Native Autonomous Cross-Bot Memory

Manual memory maintenance breaks down as soon as you run more than two bots. Herok Bot implements a **three-tier memory architecture** driven autonomously by the runtime:

| Layer | Scope | Lifecycle | Example |
|---|---|---|---|
| **SharedCore** | All bots (or tag-scoped) | Durable facts + auto-expiring upcoming events | Communication preferences, quiet hours, release milestones |
| **TeamEventBus** | Directed (`source → target`) | TTL-bounded milestones with read receipts | Research bot flags a breaking API change to Dev bot |
| **PrivateMemory** | Single bot (`P1` / `P2`) | Versioned per-bot ledger with rollback | Domain notes, workout progression, reading list |

### Key Invariants

1. **Zero LLM calls when idle**: Watermarks track processed messages per bot. If nothing new happened, the distiller exits immediately at zero token cost.
2. **Deletion stays deleted**: Deleting or revoking a shared fact records a tombstone (`suppressed_facts`) so subsequent background runs never resurrect user-rejected facts.
3. **Prompt-prefix caching is sacred**: Mid-conversation turns never mutate the system prompt. Newly distilled facts take effect cleanly on the next session boundary, preserving provider prompt-cache hit rates.
4. **Full user sovereignty**: Every distilled fact, upcoming event, and private memory is inspectable, editable, rollbackable, and revocable directly from the Right Inspector's **Memory** tab.

---

## 4. Instant History vs. Background Agent Boot

A common UX bottleneck in multi-bot interfaces is waiting for an agent runtime or WebSocket `session.resume` handshake before rendering past messages.

Herok Bot decouples **reading** from **execution**:

- **Read path**: Switching to any bot immediately queries a read-only REST endpoint (`/chat/history`) and renders cached/fetched Markdown messages (`16.5 ms` median switch time; `~364 ms` even on cold switch with a simulated `2.5 s` agent startup delay).
- **Execution path**: WebSocket connections to bot runtimes attach asynchronously in the background via an LRU pool (keeping up to 3 recently active bots warm with a 30-second idle grace period).

---

## 5. Consumer-Grade Chat Craft

Great daily tools hide infrastructure mechanics and respect attention:

- **No synthetic trigger leaks**: Scheduled cron and monitor prompts are internal execution mechanics, not things the user "said." Herok Bot filters synthetic trigger prompts consistently across chat history, sidebar previews, and memory distillation—users only see the assistant's clean proactive message.
- **Visual identity at a glance**: 12 distinct colorful, expressive mascots ensure every assistant in a crowded roster is recognizable in peripheral vision across both dark and light themes.
- **Precision feedback UX**:
  - Floating `+` composer popover dedicated to real file/image attachments and cross-bot delegation (not manual cron forms—schedules are spoken in natural language).
  - T3-Code-inspired selection toolbar supporting one-click structured quote replies (`reply_to`) and multi-passage annotations bundled into a single focused prompt.
  - Safe AST-based Markdown rendering (`marked` lexer without raw HTML injection), inline image previews with lightbox/download, and wrapped code/JSON blocks on mobile viewports.

---

## 6. Harness-Driven Engineering

Every architectural claim above is enforced programmatically—not by convention alone. Running a single command:

```bash
just verify-personal
```

executes five deterministic gates via `scripts/verify_personal.py`:

1. **`budget`**: Verifies `git diff --name-only $(git merge-base HEAD upstream/main)` stays strictly within `patches/manifest.yaml`.
2. **`plugin`**: Validates plugin manifest, SDK surface compatibility, and zero private core imports (16 checks).
3. **`tests`**: Runs the full Python backend suite (98 tests covering memory distillation, multi-profile isolation, prompt-prefix cache invariance, proactive triage, Web Push, and 4-platform connectors).
4. **`frontend`**: Runs TypeScript typecheck, `oxlint`, zero-coupling boundary verification, Vite production build, and gzipped JS bundle size budget (`< 350 KiB`).
5. **`e2e`**: Boots a real isolated multi-profile Hermes gateway and executes 18 Playwright browser tests across desktop and mobile viewports, asserting real latency and DOM budgets (`switch < 150 ms`, `streaming frame P95 < 50 ms`, `0` historical message DOM mutations).

---

## 7. Upstream Rebase Playbook

Because personal code lives outside core modules and core touches are capped by `patches/manifest.yaml`:

```bash
git fetch upstream
git rebase upstream/main
just verify-personal
```

If an upstream release adds native support for a patch's `exit_condition`, delete the patch entry from `patches/manifest.yaml` and drop the diff—keeping the core footprint shrinking over time rather than growing.
