#!/usr/bin/env python3
"""Rank CAN bits (and optionally small fields) by how well they explain labelled events.

  python -m tuxpilot.tools.can_correlate <log>... --timeline events.csv [--tz Europe/Berlin] [--clock-offset 2]
  python -m tuxpilot.tools.can_correlate <log>... --from-carstate leftBlinker --from-carstate gearShifter=reverse

For each label a 0/1 indicator is built on a common time grid (--dt), every bit is sampled onto the same grid
(sample-and-hold) and scored with the Matthews correlation coefficient (MCC), which is robust to rare events.
The indicator is shifted by every lag within +-max-lag and the best |MCC| is kept; a positive lag means the bit
follows the event. Negative MCC = active-low bit. Counter/checksum bits (see can_inventory) are excluded, and bits
with identical grid series (e.g. the same signal forwarded to two buses) are merged into one row.

--from-carstate EXPR builds the timeline from openpilot's carState in the same log (self-validation):
  field            truthy, e.g. leftBlinker, doorOpen, cruiseState.enabled
  field=value      e.g. gearShifter=reverse (enum name) or gearShifter=4
  field>x, field<x e.g. vEgo>5
The timeline format is described in tuxpilot/tools/timeline.py and README.md.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from dataclasses import dataclass, field

import numpy as np

from tuxpilot.tools import _env  # noqa: F401
from tuxpilot.tools.canlog import CanLog, add_load_args, load_from_args
from tuxpilot.tools.can_inventory import MsgStats, analyze, fmt_addr, load_dbc, parse_int_list, sig_label
from tuxpilot.tools.timeline import Interval, read_timeline, resolve


# ---------------------------------------------------------------- labels

def indicator(intervals: list[Interval], grid: np.ndarray) -> np.ndarray:
  y = np.zeros(len(grid), dtype=bool)
  for iv in intervals:
    y |= (grid >= iv.start) & (grid <= iv.end)
  return y


def carstate_indicator(log: CanLog, expr: str, grid: np.ndarray) -> np.ndarray:
  m = re.match(r"^([\w.]+)\s*(?:(==|!=|=|>|<)\s*(\S+))?$", expr.strip())
  if not m:
    raise ValueError(f"bad --from-carstate expression {expr!r}")
  name, op, val = m.groups()
  t, v = log.carstate_value(name)
  if len(t) == 0:
    raise ValueError(f"no carState events for {name}")
  held = v[np.clip(np.searchsorted(t, grid, side="right") - 1, 0, len(t) - 1)]
  if op is None:
    return held != 0
  if name in log.carstate_enums and not re.match(r"^-?\d+(\.\d*)?$", val):
    inv = {n.lower(): k for k, n in log.carstate_enums[name].items()}
    if val.lower() not in inv:
      known = ", ".join(sorted(log.carstate_enums[name].values()))
      raise ValueError(f"{name} never was {val!r} in this log (seen: {known})")
    num = float(inv[val.lower()])
  else:
    num = float(val)
  return {"=": held == num, "==": held == num, "!=": held != num, ">": held > num, "<": held < num}[op]


def carstate_intervals(log: CanLog, expr: str, dt: float = 0.01) -> list[Interval]:
  """carState expression -> intervals (for printing and for writing a timeline file)"""
  grid = np.arange(0, log.duration + dt, dt)
  y = carstate_indicator(log, expr, grid).astype(np.int8)
  edges = np.diff(np.concatenate([[0], y, [0]]))
  starts, ends = np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0] - 1
  return [Interval(expr, float(grid[a]), float(grid[b]), False) for a, b in zip(starts, ends, strict=True)]


GROUND_TRUTHS = ("leftBlinker", "rightBlinker", "doorOpen", "seatbeltUnlatched", "brakePressed", "gasPressed",
                 "cruiseState.enabled", "leftBlindspot", "rightBlindspot", "vEgo<0.1", "vEgo>15")


def carstate_labels(log: CanLog, grid: np.ndarray) -> dict[str, np.ndarray]:
  """standard ground-truth indicators from carState (plus one per gear seen), skipping never/always-on ones"""
  exprs = [e for e in GROUND_TRUTHS if e.split("<")[0].split(">")[0] in log.carstate]
  exprs += [f"gearShifter={n}" for n in sorted(log.carstate_enums.get("gearShifter", {}).values()) if n != "unknown"]
  out = {}
  for e in exprs:
    y = carstate_indicator(log, e, grid)
    if y.any() and not y.all():
      out[e] = y
  return out


def annotate_rare(log: CanLog, stats: list[MsgStats], dt: float = 0.1, max_lag: float = 1.0) -> None:
  """set st.notes[bit] = (carState expr, mcc, lag) for every rare bit: its best-matching ground truth"""
  grid = np.arange(0, log.duration, dt)
  labels = carstate_labels(log, grid)
  if not labels:
    return
  K = int(round(max_lag / dt))
  lags = np.arange(-K, K + 1)
  names = list(labels)
  Ys = np.stack([shifted(labels[nm], k) for nm in names for k in lags], axis=1)
  for st in stats:
    rare = np.nonzero(st.rare)[0]
    if not len(rare):
      continue
    X = log.msgs[(st.bus, st.addr)].bits_on_grid(grid)[:, rare]
    mcc, *_ = score_block(X, Ys)
    for i, b in enumerate(rare):
      j = int(np.argmax(np.abs(mcc[i]) - 1e-4 * np.abs(np.tile(lags, len(names)))))
      st.notes[int(b)] = (names[j // len(lags)], float(mcc[i, j]), float(lags[j % len(lags)] * dt))


# ---------------------------------------------------------------- features + scoring

@dataclass
class Feature:
  bus: int
  addr: int
  kind: str          # "bit", "env" (bit toggled within the envelope window), "byte", "nibble"
  index: int         # bit/env: byte*8 + bit; byte: byte index; nibble: byte*2 + (0 = low, 1 = high nibble)
  value: int = 0     # byte/nibble == value
  dbc_name: str = ""
  signal: str = ""
  flips: int = 0     # changes in the raw frames (bits only)

  def where(self) -> str:
    if self.kind == "bit":
      return f"{self.index // 8}.{self.index % 8}"
    if self.kind == "env":
      return f"{self.index // 8}.{self.index % 8} toggling"
    if self.kind == "byte":
      return f"B{self.index}==0x{self.value:02X}"
    return f"B{self.index // 2}.{'hi' if self.index % 2 else 'lo'}==0x{self.value:X}"

  def loc(self) -> str:
    return f"bus{self.bus} {fmt_addr(self.addr)} {self.where()}"


@dataclass
class Score:
  feature: Feature
  mcc: float          # signed, at the best lag
  lag: float          # seconds, positive = bit follows the event
  f1: float           # for the active polarity
  frac_on: float      # fraction of grid time the feature (active polarity) is set
  also: list[Feature] = field(default_factory=list)


def message_features(log: CanLog, st: MsgStats, grid: np.ndarray, fields: bool, envelope: float = 0.0,
                     max_values: int = 16, env_min_flips: int = 4):
  """(features, X (G, F) uint8) for one message, constant-on-grid and counter/checksum features dropped.

  envelope > 0 adds, per bit that changed at least env_min_flips times, an "env" feature that is 1 while the bit
  changed within the last `envelope` seconds: a blinking lamp or flashing warning then looks like a steady state."""
  ms = log.msgs[(st.bus, st.addr)]
  idx = ms.hold_index(grid)
  data = ms.data[idx]                                     # (G, nbytes)
  bits = np.unpackbits(data, axis=1, bitorder="little")  # (G, nbits)
  name = st.dbc.name if st.dbc else ""
  keep = st.changing & ~st.excluded
  keep &= bits.any(axis=0) & ~bits.all(axis=0)
  feats = [Feature(st.bus, st.addr, "bit", int(b), 0, name, sig_label(st, int(b)), int(st.flips[b]))
           for b in np.nonzero(keep)[0]]
  cols = [bits[:, keep]]
  if envelope > 0:
    env_bits = np.nonzero(st.changing & ~st.excluded & (st.flips >= env_min_flips))[0]
    if len(env_bits):
      fb = np.unpackbits(ms.data, axis=1, bitorder="little")[:, env_bits]
      csum = np.zeros((ms.count, len(env_bits)), dtype=np.int32)
      csum[1:] = np.cumsum(fb[1:] != fb[:-1], axis=0)       # changes up to and including each frame
      before = np.searchsorted(ms.t, grid - envelope, side="right") - 1
      c_then = np.where(before[:, None] >= 0, csum[np.clip(before, 0, None)], 0)
      env = (csum[idx] - c_then) > 0
      ok = env.any(axis=0) & ~env.all(axis=0)
      feats += [Feature(st.bus, st.addr, "env", int(b), 0, name, sig_label(st, int(b)), int(st.flips[b]))
                for b in env_bits[ok]]
      cols.append(env[:, ok].astype(np.uint8))
  if fields:
    for j in range(data.shape[1]):
      sl = slice(j * 8, (j + 1) * 8)
      if st.excluded[sl].any() or not st.changing[sl].any():
        continue
      parts = [("byte", j, data[:, j]), ("nibble", j * 2, data[:, j] & 0xF), ("nibble", j * 2 + 1, data[:, j] >> 4)]
      for kind, index, col in parts:
        vals = np.unique(col)
        if not 3 <= len(vals) <= max_values:  # 2 values = a single bit, already covered
          continue
        sig = ", ".join(dict.fromkeys(x for x in (sig_label(st, b) for b in range(sl.start, sl.stop)) if x))
        for v in vals:
          x = col == v
          if x.all() or not x.any():
            continue
          feats.append(Feature(st.bus, st.addr, kind, index, int(v), name, sig))
          cols.append(x[:, None].astype(np.uint8))
  return feats, np.concatenate(cols, axis=1) if feats else np.zeros((len(grid), 0), np.uint8)


def shifted(y: np.ndarray, k: int) -> np.ndarray:
  """y delayed by k samples (out[g] = y[g-k]), edges held"""
  if k == 0:
    return y
  out = np.empty_like(y)
  if k > 0:
    out[k:], out[:k] = y[:-k], y[0]
  else:
    out[:k], out[k:] = y[-k:], y[-1]
  return out


def score_block(X: np.ndarray, Ys: np.ndarray):
  """MCC of each column of X (G, F) against each column of Ys (G, L). Returns mcc (F, L), tp (F, L), sx (F,), sy (L,)"""
  Xf = X.astype(np.float32)
  tp = Xf.T @ Ys.astype(np.float32)               # (F, L)
  n = float(X.shape[0])
  sx = Xf.sum(axis=0)[:, None]
  sy = Ys.sum(axis=0).astype(np.float64)[None, :]
  fp, fn = sx - tp, sy - tp
  tn = n - tp - fp - fn
  denom = np.sqrt(sx * (n - sx) * sy * (n - sy))
  with np.errstate(invalid="ignore", divide="ignore"):
    mcc = np.where(denom > 0, (tp * tn - fp * fn) / denom, 0.0)
  return mcc, tp, sx[:, 0], sy[0]


def correlate(log: CanLog, labels: dict[str, np.ndarray], grid: np.ndarray, stats: list[MsgStats], dt: float,
              max_lag: float = 2.0, fields: bool = False, envelope: float = 0.0) -> dict[str, list[Score]]:
  """Score every feature of every message against every label. Returns label -> scores sorted by |MCC|."""
  K = int(round(max_lag / dt))
  lags = np.arange(-K, K + 1)
  names = list(labels)
  Ys = np.stack([shifted(labels[nm], k) for nm in names for k in lags], axis=1)  # (G, nlabels * nlags)
  lag_pen = 1e-4 * np.abs(lags) / max(K, 1)  # ties -> the smallest |lag|
  results: dict[str, list[Score]] = {nm: [] for nm in names}
  per_label_seen: dict[str, dict[bytes, Score]] = {nm: {} for nm in names}
  for st in stats:
    feats, X = message_features(log, st, grid, fields, envelope)
    if not feats:
      continue
    mcc, tp, sx, sy = score_block(X, Ys)
    hashes = [np.packbits(X[:, i]).tobytes() for i in range(X.shape[1])]
    n = float(len(grid))
    for li, nm in enumerate(names):
      sl = slice(li * len(lags), (li + 1) * len(lags))
      m = mcc[:, sl]
      best = np.argmax(np.abs(m) - lag_pen[None, :], axis=1)
      for fi, feat in enumerate(feats):
        h = hashes[fi]
        prev = per_label_seen[nm].get(h)
        if prev is not None:
          prev.also.append(feat)
          continue
        bi = best[fi]
        val = float(m[fi, bi])
        TP, SX, SY = float(tp[fi, sl][bi]), float(sx[fi]), float(sy[sl][bi])
        if val < 0:  # active low: score the inverted bit
          TP, SX = SY - TP, n - SX
        f1 = 2 * TP / (SX + SY) if SX + SY > 0 else 0.0
        sc = Score(feat, val, float(lags[bi] * dt), f1, SX / n)
        per_label_seen[nm][h] = sc
        results[nm].append(sc)
  for nm in names:
    results[nm].sort(key=lambda s: (-abs(s.mcc), abs(s.lag)))
  return results


# ---------------------------------------------------------------- output

def render(results: dict[str, list[Score]], labels: dict[str, np.ndarray], dt: float, top: int,
           title: str = "Correlation") -> str:
  L = [f"# {title}", ""]
  for nm, scores in results.items():
    y = labels[nm]
    n_on = int(np.sum(np.diff(np.concatenate([[0], y.astype(np.int8)])) == 1))
    L.append(f"## {nm}")
    L.append("")
    L.append(f"{n_on} interval(s), {y.sum() * dt:.1f} s labelled of {len(y) * dt:.1f} s.")
    L.append("")
    L.append("| # | bus | addr | DBC name | bit / field | DBC signal | MCC | lag s | F1 | % on | flips | also at |")
    L.append("|---:|---:|---|---|---|---|---:|---:|---:|---:|---:|---|")
    for i, s in enumerate(scores[:top], 1):
      f = s.feature
      also = ", ".join(a.loc() for a in s.also[:3]) + (f" (+{len(s.also) - 3})" if len(s.also) > 3 else "")
      L.append(f"| {i} | {f.bus} | {fmt_addr(f.addr)} | {f.dbc_name or '—'} | {f.where()} | {f.signal} | " +
               f"{s.mcc:+.3f} | {s.lag:+.2f} | {s.f1:.3f} | {100 * s.frac_on:.1f} | {f.flips or ''} | {also} |")
    L.append("")
  return "\n".join(L) + "\n"


def write_csv(results: dict[str, list[Score]], path: str, top: int) -> None:
  with open(path, "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["label", "rank", "bus", "addr_hex", "dbc_name", "kind", "where", "dbc_signal", "mcc", "lag_s", "f1",
                "frac_on", "flips", "also"])
    for nm, scores in results.items():
      for i, s in enumerate(scores[:top], 1):
        ft = s.feature
        w.writerow([nm, i, ft.bus, fmt_addr(ft.addr), ft.dbc_name, ft.kind, ft.where(), ft.signal, f"{s.mcc:.4f}",
                    f"{s.lag:.2f}", f"{s.f1:.4f}", f"{s.frac_on:.4f}", ft.flips, ";".join(a.loc() for a in s.also)])


def find_rank(scores: list[Score], bus: int | None, addr: int, bit: int,
              kinds=("bit",)) -> tuple[int, Score] | tuple[None, None]:
  """(1-based rank, score) of a bit (also counting merged duplicates), (None, None) if not scored"""
  for i, s in enumerate(scores, 1):
    for f in [s.feature, *s.also]:
      if f.kind in kinds and f.addr == addr and f.index == bit and (bus is None or f.bus == bus):
        return i, s
  return None, None


def parse_expect(spec: str) -> tuple[int, int, int]:
  """'0:0xC0:16.7' -> (bus, addr, bit index)"""
  bus, addr, bit = spec.split(":")
  byte, b = bit.split(".")
  return int(bus), int(addr, 0), int(byte) * 8 + int(b)


def render_expect(results: dict[str, list[Score]], expects: list[str]) -> str:
  L = ["## Expected bits", "", "| label | expected | rank | MCC | lag s | rank as 'toggling' | MCC |",
       "|---|---|---:|---:|---:|---:|---:|"]
  for nm, scores in results.items():
    for spec in expects:
      if "@" in spec:  # LABEL@BUS:ADDR:BYTE.BIT -> only for that label
        label, spec = spec.rsplit("@", 1)
        if label != nm:
          continue
      bus, addr, bit = parse_expect(spec)
      r, s = find_rank(scores, bus, addr, bit)
      re_, se = find_rank(scores, bus, addr, bit, ("env",))
      L.append(f"| {nm} | bus{bus} {fmt_addr(addr)} {bit // 8}.{bit % 8} | {r or '-'} | " +
               f"{f'{s.mcc:+.3f}' if s else '-'} | {f'{s.lag:+.2f}' if s else '-'} | {re_ or '-'} | " +
               f"{f'{se.mcc:+.3f}' if se else '-'} |")
  return "\n".join(L) + "\n"


def build_parser() -> argparse.ArgumentParser:
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  add_load_args(p)
  g = p.add_argument_group("events")
  g.add_argument("--timeline", default=None, help="CSV: label,start_s,end_s[,note]")
  g.add_argument("--from-carstate", action="append", default=[], metavar="EXPR",
                 help="build a label from carState (repeatable): field, field=value, field>x, field<x")
  g.add_argument("--window", type=float, default=2.0, help="width (s) of point events, centred on the time (default 2)")
  g.add_argument("--tz", default="UTC", help="time zone of HH:MM:SS times: UTC, +01:00, Europe/Berlin (default UTC)")
  g.add_argument("--clock-offset", type=float, default=0.0,
                 help="seconds the clock used for the notes was ahead of the log's clock (default 0)")
  g.add_argument("--label", action="append", default=[], help="only these labels (repeatable)")
  g.add_argument("--print-intervals", action="store_true", help="print the resolved intervals")
  a = p.add_argument_group("analysis")
  a.add_argument("--dt", type=float, default=0.05, help="grid step in seconds (default 0.05)")
  a.add_argument("--max-lag", type=float, default=2.0, help="search lags within +-this many seconds (default 2)")
  a.add_argument("--t-min", type=float, default=None, help="only use the grid from this time (s)")
  a.add_argument("--t-max", type=float, default=None, help="only use the grid up to this time (s)")
  a.add_argument("--fields", action="store_true", help="also score byte==value and nibble==value features")
  a.add_argument("--envelope", type=float, default=0.0, metavar="SECONDS",
                 help="also score 'bit toggled within the last SECONDS' (blinking lamps; try 1.0). Default off")
  a.add_argument("--bus", default=None, help="comma separated buses (default: all received buses)")
  a.add_argument("--min-rate", type=float, default=0.0, help="skip addresses below this rate (Hz)")
  a.add_argument("--include-tx", action="store_true", help="also include openpilot TX echoes (src >= 128)")
  a.add_argument("--no-diag", action="store_true", help="skip diagnostic addresses (0x700-0x7FF, 0x18DAxxxx/0x18DBxxxx)")
  a.add_argument("--dbc", default="mg_canfd", help="opendbc DBC name or path for names, 'none' to disable")
  a.add_argument("--dbc-buses", default="0,2", help="buses the DBC applies to (default 0,2)")
  o = p.add_argument_group("output")
  o.add_argument("--top", type=int, default=10, help="rows per label (default 10)")
  o.add_argument("--expect", action="append", default=[], metavar="[LABEL@]BUS:ADDR:BYTE.BIT",
                 help="report the rank of a known bit, for every label or only LABEL, e.g. 0:0xC0:16.7 or " +
                 "leftBlinker@0:0xC0:16.7 (repeatable)")
  o.add_argument("--out", default=None, help="output prefix: writes PREFIX.md and PREFIX.csv (default: stdout)")
  return p


def build_labels(log: CanLog, args, grid: np.ndarray) -> dict[str, np.ndarray]:
  labels: dict[str, np.ndarray] = {}
  if args.timeline:
    ivs = resolve(read_timeline(args.timeline), args.window, log.wall_start, log.duration, args.tz, args.clock_offset)
    for iv in ivs:
      if args.print_intervals:
        print(f"{iv.label}: {iv.start:.2f} .. {iv.end:.2f} s{' (point)' if iv.point else ''} {iv.note}",
              file=sys.stderr)
      if iv.end < grid[0] or iv.start > grid[-1]:
        print(f"warning: {iv.label} {iv.start:.1f}..{iv.end:.1f} s is outside the log", file=sys.stderr)
    for nm in dict.fromkeys(iv.label for iv in ivs):
      labels[nm] = indicator([iv for iv in ivs if iv.label == nm], grid)
  for expr in args.from_carstate:
    labels[expr] = carstate_indicator(log, expr, grid)
    if args.print_intervals:
      for iv in carstate_intervals(log, expr):
        print(f"{expr}: {iv.start:.2f} .. {iv.end:.2f} s", file=sys.stderr)
  if args.label:
    labels = {k: v for k, v in labels.items() if k in args.label}
  for nm, y in list(labels.items()):
    if not y.any() or y.all():
      print(f"warning: label {nm!r} is {'never' if not y.any() else 'always'} active on the grid, skipped",
            file=sys.stderr)
      del labels[nm]
  return labels


def main(argv=None):
  args = build_parser().parse_args(argv)
  if not args.timeline and not args.from_carstate:
    build_parser().error("need --timeline and/or --from-carstate")
  log = load_from_args(args)
  t0 = args.t_min if args.t_min is not None else 0.0
  t1 = args.t_max if args.t_max is not None else log.duration
  grid = np.arange(t0, t1, args.dt)
  labels = build_labels(log, args, grid)
  if not labels:
    sys.exit("no usable labels")
  dbc = load_dbc(args.dbc)
  dbc_buses = parse_int_list(args.dbc_buses) or []
  stats = []
  for key in log.keys(parse_int_list(args.bus), args.include_tx, args.min_rate, not args.no_diag):
    bus, addr = key
    stats.append(analyze(log.msgs[key], dbc.get(addr) if (bus & 0x7F) in dbc_buses else None))
  results = correlate(log, labels, grid, stats, args.dt, args.max_lag, args.fields, args.envelope)
  md = render(results, labels, args.dt, args.top)
  if args.expect:
    md += "\n" + render_expect(results, args.expect)
  if args.out:
    prefix = args.out[:-3] if args.out.endswith(".md") else args.out
    os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)
    with open(prefix + ".md", "w") as f:
      f.write(md)
    write_csv(results, prefix + ".csv", args.top)
    print(f"wrote {prefix}.md, {prefix}.csv", file=sys.stderr)
  else:
    sys.stdout.write(md)
  return results


if __name__ == "__main__":
  main()
