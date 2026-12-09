# Operations Runbook: Futures Alerts & Telegram

Last reviewed: 2026-12-06
Repository: https://github.com/zareiahmad1992-sketch/crypto-digest

## Purpose

Record operational symptoms, evidence, safe diagnostics, and corrective actions for the futures alert pipeline. Update this document whenever an incident is diagnosed or a behavior changes. Never store bot tokens, API keys, chat credentials, or other secrets here.

## Current incident: Telegram messages stopped after approximately 01:50

### Evidence inspected

- The Futures Alerts workflow declares a five-minute cron schedule (`*/5 * * * *`) and also supports manual `workflow_dispatch`.
- The nine most recent retained runs returned by the workflow-run query were all `workflow_dispatch`; no scheduled run appeared in that returned set. This is evidence that the schedule is not visibly firing in the inspected run history, not proof of the exact cause.
- The latest inspected manual run (run ID `47578670280`, 2026-12-05 22:45 UTC) completed with workflow conclusion `success`.
- Its application log contained `New entries paused: سقف ضرر روزانه (-3.1R)` followed by `run completed`.
- No `[TG-ERROR]` line appeared in the extracted portion of that run's log. The current sender returns success silently for HTTP 200, so absence of an error line does not independently prove that a Telegram message was delivered.
- The code has a periodic Radar Pulse path. It sends a status message when the pulse interval is due and updates `futures_last_pulse.txt` only after all sends return success.
- The workflow injects `BOT_TOKEN`, `CHANNEL_ID`, and `COINGLASS_API_KEY` from Actions secrets. Their presence in the workflow environment does not prove that the values are valid or that the bot can post to the target chat.
- CoinGlass returned an upgrade-plan response in the inspected run. This is a market-data entitlement issue, not a Telegram authentication result.
- XT live order execution remains disabled. These diagnostics do not place exchange orders.


### Additional timing finding (confirmed)

- The engine's previous `PULSE_INTERVAL_SEC` was `3600` seconds (one hour), not five minutes. It is now changed to `900` seconds (15 minutes) on the repair branch. The five-minute cron controls scan frequency; the heartbeat is sent on the first scan after its interval is due.
- The persisted `data/futures_last_pulse.txt` value was `1796507441`, which converts to `2026-12-05 21:50:41 UTC` / `2026-12-06 01:50:41` in Armenia (UTC+4).
- The latest inspected run started at `2026-12-05 22:45:29 UTC` / `2026-12-06 02:45:29` Armenia time. Only about 55 minutes had elapsed, so the hourly pulse was not yet due in that run. The next pulse became due at approximately `02:50:41` Armenia time, provided a scheduled/manual run occurred and the send succeeded.
- Therefore the absence of a message shortly after 01:50 is not, by itself, evidence of a Telegram outage. The stronger remaining concerns are missing visible scheduled runs and lack of an isolated Telegram send test / positive delivery logging.

### Current assessment

There are at least two independent lines to investigate:

1. **Scheduling:** recent inspected runs were manually dispatched rather than scheduled. Check whether Actions schedules are enabled, whether the default branch is active, whether the repository has been inactive long enough for scheduled workflows to be disabled, and whether GitHub is delaying or suppressing cron events.
2. **Telegram delivery:** a successful Actions job is not equivalent to a successful Telegram send. The existing sender logs non-200 errors but does not log a positive, sanitized delivery confirmation. A dedicated connectivity test should call Telegram `getMe` and then send one harmless test message to the configured chat, recording HTTP status and Telegram's `ok`/description fields without ever logging the token or request URL.

The daily-loss guard explains why new entries are paused; it should not by itself suppress the Radar Pulse status notification.

## Safe diagnostic sequence

1. Open [Futures Alerts Actions](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/workflows/futures-alerts.yml).
2. Confirm the workflow is enabled and the repository's default branch is `main`.
3. Inspect run events: scheduled runs should show event `schedule`, not only `workflow_dispatch`.
4. Run the dedicated Telegram connectivity workflow manually. It must:
   - fail clearly if either secret is absent;
   - call `getMe` first;
   - send one clearly labeled test message to the configured `CHANNEL_ID`;
   - log only HTTP status, Telegram `ok`, sanitized description, and bot username;
   - never print the token, token-bearing URL, request headers, or secret values.
