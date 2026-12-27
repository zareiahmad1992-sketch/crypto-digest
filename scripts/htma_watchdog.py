#!/usr/bin/env python3
"""Operational watchdog for scheduled research/alert workflows; contains no trading logic."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "https://api.github.com"


def evaluate_runs(runs: list[dict], now: datetime, stale_minutes: int = 4) -> dict:
    """Return a deterministic watchdog decision without making network calls."""
    active = [r for r in runs if r.get("status") in {"queued", "in_progress"}]
    if active:
        return {"dispatch": False, "reason": "active_run", "active_run_ids": [r.get("id") for r in active]}
    if not runs:
        return {"dispatch": True, "reason": "no_prior_runs", "age_seconds": None}
    latest = max(runs, key=lambda r: r.get("created_at", ""))
    raw_created = latest.get("created_at")
    if not raw_created:
        raise ValueError("Latest workflow run is missing created_at")
    created = datetime.fromisoformat(raw_created.replace("Z", "+00:00"))
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    age_seconds = max(0, int((now - created).total_seconds()))
    threshold = stale_minutes * 60
    return {
        "dispatch": age_seconds > threshold,
        "reason": "stale_run" if age_seconds > threshold else "recent_run",
        "latest_run_id": latest.get("id"),
        "latest_event": latest.get("event"),
        "age_seconds": age_seconds,
        "threshold_seconds": threshold,
    }


def api_request(url: str, token: str, method: str = "GET", payload: dict | None = None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "crypto-digest-schedule-watchdog",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"GitHub API {method} {url} failed: HTTP {exc.code}: {detail}") from exc


def monitor_workflow(repo: str, token: str, workflow: str, label: str,
                     stale_minutes: int, dry_run: bool, inputs: dict | None = None):
    base = f"{API}/repos/{repo}/actions/workflows/{workflow}"
    data = api_request(f"{base}/runs?per_page=20", token)
    runs = data.get("workflow_runs")
    if not isinstance(runs, list):
        raise RuntimeError(f"{label}: GitHub workflow-runs response is missing workflow_runs[]")
    decision = evaluate_runs(runs, datetime.now(timezone.utc), stale_minutes=stale_minutes)
    print(f"{label} watchdog decision: " + json.dumps(decision, sort_keys=True))
    print(f"Observed {len(runs)} recent {label} runs; stale threshold={stale_minutes}m; dry_run={dry_run}.")
    if not decision["dispatch"]:
        print(f"{label}: no recovery dispatch required.")
        return
    if dry_run:
        print(f"{label}: dry run; recovery dispatch intentionally skipped.")
        return
    payload = {"ref": "main"}
    if inputs:
        payload["inputs"] = inputs
    api_request(f"{base}/dispatches", token, method="POST", payload=payload)
    print(f"{label}: recovery workflow_dispatch accepted by GitHub.")


def main():
    repo = os.environ["REPOSITORY"]
    token = os.environ["GH_TOKEN"]
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() in {"1", "true", "yes", "on"}

    # Keep the existing HTMA recovery behavior unchanged.
    monitor_workflow(
        repo, token, os.getenv("WORKFLOW_FILE", "htma-markittick-telegram.yml"),
        "HTMA", stale_minutes=4, dry_run=dry_run,
        inputs={"timeframe": "1h", "limit": "50"},
    )

    # BOSWaves is research-only. Its normal cadence is 15m; recover only after
    # a 20m gap, and never dispatch a second copy while one is queued/running.
    monitor_workflow(
        repo, token, os.getenv("BOSWAVES_WORKFLOW_FILE", "boswaves-long-paper-validation.yml"),
        "BOSWaves LONG paper", stale_minutes=20, dry_run=dry_run,
    )


if __name__ == "__main__":
    main()
