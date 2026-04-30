from __future__ import annotations

import time

from fra_bot.core.helpers import _now_ms


def _precision_wait(target_ms: int):
    """
    Wait until the system clock reaches target_ms.
    Uses progressively finer sleep intervals for accuracy.
    """
    while True:
        remaining_ms = target_ms - _now_ms()
        if remaining_ms <= 0:
            break
        remaining_s = remaining_ms / 1000.0
        if remaining_s > 10:
            time.sleep(1.0)
        elif remaining_s > 2:
            time.sleep(0.5)
        elif remaining_s > 0.5:
            time.sleep(0.1)
        else:
            time.sleep(0.01)
