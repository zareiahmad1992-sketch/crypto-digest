"""Durable event-sourced ledger for paper-only BTC positions.

The ledger is local JSONL storage. It never talks to an exchange or submits orders.
Writes are serialized with an OS file lock and fsynced before returning.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import time
from pathlib import Path


class PaperLedgerError(ValueError):
    """Raised when the paper ledger is corrupt or a transition is unsafe."""


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _safe_payload(event_type, payload):
    if not isinstance(payload, dict):
        raise PaperLedgerError("EVENT_PAYLOAD_MUST_BE_OBJECT")
    if payload.get("order_submitted") is not False:
        raise PaperLedgerError("LIVE_ORDER_FLAG_NOT_FALSE")
    if event_type == "PLAN_CREATED":
        if payload.get("status") != "READY_FOR_PAPER" or payload.get("execution_mode") != "PAPER_ONLY":
            raise PaperLedgerError("PLAN_NOT_PAPER_ONLY")
    if event_type == "POSITION_OPENED":
        if payload.get("status") != "PAPER_OPEN":
            raise PaperLedgerError("POSITION_NOT_PAPER_OPEN")
        if payload.get("execution_source") != "binance_usdm_mark_price":
            raise PaperLedgerError("FILL_SOURCE_NOT_MARK_PRICE")
    if event_type == "POSITION_CLOSED":
        if payload.get("status") != "PAPER_CLOSED":
            raise PaperLedgerError("EXIT_NOT_PAPER_CLOSED")
    if event_type == "POSITION_INCOMPLETE":
        if payload.get("status") != "PAPER_EXIT_INCOMPLETE":
            raise PaperLedgerError("EXIT_NOT_MARKED_INCOMPLETE")
    signal_id = payload.get("signal_id")
    if not isinstance(signal_id, str) or len(signal_id) != 64:
        raise PaperLedgerError("INVALID_SIGNAL_ID")
    return signal_id


def _read_events(path):
    if not path.exists():
        return []
    events = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                raise PaperLedgerError(f"EMPTY_LEDGER_LINE:{line_number}")
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PaperLedgerError(f"CORRUPT_LEDGER_LINE:{line_number}") from exc
            if not isinstance(event, dict) or event.get("version") != 1:
                raise PaperLedgerError(f"UNSUPPORTED_LEDGER_EVENT:{line_number}")
            events.append(event)
    return events


def _rebuild(events):
    state = {}
    seen = set()
    for index, event in enumerate(events, 1):
        if event.get("sequence") != index:
            raise PaperLedgerError(f"NON_MONOTONIC_SEQUENCE:{index}")
        event_type = event.get("event_type")
        payload = event.get("payload")
        signal_id = _safe_payload(event_type, payload)
        event_key = event.get("event_id")
        expected_key = _digest({"event_type": event_type, "payload": payload})
        if event_key != expected_key:
            raise PaperLedgerError(f"EVENT_HASH_MISMATCH:{index}")
        if event_key in seen:
            raise PaperLedgerError(f"DUPLICATE_EVENT_IN_LOG:{index}")
        seen.add(event_key)
        current = state.get(signal_id)
        if event_type == "PLAN_CREATED":
            if current is not None:
                raise PaperLedgerError(f"DUPLICATE_PLAN_TRANSITION:{signal_id}")
            state[signal_id] = {"status": "READY_FOR_PAPER", "plan": payload}
        elif event_type == "POSITION_OPENED":
            if current is None or current["status"] != "READY_FOR_PAPER":
                raise PaperLedgerError(f"OPEN_WITHOUT_PLAN:{signal_id}")
            plan = current["plan"]
            if payload.get("policy_id") != plan.get("policy_id"):
                raise PaperLedgerError(f"OPEN_POLICY_MISMATCH:{signal_id}")
            for field in ("candidate", "horizon_hours", "setup_close_time_ms",
                          "entry_open_time_ms", "side", "stop_loss", "quantity_btc"):
                if payload.get(field) != plan.get(field):
                    raise PaperLedgerError(f"OPEN_PLAN_MISMATCH:{field}:{signal_id}")
            if payload.get("entry_fill_time_ms") != plan.get("entry_open_time_ms"):
                raise PaperLedgerError(f"FILL_TIME_MISMATCH:{signal_id}")
            try:
                fill_price = float(payload.get("entry_fill_mark_price"))
            except (TypeError, ValueError, OverflowError):
                fill_price = 0.0
            if not math.isfinite(fill_price) or fill_price <= 0:
                raise PaperLedgerError(f"INVALID_MARK_PRICE_FILL:{signal_id}")
            state[signal_id] = {"status": "PAPER_OPEN", "plan": plan, "position": payload}
        elif event_type == "POSITION_INCOMPLETE":
            if current is None or current["status"] not in ("PAPER_OPEN", "PAPER_EXIT_INCOMPLETE"):
                raise PaperLedgerError(f"INCOMPLETE_EXIT_WITHOUT_OPEN:{signal_id}")
            trade = payload.get("trade")
            if not isinstance(trade, dict) or trade.get("status") == "CLOSED":
                raise PaperLedgerError(f"INVALID_INCOMPLETE_EXIT:{signal_id}")
            state[signal_id] = {
                "status": "PAPER_EXIT_INCOMPLETE", "plan": current["plan"],
                "position": current["position"], "last_exit": payload,
            }
        elif event_type == "POSITION_CLOSED":
            if current is None or current["status"] not in ("PAPER_OPEN", "PAPER_EXIT_INCOMPLETE"):
                raise PaperLedgerError(f"CLOSE_WITHOUT_OPEN:{signal_id}")
            trade = payload.get("trade")
            if not isinstance(trade, dict) or trade.get("status") != "CLOSED":
                raise PaperLedgerError(f"INVALID_CLOSED_EXIT:{signal_id}")
            state[signal_id] = {
                "status": "PAPER_CLOSED", "plan": current["plan"],
                "position": current["position"], "exit": payload,
            }
        else:
            raise PaperLedgerError(f"UNKNOWN_EVENT_TYPE:{event_type}")
    return state


class PaperLedger:
    """Append-only JSONL event store with restart recovery and idempotent writes."""

    EVENT_TYPES = {"PLAN_CREATED", "POSITION_OPENED", "POSITION_INCOMPLETE", "POSITION_CLOSED"}

    def __init__(self, path):
        self.path = Path(path)
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        return lock_fd

    def append(self, event_type, payload):
        if event_type not in self.EVENT_TYPES:
            raise PaperLedgerError("UNKNOWN_EVENT_TYPE")
        signal_id = _safe_payload(event_type, payload)
        event_id = _digest({"event_type": event_type, "payload": payload})
        lock_fd = self._locked()
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            events = _read_events(self.path)
            state = _rebuild(events)
            if any(event.get("event_id") == event_id for event in events):
                return {"status": "DUPLICATE_IGNORED", "signal_id": signal_id, "event_id": event_id}
            current = state.get(signal_id)
            if event_type == "PLAN_CREATED" and current is not None:
                raise PaperLedgerError("SIGNAL_ALREADY_EXISTS")
            if event_type == "POSITION_OPENED" and (current is None or current["status"] != "READY_FOR_PAPER"):
                raise PaperLedgerError("POSITION_OPEN_REQUIRES_PLAN")
            if event_type == "POSITION_INCOMPLETE" and (current is None or current["status"] not in ("PAPER_OPEN", "PAPER_EXIT_INCOMPLETE")):
                raise PaperLedgerError("INCOMPLETE_EXIT_REQUIRES_OPEN_POSITION")
            if event_type == "POSITION_CLOSED" and (current is None or current["status"] not in ("PAPER_OPEN", "PAPER_EXIT_INCOMPLETE")):
                raise PaperLedgerError("CLOSE_REQUIRES_OPEN_POSITION")
            event = {
                "version": 1,
                "sequence": len(events) + 1,
                "event_id": event_id,
                "event_type": event_type,
                "created_at_ns": time.time_ns(),
                "payload": payload,
            }
            # Validate the complete transition before making it durable.
            _rebuild(events + [event])
            encoded = (_canonical(event) + "\n").encode("utf-8")
            fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            try:
                remaining = memoryview(encoded)
                while remaining:
                    written = os.write(fd, remaining)
                    if written <= 0:
                        raise OSError("LEDGER_WRITE_STALLED")
                    remaining = remaining[written:]
                os.fsync(fd)
            finally:
                os.close(fd)
            return {"status": "APPENDED", "signal_id": signal_id, "event_id": event_id}
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def recover(self):
        """Rebuild the complete paper book from disk; corruption fails closed."""
        lock_fd = self._locked()
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_SH)
            events = _read_events(self.path)
            state = _rebuild(events)
            return {
                "status": "RECOVERED",
                "events": len(events),
                "positions": state,
                "order_submitted": False,
            }
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def record_plan(self, plan):
        return self.append("PLAN_CREATED", plan)

    def record_fill(self, position):
        return self.append("POSITION_OPENED", position)

    def record_exit(self, exit_result):
        event_type = "POSITION_CLOSED" if exit_result.get("status") == "PAPER_CLOSED" else "POSITION_INCOMPLETE"
        return self.append(event_type, exit_result)
