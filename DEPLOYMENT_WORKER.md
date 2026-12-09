# Persistent Futures Radar Worker

## Runtime
- Docker image runs `worker.py` continuously; default scan interval is 15 seconds.
- Persistent state is stored in the mounted `./data` volume.
- The worker enforces a single process lock on that data volume.
- Default universe is capped at 50 symbols.
- Exchange order execution remains disabled. Telegram approval and manual fill reporting remain required.

## Required environment
Inject the repository's existing `BOT_TOKEN` and `CHANNEL_ID` values into the runtime. No new Telegram credential names are required.
Defaults: `ACCOUNT_EQUITY_USD=200`, `TRADING_MODE=semi_auto`, `TELEGRAM_SEND_ENABLED=1`, `MAX_SCAN_SYMBOLS=50`, `WORKER_SCAN_INTERVAL_SEC=15`.

## Start
```sh
docker compose up -d --build
docker compose logs -f futures-radar
```

## Important cutover rule
Do not run this worker alongside the scheduled GitHub Actions futures workflow. They have separate local state stores and could generate duplicate alerts or make conflicting risk decisions. Keep the current five-minute GitHub Actions schedule until the persistent host has been provisioned, secrets injected, the worker health-checked, and its durable volume verified. Then switch the GitHub workflow to manual-only in the same deployment cutover. The worker is prepared by this repository change but is not deployed or started by GitHub.

## Delivery verification
Successful Telegram sends emit `[TG-SUCCESS] HTTP=200 message_id=...` in the worker logs. A qualified candidate emits `[WATCH-ONLY]`; approval cards are separate and require a healthy Telegram update poll. No signal should be considered delivered unless a Telegram success line and message ID are present.
