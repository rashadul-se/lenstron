"""The newsroom's daily rhythm: an active ("pick time") window and a hibernating time, every day, on the newsroom's own clock.
Default: active 18:00 to 01:00 (it crosses midnight), hibernating 01:00 to 18:00. Pure logic: give it a moment, get the state."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def parse_hm(text: str) -> time:
    h, _, m = str(text).partition(":")
    if not (h.isdigit() and m.isdigit() and 0 <= int(h) < 24 and 0 <= int(m) < 60):
        raise ValueError(f"'{text}' is not a time like 18:00")
    return time(int(h), int(m))


class NewsroomClock:
    def __init__(self, tz: str = "Asia/Dhaka", opens: str = "18:00", closes: str = "01:00"):
        self.tz, self.opens, self.closes = ZoneInfo(tz), parse_hm(opens), parse_hm(closes)
        if self.opens == self.closes:
            raise ValueError("the opening and closing times must differ")

    def _next(self, now: datetime, at: time) -> datetime:
        cand = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
        return cand if cand > now else cand + timedelta(days=1)

    def is_open(self, local: datetime) -> bool:
        t = local.time()
        return self.opens <= t < self.closes if self.opens < self.closes else (t >= self.opens or t < self.closes)

    def status(self, now: datetime | None = None) -> dict:
        local = (now or datetime.now(timezone.utc)).astimezone(self.tz)
        open_now = self.is_open(local)
        change = self._next(local, self.closes if open_now else self.opens)
        left = int((change - local).total_seconds())
        span = int(((self.closes.hour - self.opens.hour) * 60 + self.closes.minute - self.opens.minute) % 1440) * 60       # length of the active window
        phase = span if open_now else 86400 - span
        return {"phase_seconds": phase, "elapsed": max(0, phase - left), "window_hours": round(span / 3600, 1), "open": open_now, "mode": "Pick time" if open_now else "Hibernating", "now": local.strftime("%H:%M"), "opens": self.opens.strftime("%H:%M"), "closes": self.closes.strftime("%H:%M"),
                "next_change": change.strftime("%H:%M"), "seconds_left": left, "left": f"{left // 3600}h {left % 3600 // 60:02d}m", "tz": str(self.tz),
                "offset_minutes": int(local.utcoffset().total_seconds() // 60)}

    def to_utc(self, day: str, end: bool = False) -> str:
        """The UTC instant at the start (or the very start of the next day, when end=True) of a local calendar day 'YYYY-MM-DD'."""
        d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=self.tz) + timedelta(days=1 if end else 0)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
