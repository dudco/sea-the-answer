"""Test-only fault switch (RELI-02): fail chosen points on purpose to exercise failure handling.

The switch reads `HAEDAP_FAULT_INJECTION` (comma-separated point names) only when
`HAEDAP_ENV` is exactly `test`. In every other environment it is inert, so a stray
variable in production changes nothing except a startup warning. The environment is
read on every call so tests can switch it with monkeypatch.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

TOOL_EXECUTION = 'tool_execution'
POINTS = frozenset({TOOL_EXECUTION})


class InjectedFault(RuntimeError):
    """Raised at an enabled injection point. Its code is safe to show to users."""

    def __init__(self, point: str):
        self.point = point
        self.code = 'FAULT_INJECTED_' + point.upper()
        super().__init__(self.code)


def test_environment() -> bool:
    return os.getenv('HAEDAP_ENV', '') == 'test'


def requested_points() -> list[str]:
    raw = os.getenv('HAEDAP_FAULT_INJECTION', '')
    return [p for p in dict.fromkeys(part.strip().lower() for part in raw.split(',')) if p]


def active_points() -> frozenset[str]:
    if not test_environment():
        return frozenset()
    return frozenset(p for p in requested_points() if p in POINTS)


def enabled(point: str) -> bool:
    return point in active_points()


def fail_if_enabled(point: str) -> None:
    if enabled(point):
        raise InjectedFault(point)


def startup_messages() -> list[str]:
    """Warnings for the application log at startup; empty when the switch is unused."""
    requested = requested_points()
    if not requested:
        return []
    if not test_environment():
        return ['HAEDAP_FAULT_INJECTION is set but ignored because HAEDAP_ENV is not "test".']
    messages = []
    active = sorted(p for p in requested if p in POINTS)
    unknown = sorted(p for p in requested if p not in POINTS)
    if active:
        messages.append('TEST FAULT INJECTION ENABLED (HAEDAP_ENV=test): ' + ', '.join(active)
                        + '. Matching operations will fail on purpose; never use this setting in production.')
    if unknown:
        messages.append('Unknown HAEDAP_FAULT_INJECTION points ignored: ' + ', '.join(unknown)
                        + '. Supported: ' + ', '.join(sorted(POINTS)) + '.')
    return messages


def log_startup(log: logging.Logger | None = None) -> list[str]:
    messages = startup_messages()
    for message in messages:
        (log or logger).warning(message)
    return messages
