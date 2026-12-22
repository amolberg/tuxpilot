"""Event timelines for can_correlate.

File format (CSV, easy to type on a phone; see README.md):

    # lines starting with # are comments, blank lines are ignored, the header line is optional
    label,start_s,end_s,note
    bsd_left,123.5,127,truck overtaking on the left
    bsd_left,14:03:22,14:03:26
    door,9m30,,point event: end empty -> --window around start

Times:
  - plain number            seconds since log start (the first CAN message of the loaded logs)
  - 12m30 / 12m30.5s / 1h2m3s   the same, minutes/hours spelled out
  - HH:MM:SS[.f] / H:MM:SS  wall clock time of day (needs --tz and the log's wall clock, see resolve())
"""
from __future__ import annotations

import csv
import datetime
import io
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

_DUR_RE = re.compile(r"^(?:(?P<h>\d+(?:\.\d*)?)h)?(?:(?P<m>\d+(?:\.\d*)?)m)?(?:(?P<s>\d+(?:\.\d*)?)s?)?$")
_WALL_RE = re.compile(r"^(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2}(?:\.\d*)?)$")


@dataclass(frozen=True)
class TimeRef:
  kind: str     # "rel" (seconds since log start) or "wall" (seconds since local midnight)
  value: float


@dataclass
class Event:
  label: str
  start: TimeRef
  end: TimeRef | None
  note: str = ""
  line: int = 0


@dataclass
class Interval:
  label: str
  start: float  # seconds since log start
  end: float
  point: bool
  note: str = ""


def parse_time(s: str) -> TimeRef:
  s = s.strip()
  m = _WALL_RE.match(s)
  if m:
    h, mi, sec = int(m["h"]), int(m["m"]), float(m["s"])
    if h > 23 or mi > 59 or sec >= 61:
      raise ValueError(f"bad wall clock time {s!r}")
    return TimeRef("wall", h * 3600 + mi * 60 + sec)
  m = _DUR_RE.match(s.lower())
  if s and m and any(m.groupdict().values()):
    return TimeRef("rel", sum(float(m[k] or 0) * f for k, f in (("h", 3600), ("m", 60), ("s", 1))))
  raise ValueError(f"can't parse time {s!r} (use seconds, 12m30, or HH:MM:SS)")


def parse_timeline(text: str) -> list[Event]:
  events = []
  rows = csv.reader(io.StringIO(text))
  for lineno, row in enumerate(rows, 1):
    row = [c.strip() for c in row]
    if not row or not any(row) or row[0].startswith("#"):
      continue
    if row[0].lower() == "label" and len(row) > 1 and row[1].lower().startswith("start"):
      continue  # header
    if len(row) < 2 or not row[0] or not row[1]:
      raise ValueError(f"line {lineno}: need at least label,start (got {row})")
    try:
      start = parse_time(row[1])
      end = parse_time(row[2]) if len(row) > 2 and row[2] else None
    except ValueError as e:
      raise ValueError(f"line {lineno}: {e}") from None
    note = ",".join(row[3:]) if len(row) > 3 else ""
    events.append(Event(row[0], start, end, note, lineno))
  return events


def read_timeline(path: str) -> list[Event]:
  with open(path, encoding="utf-8-sig") as f:
    return parse_timeline(f.read())


def parse_tz(tz: str) -> datetime.tzinfo:
  if tz.upper() in ("UTC", "Z"):
    return datetime.UTC
  m = re.match(r"^([+-])(\d{1,2}):?(\d{2})?$", tz)
  if m:
    off = datetime.timedelta(hours=int(m[2]), minutes=int(m[3] or 0))
    return datetime.timezone(off if m[1] == "+" else -off)
  return ZoneInfo(tz)


def wall_to_rel(tod: float, log_wall_start: float, log_duration: float, tz: datetime.tzinfo,
                clock_offset: float = 0.0) -> float:
  """Time of day `tod` (s since midnight in tz, read off a clock that is `clock_offset` s ahead of the log's wall
  clock) -> seconds since log start. Picks the date that puts the time closest to the log."""
  mid = log_wall_start + log_duration / 2
  day = datetime.datetime.fromtimestamp(mid, tz).date()
  best = None
  for dd in (-1, 0, 1):
    d = day + datetime.timedelta(days=dd)
    naive = datetime.datetime.combine(d, datetime.time()) + datetime.timedelta(seconds=tod)
    epoch = naive.replace(tzinfo=tz).timestamp() - clock_offset
    if best is None or abs(epoch - mid) < abs(best - mid):
      best = epoch
  return best - log_wall_start


def resolve(events: list[Event], window: float = 2.0, log_wall_start: float | None = None, log_duration: float = 0.0,
            tz: str = "UTC", clock_offset: float = 0.0) -> list[Interval]:
  """Events -> intervals in seconds since log start. Point events (no end) become [start - window/2, start + window/2]."""
  tzinfo = parse_tz(tz)

  def conv(ref: TimeRef, ev: Event) -> float:
    if ref.kind == "rel":
      return ref.value
    if log_wall_start is None:
      raise ValueError(f"line {ev.line}: wall clock time but the log has no wall clock (clocks/GPS events)")
    return wall_to_rel(ref.value, log_wall_start, log_duration, tzinfo, clock_offset)

  out = []
  for ev in events:
    s = conv(ev.start, ev)
    if ev.end is None:
      out.append(Interval(ev.label, s - window / 2, s + window / 2, True, ev.note))
    else:
      e = conv(ev.end, ev)
      if e < s:
        raise ValueError(f"line {ev.line}: end before start")
      out.append(Interval(ev.label, s, e, False, ev.note))
  return out