5. If `getMe` fails with 401, rotate the bot token in GitHub Actions Secrets and update it only there.
6. If `getMe` succeeds but `sendMessage` fails:
   - 400 / chat not found: verify `CHANNEL_ID` (channel IDs commonly begin with `-100`) and that the bot has joined the target;
   - 403 / forbidden: grant the bot permission to post, or check whether it was removed or blocked;
   - 429: honor Telegram's `retry_after`;
   - network/5xx: retry with bounded exponential backoff.
7. If the test message succeeds but normal alerts do not, inspect the engine's pulse due-time, persisted `futures_last_pulse.txt`, deduplication/cooldown, candidate filters, and send return values.
8. Do not weaken the daily loss guard to restore notifications. Notification health and permission to open new trades are separate controls.

## Known symptoms and remedies

| Symptom | Likely area | Safe action |
|---|---|---|
| No scheduled runs; manual runs exist | GitHub Actions schedule | Check workflow enabled state, default branch, inactivity/schedule restrictions, and schedule event history |
| `Telegram credentials missing` | Secret injection | Verify secret names exactly: `BOT_TOKEN`, `CHANNEL_ID`; never paste values into logs |
| Telegram HTTP 401 | Bot token | Rotate token via BotFather and update GitHub Secret |
| Telegram HTTP 400 / chat not found | Chat ID / membership | Verify channel ID and bot membership |
| Telegram HTTP 403 | Permissions | Add bot as channel admin or grant posting rights |
| Telegram HTTP 429 | Rate limit | Respect `retry_after`, reduce duplicate sends |
| Workflow success but no visible message | Silent success / pulse / wrong chat | Require explicit sanitized send confirmation and run isolated connectivity test |
| `New entries paused: daily loss limit` | Risk guard | Keep entries paused; continue operational status notifications |
| CoinGlass upgrade-plan response | API plan entitlement | Confirm subscription/endpoint availability or use validated fallback; don't treat it as Telegram failure |
| Tabdeal order book empty | Data source / symbol coverage | Mark source unavailable, don't manufacture confirmation |

## Repair changes on branch `docs/telegram-ops-runbook`

- Changed the Radar Pulse interval from 60 minutes to 15 minutes. This is a status heartbeat cadence, not a market scan cadence; the workflow still scans on its five-minute schedule.
- Hardened Telegram delivery confirmation: success requires HTTP 200 and Telegram JSON `ok=true`; successful sends log only a message ID; failures log sanitized status/error descriptions; exception strings are suppressed to prevent accidental URL/token leakage.
- Added unit tests for confirmed success, false `ok` responses, and safe exception logging.
- Added a path-filtered `push` trigger for changes to `futures_alerts.py` on `main`, so a reviewed engine-code merge starts one production scan. State-only commits do not match this path, preventing a persistence-trigger loop.
- These changes do not alter risk limits, sizing, position limits, or XT order execution. The branch must pass CI and be merged before they affect the production `main` workflow.

## Reliability improvements recommended

- Separate notification health from trade-entry eligibility. A daily risk pause should still produce a concise status/heartbeat message.
- Add a dedicated manual Telegram connectivity workflow using GitHub Secrets; do not put credentials in code or artifacts.
- Log structured send outcomes: `telegram_send_attempt`, `telegram_send_success`, `telegram_send_failure`, HTTP status, Telegram error code, retry count, and a correlation/run ID. Never log secret-bearing URLs or headers.
- Add an alert when the last successful Telegram delivery is older than a defined threshold (for example 15 minutes), using a separate monitoring path where practical.
- Persist a last-success timestamp only after Telegram confirms `ok=true`; do not infer delivery from the Python process exiting successfully.
- Add tests for 401, 400, 403, 429, timeout, malformed JSON, and successful `ok=true` responses.
- Make heartbeat interval configurable and ensure its state is not accidentally advanced on failed sends.
- Track scheduled-run freshness separately from signal freshness.
- Keep data-source status visible in heartbeat messages, with stale/unavailable sources clearly marked.
- Keep all exchange order execution disabled until live account reconciliation, position sizing, liquidation-buffer validation, and an explicit controlled rollout are implemented.

## Incident log template

For each future incident, append:

- Date/time (UTC):
- Workflow run URL and event:
- User-visible symptom:
- Exact sanitized error:
- Root cause (confirmed / suspected):
- Corrective change and commit/PR:
- Verification performed:
- Follow-up prevention:

## Important operating rules

