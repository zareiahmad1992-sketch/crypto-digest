"""Persistent fail-closed safety latch for the BTC paper-only research path.

This is a local paper-simulation control, not an exchange or live-trading kill switch.
Missing/corrupt state is blocked. Reset requires an explicit acknowledgement token.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path


class SafetyLatchError(ValueError):
    """Raised when the persisted safety latch cannot be trusted."""


_RESET_ACK = "I_ACKNOWLEDGE_RESET_PAPER_ONLY_SAFETY_LATCH"
_VERSION = 1


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _state_payload(active, sequence, reason):
    core = {
        "version": _VERSION,
        "active": active,
        "sequence": sequence,
        "reason": reason,
    }
    return {**core, "sha256": hashlib.sha256(_canonical(core).encode("utf-8")).hexdigest()}


class PaperSafetyLatch:
    """Atomic, locked and fsynced file-backed latch; unknown state always blocks."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)

    def _read_unlocked(self):
        try:
            raw = self.path.read_text(encoding="utf-8")
            state = json.loads(raw)
        except FileNotFoundError as exc:
            raise SafetyLatchError("LATCH_STATE_MISSING") from exc
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise SafetyLatchError("LATCH_STATE_UNREADABLE_OR_CORRUPT") from exc
        if not isinstance(state, dict):
            raise SafetyLatchError("LATCH_STATE_INVALID")
        core = {key: state.get(key) for key in ("version", "active", "sequence", "reason")}
        expected = hashlib.sha256(_canonical(core).encode("utf-8")).hexdigest()
        if (
            state.get("version") != _VERSION
            or not isinstance(state.get("active"), bool)
            or not isinstance(state.get("sequence"), int)
            or isinstance(state.get("sequence"), bool)
            or state["sequence"] < 1
            or not isinstance(state.get("reason"), str)
            or not state["reason"].strip()
            or state.get("sha256") != expected
        ):
            raise SafetyLatchError("LATCH_STATE_INVALID_OR_TAMPERED")
        return state

    def read(self):
        fd = self._locked()
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            return self._read_unlocked()
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _write_unlocked(self, state):
        encoded = (_canonical(state) + "\n").encode("utf-8")
        temp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        try:
            remaining = memoryview(encoded)
            while remaining:
                written = os.write(fd, remaining)
                if written <= 0:
                    raise OSError("LATCH_WRITE_STALLED")
                remaining = remaining[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temp, self.path)
        dir_fd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def activate(self, reason):
        if not isinstance(reason, str) or not reason.strip():
            raise SafetyLatchError("ACTIVATION_REASON_REQUIRED")
        fd = self._locked()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                current = self._read_unlocked()
                sequence = current["sequence"] + 1
            except SafetyLatchError as exc:
                if str(exc) != "LATCH_STATE_MISSING":
                    raise
                sequence = 1
            state = _state_payload(True, sequence, reason.strip())
            self._write_unlocked(state)
            return state
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def reset(self, *, acknowledgement, reason):
        if acknowledgement != _RESET_ACK:
            raise SafetyLatchError("EXPLICIT_RESET_ACKNOWLEDGEMENT_REQUIRED")
        if not isinstance(reason, str) or not reason.strip():
            raise SafetyLatchError("RESET_REASON_REQUIRED")
        fd = self._locked()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            current = self._read_unlocked()
            if not current["active"]:
                raise SafetyLatchError("LATCH_ALREADY_INACTIVE")
            state = _state_payload(False, current["sequence"] + 1, reason.strip())
            self._write_unlocked(state)
            return state
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    @staticmethod
    def reset_acknowledgement():
        """Return the exact acknowledgement required for an intentional paper reset."""
        return _RESET_ACK
