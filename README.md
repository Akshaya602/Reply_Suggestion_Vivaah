# Vivaah Smart Reply

A matrimonial-chat assistant with two capabilities: **reply suggestions** (help you respond to an incoming message) and **silence reinitiation** (gently nudge a match's conversation back to life after it's gone quiet). Both run through the same retrieval → LLM → safety pipeline, are fully gated by user settings, and ship with a working chat UI, an analytics dashboard, and ops instrumentation — not just a backend proof of concept.

This repo was built phase by phase (0–10), each phase backed by real automated tests and a live browser walkthrough before being marked done. The phase-wise build log is summarized at the bottom of this file.

## Table of contents

- [Tech stack](#tech-stack)
- [Features](#features)
- [Architecture](#architecture)
- [End-to-end workflow](#end-to-end-workflow)
- [Approaches used](#approaches-used)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Running the app](#running-the-app)
- [API reference](#api-reference)
- [Testing](#testing)
- [Known limitations](#known-limitations)
- [Build history (phases 0–10)](#build-history-phases-0-10)

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Language | Python 3.10 | Async throughout (`asyncio`/`await`) for the DB, cache, and LLM calls |
| API | FastAPI + Uvicorn | Async-native, Pydantic-validated request/response models, auto-generated OpenAPI |
| Database | MongoDB (via **Motor**, the async driver) | Flexible document schema for profiles/suggestions that grew field-by-field across phases without migrations |
| Cache & scheduling | Redis (via `redis.asyncio`) | Sorted-set scheduling for the silence-check sweep; simple TTL cache for profile lookups; fixed-window rate limiting |
| Retrieval | `sentence-transformers` (`all-MiniLM-L6-v2`) + `faiss-cpu` | Fast, free, offline semantic matching against the curated reply/topic pattern bank |
| Generation | Google **Gemini** (`google-genai`, model `gemini-2.5-flash`) | JSON-mode structured output, profile/tone/style-aware prompting for anything retrieval can't handle |
| Validation | Pydantic v2 | Single source of truth for both DB documents and API schemas |
| Frontend | Vanilla HTML/CSS/JS (no framework, no build step, no CDN) | Two self-contained pages (`index.html`, `analytics.html`) served directly by FastAPI |
| Testing | pytest + `pytest-asyncio` + `httpx` (ASGI transport) | ~50 tests, almost all integration tests against real Mongo/Redis rather than mocks |
| Infra | Docker Compose | Local MongoDB 7 + Redis 7 with named volumes |

## Features

### 1. Reply suggestions
When a message comes in, the recipient gets 1–3 short, **editable** reply suggestions — never auto-sent.

- **Fast path first**: a curated bank of common reply patterns (thanks, agreement, humor, decline, questions, compliments, greetings, small talk, apology, excitement) is matched via sentence-embedding similarity (FAISS) with MMR re-ranking so the 1–3 shown are never near-duplicates.
- **LLM fallback**: anything the fast path isn't confident about goes to Gemini, prompted with both users' profiles (location, community, hobbies, values, bio), the recipient's own recent writing style (few-shot), and their tone preference (warm / formal / casual).
- **Safety-checked before display**: every candidate — from either path — is screened for toxicity, premature intimacy, scam/manipulation patterns, and fabricated facts (claims about the other person's profession/location that aren't actually in their profile) before it can become a chip. Unsafe ones are still logged (for the review queue) but never shown.
- **Feedback loop**: every shown suggestion is tracked as `used`, `edited`, or `ignored`, feeding the analytics dashboard.

### 2. Silence reinitiation
Detects matches that have gone quiet and offers a low-pressure topic nudge — to the *right* person, not just anyone.

- **Adaptive threshold**: default 48h silence, auto-adjusted by how fast that specific pair usually messages (24h for fast responders, 96h for naturally slow ones).
- **Frequency capped**: at most one nudge per week per match, and nudging stops automatically after two nudges in a row go unanswered.
- **Directionality**: the nudge only ever goes to whoever *owes* a reply — never to the person who already sent the last message and is waiting.
- **Grounded topics**: suggestions come from the two profiles' shared or complementary hobbies (e.g., both like trekking → "Ask about their last trek"), through the same retrieval → LLM → safety pipeline as replies.

### 3. Settings
Independent toggles for reply suggestions and nudges, plus a tone preference — read fresh on every request, so flipping a toggle takes effect on the very next message with no restart.

### 4. Analytics dashboard (`/analytics`)
Real numbers computed from logged suggestions/feedback: acceptance rate by feature and tier, reinitiation acceptance rate, safety-flag rate, a week-over-week trend, and two ranked tables — which retrieval patterns are actually landing (candidates to promote/demote) and which LLM tone has the worst edit rate (where prompt work would help most). The same page also surfaces the **safety review queue** — every `flagged` suggestion (premature intimacy, fabricated facts) with an Approve/Block action, backed by `GET /api/safety/queue` and `POST /api/safety/queue/{id}/resolve`.

### 5. Ops hardening
A Redis-backed profile cache with hit-rate stats, a rate limiter on the two LLM-triggering endpoints, a safety-queue backlog check, per-tier latency budgets, and a load test proving the silence-check scheduler's own throughput.

## Architecture

Every suggestion — reply or reinitiation — goes through the same pipeline:

```mermaid
flowchart LR
    A[Incoming message /\nsilence threshold crossed] --> B{Retrieval tier\nFAISS + MMR}
    B -- confident match --> E[Safety filter]
    B -- not confident --> C{LLM tier\nGemini, tone + profile-aware}
    C -- success --> E
    C -- failure --> D[Static fallback]
    D --> E
    E -- pass --> F[Shown to user]
    E -- flagged/blocked --> G[Persisted, never shown\nenters review queue]
```

- **Retrieval tier** (`retrieval/`) — a curated pattern bank embedded with `all-MiniLM-L6-v2`, searched via an in-memory FAISS `IndexFlatIP`. Cheap, instant, no network call. Two guardrails keep it from firing when it shouldn't: messages that look like a question (trailing `?` or a leading interrogative word) skip the bank entirely and go straight to the LLM tier, since a static pattern list can list things to ask but can never answer something specific; and the confidence threshold for replies is `0.55` (not the reinitiation tier's `0.40`), so ambiguous short messages fall through to the LLM tier instead of matching a topically-similar but contextually-wrong canned line.
- **LLM tier** (`llm/`) — Gemini (`gemini-2.5-flash`), prompted with both profiles, tone, few-shot style examples, **and the last ~8 messages of the actual conversation** (labeled `You:`/`Them:`) so replies respond to what was actually just said instead of treating each message as if it's the first one — plus an explicit instruction not to re-ask a question that's already been answered earlier in the thread. Falls back to a static tone-appropriate reply if the call fails for any reason.
- **Safety filter** (`safety/`) — regex-based toxicity/premature-intimacy/scam checks (block outright) plus a fabricated-fact heuristic cross-checking claims against the real profile (flag for human review).
- **Orchestration** (`orchestrator/`) — `reply_service.py` and `reinitiation_service.py` wire the tiers + safety filter + persistence together; `common.py` holds the shared candidate-normalization/persistence logic both use.
- **Data layer** (`db/`) — MongoDB via Motor (async) for users/profiles/matches/messages/suggestions/feedback; Redis for the silence-check schedule and the profile cache.
- **API + UI** (`api/`, `frontend/`) — a FastAPI app serving two static pages (`/` chat demo, `/analytics` dashboard) and the REST endpoints behind them.
- **Ops** (`ops/`) — cache, rate limiting, safety-backlog alerting, latency budgets — cross-cutting concerns layered on top without changing pipeline behavior.

### Data model

| Collection | Holds | Feeds |
|---|---|---|
| `users` | Identity + settings (toggles, tone) | Auth-free demo identity, gating |
| `profiles` | Location, community, hobbies, values, bio | Tone calibration, fabricated-fact checks, reinitiation topic grounding |
| `matches` | The pair, `last_message_at`, `silence_state` | Silence-threshold timing, directionality |
| `messages` | Sender, text, timestamp | Style history, threshold trend calculation |
| `suggestions` | Type (reply/reinitiation), tier, text, `safety_status`, `pattern_id`/`category`/`tone` | What gets shown, the safety review queue, analytics |
| `feedback` | `used`/`edited`/`ignored` + optional rating, linked to a suggestion | Analytics, retrieval-bank curation |

### Silence-check scheduling

Redis holds a sorted set (`vivaah:silence_schedule`) of `match_id → next-recheck-time`. Whenever a message is sent, the match gets rescheduled for a recheck. A sweep (`run_silence_check_sweep`) pops everything due, re-validates the real threshold/cooldown/stop-after-two-ignored rules per match, and only generates a nudge for matches that are still genuinely due — Redis is just "come back and look at this one," the actual decision always happens at check time.

## End-to-end workflow

### Reply suggestion, step by step

1. **Match B sends a message.** `POST /api/messages` with `want_suggestions: true` calls `orchestrator/reply_service.handle_incoming_message`.
2. **Persist + reschedule.** The message is saved (`db/repositories.add_message`), which also updates the match's `last_message_at`; the silence-check schedule is refreshed so this match doesn't get nudged while it's clearly active.
3. **Gate check.** If recipient A has turned reply suggestions off (`Settings`), the pipeline stops here and returns `tier: "disabled"` — no retrieval, no LLM call, nothing generated.
4. **Gather context.** Both profiles are fetched (through the Redis-backed cache), plus A's last 5 messages in this match (writing-style few-shot examples) and A's tone preference.
5. **Retrieval tier.** If the incoming text looks like a question, this tier is skipped entirely (see Architecture above). Otherwise the text is embedded and matched against the FAISS pattern bank; a confident hit (cosine similarity ≥ 0.55) short-circuits straight to safety — no network call, sub-200ms.
6. **LLM tier (only if retrieval wasn't confident, or was skipped for a question).** The recipient's last ~8 conversation messages (both sides) are fetched separately from the style examples and formatted as a labeled transcript. Gemini is prompted with both profiles, A's tone, A's writing style, that transcript, and the incoming message; asked for 1–3 short reply strings in JSON, with an explicit instruction to use the transcript for context and not repeat an already-answered question. Any failure (quota, network, malformed response) falls back to a static, tone-appropriate reply instead of erroring out.
7. **Safety filter.** Every candidate — from whichever tier produced it — is checked for toxicity/scam patterns (→ `blocked`), premature intimacy or a fabricated claim about B's profile (→ `flagged`), or neither (→ `pass`).
8. **Persist everything, show only what passed.** All candidates are written to `suggestions` regardless of status (so flagged/blocked ones still enter the review queue); only `pass` ones are marked `shown_at` and returned to A as chips.
9. **A acts on a chip (or doesn't).** Clicking a chip fills the composer (still editable); sending logs `used` (sent verbatim) or `edited` (changed first); the chips not picked, or all of them if dismissed, are logged `ignored`. This is what the analytics dashboard reads back.

### Silence reinitiation, step by step

1. **The scheduler wakes up** (`run_silence_check_sweep`) and pops every match whose Redis recheck-time has passed.
2. **Re-validate, don't trust the schedule blindly.** For each match: skip if the conversation never really started; skip if nudging has already stopped after two ignored nudges in a row; skip if still within the 7-day cooldown since the last nudge; skip if the pair's own trend-adjusted silence threshold (24h/48h/96h, based on their historical message cadence) hasn't actually elapsed yet.
3. **Resolve direction.** Whoever did *not* send the last message is the one who owes a reply — that's who gets the nudge, never the person already waiting.
4. **Gate check.** If that recipient has nudges turned off, skip — same as the reply pipeline.
5. **Ground the topic.** Take the two profiles' shared hobbies (or, failing an overlap, a union of both) as tags, and run the same retrieval → LLM → safety pipeline as replies, just prompted for a topic suggestion instead of a reply.
6. **Persist, mark shown, reschedule.** Same persistence rules as replies; the match's `silence_state` (`nudge_count`, `last_nudge_at`) is updated, and it's rescheduled a full week out — the earliest the frequency cap would allow another nudge anyway.

## Approaches used

- **Retrieval-first, LLM-as-fallback, not LLM-always.** Common, low-stakes messages ("thanks!", "haha same") are answered from a curated, pre-vetted pattern bank via embedding similarity — instant, free, and impossible to hallucinate from. The LLM is reserved for genuinely novel input, keeping latency and cost down without sacrificing coverage.
- **MMR re-ranking for diversity, not just top-k.** Taking the top-3 nearest patterns by similarity alone tends to return near-duplicates (three phrasings of "thanks"). Maximal Marginal Relevance re-ranks the candidate pool to balance relevance against difference from what's already been picked.
- **Safety as a universal gate, not a per-tier concern.** The safety filter doesn't know or care whether a candidate came from the pattern bank or Gemini — everything funnels through one `evaluate_candidate` function before it can reach a user, so there's exactly one place to audit or extend the rules.
- **Tone via prompt engineering, not separate fine-tuned models.** Warm/formal/casual are distinct instruction strings injected into the same Gemini prompt — proven in testing by asserting the instruction actually changed the prompt and, separately, that it produces genuinely different completions live.
- **Heuristic-first fact-checking, deliberately narrow.** Fabricated-fact detection uses a curated profession-keyword list plus a location-assertion pattern ("in/from/based in X"), cross-checked against the real profile — a documented, honest starting point rather than a general-purpose NLI fact-checker that wasn't feasible to build reliably at this stage.
- **Directionality as a first-class rule, not an afterthought.** The reinitiation feature explicitly tracks who sent the last message so nudges never go to someone who's already done their part and is waiting — this is enforced in `evaluate_match`, not left to chance.
- **Redis as a hint, not a source of truth.** The silence-check schedule tells the sweep *when to look*, but every decision (threshold, cooldown, stop-after-ignored, directionality, settings gate) is re-derived from MongoDB at check time — so a stale or approximate schedule entry can never cause an incorrect nudge.
- **Settings checked live, never cached.** Both pipelines read `reply_suggestions_enabled`/`nudges_enabled` fresh from Mongo on every call, so toggling a setting takes effect on the very next event with no restart or cache invalidation to think about.
- **Audit trail over silent dropping.** Every generated candidate is persisted regardless of safety verdict — blocked and flagged ones just never get `shown_at` set — so the review queue and analytics have a complete record, not just the happy path.
- **A static pattern bank can't answer a question, so it shouldn't try.** Early testing showed a real message like "do you have any plans this weekend?" matching near-verbatim to the bank's `simple_question_back` category — which is questions to *ask*, not answers — producing suggestions that fired an unrelated question straight back instead of answering. Any incoming text that looks like a question now bypasses retrieval unconditionally and goes to the LLM tier, which can actually reason about what's being asked.
- **A reply prompt without conversation history is a reply to nothing.** The LLM tier originally saw only the single incoming message plus profiles — it had no idea what had already been said, so it would re-ask questions the recipient had already answered or ignore a detail the match had just revealed. The fix was to pass the recent back-and-forth (not just the recipient's own messages, which are still used separately for *style*) as an explicit transcript, plus a direct instruction not to repeat ground already covered.
- **Retrieval's confidence bar reflects what it's allowed to be wrong about.** Raising the reply threshold from 0.40 to 0.55 was a deliberate trade: retrieval candidates are context-free canned text, so it should only ever fire when the match is close enough that context barely matters ("thanks!", "haha same") — anything more ambiguous is cheap insurance to route to a tier that can actually read the conversation.

## Project structure

```
├── api/                  FastAPI app: routes, request/response schemas, demo data seeding
├── analytics/            Metrics computed from suggestions + feedback (acceptance rates, pattern/tone performance)
├── db/                   MongoDB (Motor) + Redis clients, Pydantic models, repository (CRUD) layer
├── frontend/             Self-contained HTML/CSS/JS — index.html (chat demo), analytics.html (dashboard)
├── llm/                  Gemini client, tone instructions/fallbacks, prompt-building generator
├── ops/                  Profile cache, rate limiter, safety-backlog alerts, latency budgets
├── orchestrator/         Wires retrieval → LLM → safety → persistence for both capabilities
├── retrieval/            Seed pattern bank, FAISS index, MMR diversity selection, tier router
├── safety/               Toxicity/intimacy/scam pattern rules, fabricated-fact heuristic, the filter itself
├── tests/                pytest suite — one file per module/phase, ~50 tests
├── docker-compose.yml    Local MongoDB + Redis
├── requirements.txt
└── .env.example
```

## Getting started

### Prerequisites

- Python 3.10+
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (for local MongoDB + Redis) — must be **running** before you start the app or tests
- A [Gemini API key](https://ai.google.dev/) (free tier works; see the note on quotas below)

### Steps to run the app

1. **Clone and install dependencies**

   ```bash
   git clone <this-repo>
   cd Reply_suggestion_Vivaah
   pip install -r requirements.txt
   ```

2. **Create your `.env` file**

   ```bash
   cp .env.example .env
   ```

   Open `.env` and set `GEMINI_API_KEY`. The `MONGODB_URI` / `REDIS_URL` values already match what `docker-compose.yml` exposes, so leave those as-is for local development.

3. **Start MongoDB + Redis** (open Docker Desktop first if it isn't already running)

   ```bash
   docker compose up -d
   ```

4. **Start the FastAPI server**

   ```bash
   python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
   ```

5. **Open the app** — see the links below.

To stop: `Ctrl+C` the uvicorn process, then `docker compose down` (add `-v` to also wipe the local Mongo/Redis data volumes).

## Running the app

Once uvicorn is up, open:

- **http://127.0.0.1:8000** — the chat demo, laid out as three panes: a **conversation list** on the left, the **chat** in the middle, and the active match's **full profile** (plus your own, editable) on the right. There's no real auth/matching yet, so it seeds one fixed demo match ("You" vs. a profile named "Ananya") the first time it's loaded. Use the quick-pick buttons (or the free-text field) to simulate a message *from* them — that's what triggers the suggestion chips. Your own composer at the bottom sends as "You" and never triggers suggestions for yourself (that's the recipient's job, correctly, per how the pipeline works). There's also a button to simulate the conversation going quiet, which shows the reinitiation card. On narrow screens the left/right panes collapse into slide-over panels (hamburger / profile icons in the header).
- **http://127.0.0.1:8000/analytics** — the dashboard, populated from whatever you've generated by using the chat demo (and by the test suite, if you've run it against the same Mongo instance).
- **http://127.0.0.1:8000/api/ops/health** — raw JSON ops health check (cache hit rate, safety-queue backlog).

Settings (the gear icon) let you toggle reply suggestions / nudges and change tone — changes apply immediately, no restart needed.

### Testing against multiple profiles

The left pane lists every conversation "You" have; the **+** button opens a form to add a new match persona (name, location, community, hobbies, values, bio) and immediately starts a brand-new, empty conversation with it — the easiest way to confirm the pipeline works end-to-end from scratch: create a profile, send a simulated message, watch the suggestion chips appear grounded in what you just entered. Click any conversation in the list to switch to it; your last-selected conversation is remembered (`localStorage`) across page reloads. The right pane shows the full profile (location/community/hobbies/values/bio) of whoever you're chatting with, **and** your own profile with an edit (pencil) button — since the "You" side of every prompt (LLM tone/style, reinitiation grounding) is just as real as the match's, you can edit it the same way. Every profile is a real `users`/`profiles`/`matches` document, so what you enter actually feeds the LLM prompt, the fabricated-fact checker, and reinitiation topic grounding — not just cosmetic.

## API reference

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Chat demo page |
| `GET` | `/analytics` | Analytics dashboard page |
| `GET` | `/api/demo/context` | Idempotently seeds/returns the fixed demo match + full profiles for both sides; pass `?match_id=` to fetch a specific conversation's context instead |
| `GET` | `/api/demo/matches` | List every match "You" has, with the other person's profile summary + last message (for the conversation list) |
| `POST` | `/api/demo/matches` | Create a new persona (name, location, community, hobbies, values, bio) matched against "You", for testing against different profiles |
| `PATCH` | `/api/demo/profile` | Update "You"'s own profile (location, community, hobbies, values, bio) |
| `GET` | `/api/matches/{match_id}/messages` | Message history for a match |
| `POST` | `/api/messages` | Send a message; `want_suggestions: true` runs the full reply pipeline |
| `POST` | `/api/suggestions/{id}/feedback` | Log `used` / `edited` / `ignored` for a shown suggestion |
| `POST` | `/api/demo/trigger-reinitiation` | Demo-only: force-generate a reinitiation nudge, bypassing the real threshold/cooldown checks |
| `GET` / `PATCH` | `/api/demo/settings` | Read/update the demo user's toggles and tone preference |
| `GET` | `/api/analytics/summary` | All analytics metrics in one payload |
| `GET` | `/api/safety/queue` | List suggestions currently `flagged` for human review |
| `POST` | `/api/safety/queue/{id}/resolve` | Resolve a flagged suggestion to `pass` (approve) or `blocked` (reject) |
| `GET` | `/api/ops/health` | Cache stats + safety-queue backlog status |

`POST /api/messages` and `POST /api/demo/trigger-reinitiation` are rate-limited (30 requests/60s per client IP) since they can trigger an LLM call.

## Testing

```bash
pytest -v
```

Requires Docker's Mongo/Redis to be running (most tests are integration tests against real instances, not mocks). One test (`test_live_tone_calibration_produces_different_completions`) makes a real Gemini call and is automatically skipped if `GEMINI_API_KEY` isn't set.

The suite includes a load test (`tests/test_load_silence_sweep.py`) that seeds ~300 synthetic matches and measures the silence-check scheduler's own throughput — it takes noticeably longer than the rest (~15–30s) since it's deliberately exercising volume.

## Known limitations

Being upfront about what this is and isn't:

- **One demo identity, no real auth/matching.** There's no account system, login, or match-discovery flow — "You" is a single fixed identity, and while you can now create and switch between multiple match personas (see "Testing against multiple profiles" above) to exercise the pipeline against different profiles, none of it is gated by real authentication.
- **Docker Desktop doesn't auto-start.** If Mongo/Redis connections fail, it's almost always because Docker Desktop's engine isn't running — open it and `docker compose up -d` again.
- **Gemini free-tier quotas are real.** You may occasionally see a `429 RESOURCE_EXHAUSTED` on the LLM tier — the code falls back to a static tone-appropriate reply automatically when this happens, and analytics/tests treat `fallback` as an acceptable outcome alongside `llm`.
- **Safety filter is a seed-stage heuristic, not a production moderation system.** The toxicity/intimacy/scam pattern lists and the fabricated-fact checker are deliberately narrow starting points (documented in `safety/rules.py` and `safety/fact_check.py`), meant to be expanded as real flagged data accumulates — not a claim of completeness.
- **Analytics and the load test are demo-scale.** Metrics are computed in Python over the full `suggestions`/`feedback` collections (fine at hundreds–low-thousands of documents); real production volume would want proper Mongo aggregation pipelines. The load test's ~20 matches/sec is a measured number for this single-process implementation, not a production capacity guarantee.
- **No alert delivery.** `ops/alerts.py` detects when the safety-review queue crosses a threshold; wiring that into a real paging system (Slack/email/PagerDuty) is a deployment-specific step this project doesn't do, since no such credentials exist here.

## Build history (phases 0–10)

This project was built in eleven reviewed phases, each with its own tests and a live verification pass:

| Phase | What it added |
|---|---|
| 0 | MongoDB + Redis foundation, Pydantic schema, legacy dead-code cleanup |
| 1 | Retrieval tier — FAISS pattern bank + MMR diversity |
| 2 | LLM tier — Gemini integration, tone calibration, fallback |
| 3 | Safety filter — toxicity/intimacy/scam rules, fabricated-fact check, review queue |
| 4 | Reply-suggestion orchestrator (backend) |
| 5 | FastAPI + the chat UI with suggestion chips |
| 6 | Silence-reinitiation scheduler + the reinitiation-prompt card UI |
| 7 | Settings (toggles + tone), gating both pipelines |
| 8 | Analytics dashboard + the `pattern_id`/`category`/`tone` tracking that makes it meaningful |
| 9 | Caching, rate limiting, safety-backlog alerting, latency budgets, scheduler load test |
| 10 | Retired the pre-existing CLI prototype and its unused deps; exposed the safety review queue (API + dashboard panel) that already existed in the repository layer but was unreachable; added multi-profile support (create/list/switch personas, editable "You" profile) with a redesigned 3-pane chat UI and SVG icons; fixed three reply-quality issues — conversation history now reaches the LLM prompt, incoming questions always route to the LLM tier, and the retrieval confidence threshold was raised from 0.40 to 0.55 |
