# Hermes Bot (Personal Edition)

**English** | [中文](README.zh-CN.md) | [Architecture Deep Dive (中文)](PERSONAL_ARCHITECTURE.md)

[![Built on Hermes Agent](https://img.shields.io/badge/Built%20on-NousResearch%2Fhermes--agent-6366f1?style=flat-square)](https://github.com/NousResearch/hermes-agent)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=flat-square)](LICENSE)

A self-hosted personal multi-assistant system built on [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent).

Upstream Hermes provides an excellent multi-profile agent runtime, permanent bot chats, and a cross-platform WebApp/Desktop UI. **Hermes Bot (Personal Edition)** adds an opt-in personal assistant layer on top—combining the narrow-scope specialist workflow and distraction-free mobile ergonomics popularized by **Grok Bot** with **full local data ownership, prompt-cache discipline, and deterministic zero-LLM memory governance**.

> **Scope & Opt-In Design:** All personal assistant extensions activate only when `<HERMES_HOME>/personal-data/assistant-v1` is present. Without that marker, the runtime preserves upstream Hermes behavior.

---

## Why This Exists

Upstream Hermes Bot Mode is intentionally designed as a general-purpose developer container (*"a UI over profiles... no background daemons, no extra storage"*). Using it as a single-user, high-frequency daily assistant across study, job search, fitness, email triage, and daily briefings surfaced six concrete engineering gaps:

1. **Long conversations lose the thread** after side questions or context compaction, and models frequently confuse "I demonstrated this" with "the user mastered this."
2. **Flat `MEMORY.md` degrades over time**: expired deadlines linger, corrected facts reappear, deleted memories get re-extracted, and background review can leak private habits into shared skills.
3. **Cache invalidation and unnecessary compaction inflate cost**: non-OpenAI routes with ~5-minute implicit prefix caches were modeled with OpenAI's 30-minute refresh window, and background pre-compaction triggered even when net token savings were negligible.
4. **Forced-thinking models stalled on smart approval**: upstream `approval/smart.py` capped verdict output at `max_tokens=16`, which thinking models exhausted on hidden reasoning and returned empty responses, escalating routine reads to manual approval timeouts.
5. **Cloning a role leaked private state**: duplicating a profile copied `MEMORY.md` and `USER.md` alongside the role definition.
6. **Self-hosting ergonomics vs. Grok Bot**: running 6 separate Xvnc/Chromium desktops on a single VPS wastes RAM and forces repeated logins, while noisy cron outputs pollute main chats instead of arriving as quiet, actionable mobile notifications.

---

## Comparison: Upstream Hermes vs. Grok Bot vs. Hermes Bot

| Dimension | Upstream Hermes Bot Mode | Grok Bot | Hermes Bot (Personal Edition) |
|---|---|---|---|
| **Primary Target** | General multi-agent workbench & multi-host teams | Consumer specialist bots in a polished mobile UI | Single-user daily specialist bots, self-hosted end to end |
| **Memory & Governance** | `MEMORY.md` / `USER.md` + `state.db` + LLM review | Cloud-managed, opaque retention | **6-layer deterministic memory**: compaction-safe working focus, offline zero-LLM P1/P2 Dreams with 32-version rollback & forget tombstones, explicit style prefs, decaying adaptation, structured records |
| **Prompt Cache & Cost** | 30m OpenAI TTL assumption; 12% pre-compaction band; `max_tokens=16` smart approval | Managed cloud billing | **Prefix-safe per-turn injection**, per-route `route_ttl_ceilings` (e.g. `5m`), low-yield pre-compaction throttling, `max_tokens=512` thinking-model approval fix |
| **Role Creation & Privacy** | Profile cloning can copy source memory/state | Preset + guided bot creation | Atomic `create_role()` across CLI/Chat/UI; cloning copies role & skills only—**never** chat history, `MEMORY.md`, `USER.md`, or active cron jobs |
| **Proactive Alerts & Mobile** | Cron posts straight into Bot Chat | Native mobile push | **Three-way cron routing** (silent suppress / Personal Hub + VAPID-encrypted PWA Web Push with quiet hours & snooze / fail-open urgent chat alert) |
| **Cloud Browser / Desktop** | 1 profile = 1 isolated Xvnc + Chromium instance | Cloud sandbox | Optional `HERMES_SHARED_BOT_DESKTOP=1` sharing one persistent desktop/browser login state across local non-sandbox profiles |
| **Daily Chat Ergonomics** | Developer-oriented telemetry & tool traces | Clean mobile chat, minimal noise | Distraction-free chat (natural-language progress cues, `MEDIA:` artifact cards, highlight-to-quote correction, 4-chat LRU hot-swap, Grok Noir theme, mobile PWA) |
| **Data Ownership & Models** | Local & model-agnostic | Closed, vendor-locked | **100% local SQLite/files, MIT-licensed, model-agnostic** |

---

## Key Engineering Highlights

### 1. Six-Layer Deterministic Memory (`personal_pack/assistant/`)
Instead of dumping everything into one file, state is split by lifetime, scope, and write path:

| Layer | Module / Store | Scope | Governance |
|---|---|---|---|
| **L0 Base** | `SOUL.md`, `memories/{MEMORY,USER}.md`, `state.db` | Per profile | Fixed system-prompt prefix; background review strips `skill_manage` write access so private habits never leak into shared skills |
| **L1 Working Focus** | `focus.py` (`focus.sqlite3`) | Profile + rotation-stable session | Captures a 24-message snapshot *before* turn-start compaction; suspends main task during side queries (`interrupted`); tracks `taught` / `attempted` / `mastered` strictly by evidence; 72h TTL |
| **L2 Layered Dreams** | `dreams.py`, `dream_layers/` (`dreams.sqlite3`) | Per profile | Hourly **offline, zero-LLM** incremental scan inside a `PrivateNetwork=yes` systemd unit; separates permanent facts (P1) from expiring tasks/deadlines (P2); supersedes conflicts; keeps 32 rollback versions and **forget tombstones** so deleted facts never resurrect |
| **L3 Explicit Preferences** | `preferences.py` (`style.sqlite3` / `shared-style.sqlite3`) | Per profile or explicit global | Constrained 7-style grammar; persists only on explicit "from now on / default" directives; cleanly decoupled from operational permissions |
| **L4 Decaying Adaptation** | `adaptation.py`, `review.py` (`adaptation.sqlite3`) | Per profile | Stores only 8 enum codes (never raw user utterances); promotes after 2 occurrences within 3 days/10 turns; starts at 7-day TTL, caps at 14 days, and decays automatically; overridden by L3 or in-turn instructions |
| **L5 Records & Domain Index** | `hub/records.py`, `course_index.py` | Private or explicit shared | Structured ledgers managed via CLI/Skill/UI plus domain timeliness index injected on demand |

### 2. Prompt-Cache Discipline & Runtime Reliability
- **Prefix-Safe Injection** ([`agent/turn_context.py`](agent/turn_context.py)): Dynamic personal notes are merged into the current turn's user context only—never mutating past turns, never rebuilding the system prompt mid-session, and never swapping tool lists.
- **Per-Route Cache TTL Ceilings** ([`agent/prompt_cache_clock.py`](agent/prompt_cache_clock.py)): Adds `prompt_caching.route_ttl_ceilings` so routes with shorter implicit cache lifetimes (such as 5m windows) track freshness accurately.
- **Low-Yield Pre-Compaction Throttling** ([`agent/prepared_compaction.py`](agent/prepared_compaction.py)): Defers speculative background compaction when headroom is still ample and net reclaimable tokens are tiny, avoiding wasted summarization calls and cache churn.
- **Thinking-Model Smart Approval Fix** ([`approval/smart.py`](approval/smart.py)): Raises `_VERDICT_MAX_TOKENS` from `16` to `512` so forced-thinking models do not burn the entire token budget on hidden reasoning and return empty verdicts.
- **Bounded Agent Build Queue** ([`tui_gateway/builds/scheduler.py`](tui_gateway/builds/scheduler.py)): Separates interactive demand slots from speculative prewarm slots with burst-limiting so continuous traffic never starves recovery.

### 3. Grok Bot-Grade Daily UX & Mobile PWA (`apps/desktop/`)
- **Noise-Reduced Chat Experience**: Maps raw tool telemetry to concise natural-language progress hints (`simple-progress-copy.ts`), hides internal reasoning noise by default, and renders `MEDIA: <path>` outputs as clickable preview/download cards.
- **Fast Multi-Bot Switching**: Simplified Bot Messenger sidebar, dedicated mobile single-screen navigation (`bot-phone-navigation.tsx`), long-press touch actions, highlight-to-quote inline correction (`selection-quote.tsx`), and an LRU 4-chat hot-swap cap (`store/bot-tile-cap.ts`).
- **Personal Hub & Encrypted Web Push** (`apps/desktop/src/app/personal-hub/`, `personal_pack/hub/`): Unified inbox for background alerts, quiet hours, snooze, private/shared records management, and VAPID-encrypted (`aes128gcm`) Web Push to desktop and mobile PWA without sending message contents through third-party push relays.

### 4. Three-Way Cron Routing & Safe Cross-Bot Coordination
- **Notification Routing** ([`cron/scheduler_delivery.py`](cron/scheduler_delivery.py) -> [`personal_pack/hub/routing.py`](personal_pack/hub/routing.py)):
  1. **Silent suppress**: whitelisted jobs reporting `[SILENT]` or verified no-change status are suppressed without polluting chat history.
  2. **Personal Hub + Push**: routine updates go to the inbox with 30-minute fingerprint dedup and quiet-hour respect without waking the chat model.
  3. **Conservative fail-open**: errors, attachments, urgent deadlines/risks, or inbox failures always fall back to the main Bot Chat.
- **Explicit Cross-Bot Boundaries** ([`personal_pack/assistant/coordination.py`](personal_pack/assistant/coordination.py)): The root coordinator (`default`) can dispatch tasks directly to local specialist bots during user turns, while private summaries and background to-dos require an explicit, 7-day-expiring, one-command-revocable authorization ledger (`coordination.sqlite3`).

### 5. Single-Host Shared Cloud Desktop
- Setting `HERMES_SHARED_BOT_DESKTOP=1` lets local, non-sandboxed profiles under the same Hermes root share a single Xvnc/Xfce desktop, persistent Chromium login state, and unified display lease—making a 6-bot personal matrix practical on a modest VPS.

---

## System Overview

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ Client: Desktop WebApp & Same-Origin Mobile PWA (apps/desktop)          │
│ · Simplified Bot Sidebar + 4-Chat LRU Hot-Swap + Grok Noir Theme        │
│ · Personal Hub: Inbox / Quiet Hours / Snooze / Records / VAPID Push     │
│ · Quote-to-Correct, MEDIA Artifact Cards, Natural Progress Cues         │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ HTTPS (Caddy) / WS Keepalive / Basic Auth
┌───────────────────────────────────▼─────────────────────────────────────┐
│ Gateway & Web Server (hermes_cli/web_server.py + tui_gateway/)          │
│ · /api/personal/* (owner Basic Auth only)                               │
│ · Atomic role creation (profiles.create -> personal_pack/provision.py)  │
│ · Bounded AgentBuildQueue & optional HERMES_SHARED_BOT_DESKTOP=1        │
└──────────────────┬───────────────────────────────────┬──────────────────┘
                   │ Authenticated User Turn           │ Cron Delivery
┌──────────────────▼────────────────────┐  ┌───────────▼──────────────────┐
│ Turn Pipeline (agent/turn_context.py) │  │ Three-Way Notification Router│
│ · Pre-compaction 24-msg snapshot      │  │ · No change -> Suppressed    │
│ · Prefix-safe per-turn note injection │  │ · Routine   -> Personal Hub  │
│ · 5m TTL ceiling + compaction throttle│  │ · Urgent    -> Main Bot Chat │
└──────────────────┬────────────────────┘  └───────────┬──────────────────┘
                   │                                   │
┌──────────────────▼────────────────────┐  ┌───────────▼──────────────────┐
│ Cognitive & Memory Layer              │  │ Offline Daemons (deploy/)    │
│ personal_pack/assistant/              │  │ · hermes-inbox.service       │
│ · focus · dreams · preferences        │  │   (Inbox + VAPID Web Push)   │
│ · adaptation · course_index · teaching│  │ · hermes-personal-review     │
│ · coordination · metrics              │  │   (Hourly zero-LLM, offline) │
└───────────────────────────────────────┘  └──────────────────────────────┘
```

---

## Quick Start

### 1. Local Setup (Opt-In Personal Matrix)

Install Hermes using the upstream workflow (`source ./activate` or `uv`), then bootstrap the personal pack into an isolated `HERMES_HOME` (or `~/.hermes`):

```bash
# Bootstrap shared skills, scripts, and specialist bot profiles (routines disabled by default)
python3 personal_pack/bootstrap_bots.py \
  --hermes-home ~/.hermes \
  --provider openrouter \
  --model your-preferred-model \
  --auth-user admin \
  --auth-password "choose-a-strong-password"
```

This creates the opt-in activation marker at `~/.hermes/personal-data/assistant-v1` and provisions a customizable starter matrix (Chief Coordinator, Study Assistant, Offer Tracker, Fitness Coach, Mail Butler, and AI Briefing), plus a `grokbot-migrator` skill for importing prompts and memories from existing Grok Bots.

### 2. Self-Hosted VPS Deployment (`deploy/`)

The `deploy/` directory provides idempotent scripts for Debian/Ubuntu hosts with Caddy HTTPS, 4 GB swap for Chromium, and systemd units for the gateway, encrypted push daemon, and network-isolated hourly memory review:

```bash
# 1. Configure your VPS target locally (gitignored)
cp deploy/.env.vps.example deploy/.env.vps
# Edit deploy/.env.vps with your VPS_HOST, VPS_PORT, VPS_USER

# 2. On the VPS (one-time provisioning)
bash /opt/hermes-bot/deploy/provision-vps.sh

# 3. From your local machine: build WebApp, sync, and restart
./deploy/sync-vps.sh

# 4. Enable automatic HTTPS + PWA Web Push on your domain
./deploy/enable-https.sh agent.yourdomain.com
```

### 3. Running Verification Tests

```bash
# Personal assistant memory, routing, push, and build-queue suites
./scripts/run_tests.sh \
  personal_pack/assistant \
  personal_pack/hub \
  tests/agent/test_personal_preparation.py \
  tests/tui_gateway/test_build_scheduler.py
```

---

## Known Boundaries & Trade-offs

- **Deterministic recall vs. LLM extraction**: `focus.py`, `dreams.py`, `preferences.py`, and `adaptation.py` deliberately rely on explicit rules and lexical matching instead of extra LLM calls. This guarantees zero extra token spend, offline execution, and deterministic testing, at the cost of lower recall on implicit phrasing—favoring *no memory corruption* over aggressive capture.
- **Single-owner, single-host assumption**: `/api/personal/*`, `HERMES_SHARED_BOT_DESKTOP`, and `coordination.sqlite3` assume all profiles under one Hermes home belong to one person. For multi-user or multi-host agent teams, omit `personal-data/assistant-v1` and run upstream Bot Mode directly.
- **Vertical starter templates**: `course_index.py`, `teaching.py`, and `personal_pack/skills/pass-all-exam/` are concrete examples built around academic study workflows and Canvas LMS; they can be trimmed or replaced for other personal domains.

For full design rationale and schema details, see [PERSONAL_ARCHITECTURE.md](PERSONAL_ARCHITECTURE.md).

---

## Upstream Attribution & License

This project is built on [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) and is distributed under the **MIT License** (see [LICENSE](LICENSE)).

Per upstream's **Third-Party Credentials and Fork Notice** in `LICENSE`: open-source forks and redistributions must configure their own third-party OAuth credentials and must not reuse Nous Research's registered Google Cloud OAuth Client ID.