- Never commit secrets, tokens, account identifiers, or private chat contents.
- Never ask the user to paste a bot token into chat.
- A successful CI run proves code/test execution, not Telegram delivery.
- A tracked/simulated position is not proof of an exchange fill.
- Do not disable risk guards to make alerts appear.


## Position capacity and risk-pause watch alerts

- Total tracked positions and full-risk positions are separate limits. TP1/TP2 positions remain monitored and count toward the tracked-position cap, but only active positions still at stage `OPEN` consume a full-risk slot. Closed positions consume neither limit.
- Entry capacity is clamped to zero or above and remains bounded by the existing limits: one new candidate per scan, eight tracked positions and two full-risk positions. No risk limit is increased.
- Candidate discovery and research archiving continue during news or capacity pauses when state persistence, positive account equity and a directional BTC regime are available. The pause forces entry slots to zero; no entry-style Telegram message or paper position is created.
- During the daily-loss lock, the engine may send at most one exceptional watch-only alert per scan, requiring confluence score >= 80 and at least six confirmations. It carries no entry button, states explicitly that it is not an order or active position, and is deduplicated by symbol and trigger candle only after Telegram confirms delivery.
- Watch-only alerts are suppressed when another hard pause is active or state persistence is unavailable. Failed sends are not marked as delivered, so a later scan can retry.
- A passing unit test proves only local logic; it does not prove Telegram delivery. No XT exchange order execution is enabled by this change.


## Owner-approved manual entry workflow

- New qualifying entry candidates are **not** added to tracked positions when first detected. The scanner publishes a pending-approval card with Approve/Reject callback buttons. No order is submitted and no paper position is created at this stage.
- The numeric Telegram user ID must be configured as GitHub Actions secret `TELEGRAM_APPROVER_USER_ID`. The bot's normal `BOT_TOKEN` and `CHANNEL_ID` secrets remain required. If the approver ID is absent, the engine sends a one-time setup warning for each candidate and fails closed: no XT trade link, approval request, order or position is created.
- To discover the numeric Telegram ID, start a private chat with the bot and send `/myid`. Add the returned number as the repository secret `TELEGRAM_APPROVER_USER_ID`; do not put it in source code, workflow YAML, or a public issue.
- Approval callbacks are accepted only from that numeric user ID and the configured signal chat. A stale signal, changed trigger, failed quality check, current risk pause, existing same-symbol position, correlation conflict, missing correlation data, or full capacity invalidates/blocks approval.
- A successful approval reserves one tracked-position slot and one full-risk slot for up to five minutes. The bot then sends the XT link for **manual** entry. This callback only authorizes the user's next manual step; it does not submit an exchange order.
- After manually placing the order, report the average executed price to the bot in private chat with `/filled SYMBOL AVERAGE_FILL_PRICE`, for example `/filled ETH/USDT 3025.50`. The engine accepts the report only from the configured owner and only while the approval is active and all risk gates remain open.
- The reported fill must be within **0.25R** of the approved reference entry; stop/target geometry, one-percent sizing, and remaining capacity are rechecked. On success, the position is added to monitoring using the reported fill price. The record is marked `entry_source=manual_user_reported` and `exchange_fill_verified=false`: the bot trusts the owner's report but does not independently verify the XT fill or account position.
- Approved reservations expire after five minutes. Unfilled or expired requests do not become positions. The owner may reject a candidate with the Reject button; no position is created.
- Telegram update polling uses `getUpdates`. If this bot token currently has a Telegram webhook configured, `getUpdates` returns a conflict (HTTP 409); the workflow then fails closed and cannot process approval callbacks. Do not automatically delete an existing webhook because that may disrupt another integration; review webhook ownership before changing it.
- The scanner persists `telegram_updates_ready`: approval cards are suppressed whenever the latest `getUpdates` poll fails (including webhook conflict), and become eligible only after a successful poll. This prevents sending approval buttons that the worker cannot consume. Resolve webhook ownership first; do not auto-delete the webhook.\n- The `/filled` or `/entered` command is accepted only from the configured owner in a private bot chat. Reports posted in the public signal channel are ignored; fill prices are treated as account-sensitive.\n- State and update offsets are persisted by the existing five-minute workflow. A successful CI test does not prove Telegram delivery or verify an exchange fill.
- **Live exchange order execution remains disabled.** `AUTO_EXECUTION_ENABLED=False`; this workflow only requests owner approval, opens the XT web interface, and tracks a user-reported manual fill.
