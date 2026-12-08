from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable


@dataclass(frozen=True)
class StreakInfo:
    current: int
    best: int


def compute_streaks(dates: Iterable[date], today: date) -> StreakInfo:
    """Compute current and best consecutive-day streaks for puzzle dates.

    A current streak remains alive if the latest played day is *today* or
    *yesterday* (in the caller's timezone calendar). A fully missed day
    (latest < yesterday) resets current to 0. Duplicate dates are ignored.
    """
    unique = sorted(set(dates))
    if not unique:
        return StreakInfo(current=0, best=0)

    best = 1
    run = 1
    for i in range(1, len(unique)):
        if unique[i] == unique[i - 1] + timedelta(days=1):
            run += 1
            best = max(best, run)
        else:
            run = 1

    yesterday = today - timedelta(days=1)
    latest = unique[-1]
    if latest < yesterday:
        return StreakInfo(current=0, best=best)

    current = 1
    expected = latest - timedelta(days=1)
    for d in reversed(unique[:-1]):
        if d == expected:
            current += 1
            expected = d - timedelta(days=1)
        elif d < expected:
            break

    return StreakInfo(current=current, best=best)


def streak_marker(current: int) -> str:
    """Short flame marker for standings when streak is at least 2."""
    if current >= 2:
        return f" 🔥{current}"
    return ""
