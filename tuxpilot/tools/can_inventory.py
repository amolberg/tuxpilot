#!/usr/bin/env python3
"""CAN inventory: per bus and address, the count, rate, payload lengths, DBC name and per-bit change counts.

Flags counter/checksum-like bits and "rarely changing" bits (changed 1..--rare-max times), the best candidates
for event signals such as warnings, lamps and switches.

  python -m tuxpilot.tools.can_inventory <log>... [--bus 0,2] [--min-rate 1] [--dbc mg_canfd] [--out report/route]

Bit numbering everywhere is the DBC one: bit = byte*8 + bit_in_byte, bit_in_byte 0 = LSB.
Bitmap legend (one char per bit, MSB first within each byte):
  .  never changes      r  rare (1..rare-max changes)     x  changes more often     #  noisy (flips in >25% of frames)
  C  counter-like       K  checksum-like
"""
from __future__ import annotations

import argparse
import csv
import datetime
import os
import sys
from dataclasses import dataclass, field

import numpy as np

from tuxpilot.tools import _env  # noqa: F401
from tuxpilot.tools.canlog import CanLog, MsgSeries, add_load_args, load_from_args

NOISY_RATIO = 0.25


# ---------------------------------------------------------------- DBC

@dataclass
class DbcMsg:
  name: str
  size: int
  bit_to_sig: dict[int, str]   # DBC bit index -> signal name
  sigs: list[str]


def signal_bits(start_bit: int, size: int, little_endian: bool) -> list[int]:
  """DBC bit indices (byte*8 + bit, LSB = 0) covered by a signal."""
  if little_endian:
    return list(range(start_bit, start_bit + size))
  bits, b = [], start_bit  # Motorola: start bit is the MSB, walk down then to the next byte's bit 7
  for _ in range(size):
    bits.append(b)
    b = b - 1 if b % 8 else b + 15
  return bits


def load_dbc(name: str | None) -> dict[int, DbcMsg]:
  if not name or name.lower() == "none":
    return {}
  from opendbc.can.dbc import DBC
  dbc = DBC(name)
  out = {}
  for addr, msg in dbc.addr_to_msg.items():
    b2s = {}
    for s in msg.sigs.values():
      for b in signal_bits(s.start_bit, s.size, s.is_little_endian):
        b2s.setdefault(b, s.name)
    out[addr] = DbcMsg(msg.name, msg.size, b2s, list(msg.sigs))
  return out


def parse_int_list(s: str | None) -> list[int] | None:
  if s is None or s == "":
    return None
  return [int(x, 0) for x in s.split(",")]


# ---------------------------------------------------------------- per-message analysis

@dataclass
class MsgStats:
  bus: int
  addr: int
  count: int
  rate: float
  lens: list[int]
  nbits: int
  flips: np.ndarray        # (nbits,) number of value changes between consecutive frames
  pairs: np.ndarray        # (nbits,) number of consecutive frame pairs where the bit exists
  ones: np.ndarray         # (nbits,) fraction of frames with the bit set
  counter: np.ndarray      # (nbits,) bool
  checksum: np.ndarray     # (nbits,) bool
  change_times: dict[int, list[float]] = field(default_factory=dict)  # rare bits -> times of changes
  dbc: DbcMsg | None = None
  rare: np.ndarray | None = None  # (nbits,) bool, see set_rare()
  notes: dict[int, tuple[str, float, float]] = field(default_factory=dict)  # bit -> best carState (expr, mcc, lag)

  @property
  def flip_ratio(self) -> np.ndarray:
    return self.flips / np.maximum(self.pairs, 1)

  @property
  def changing(self) -> np.ndarray:
    return self.flips > 0

  @property
  def excluded(self) -> np.ndarray:
    return self.counter | self.checksum

  def set_rare(self, rare_max: int, rare_max_ratio: float) -> None:
    """rare = changed 1..rare_max times and in at most rare_max_ratio of the frames (slow messages don't qualify)"""
    self.rare = (self.flips >= 1) & (self.flips <= rare_max) & (self.flip_ratio <= rare_max_ratio) & ~self.excluded

  def bitmap(self, bytes_per_line: int = 16) -> str:
    chars = []
    ratio = self.flip_ratio
    for b in range(self.nbits):
      if self.counter[b]:
        c = "C"
      elif self.checksum[b]:
        c = "K"
      elif self.flips[b] == 0:
        c = "."
      elif self.rare[b]:
        c = "r"
      elif ratio[b] > NOISY_RATIO:
        c = "#"
      else:
        c = "x"
      chars.append(c)
    byte_strs = ["".join(reversed(chars[i * 8:(i + 1) * 8])) for i in range(self.nbits // 8)]
    lines = []
    for i in range(0, len(byte_strs), bytes_per_line):
      lines.append(f"B{i:02d} " + " ".join(byte_strs[i:i + bytes_per_line]))
    return "\n".join(lines)


def _bit_matrix(data: np.ndarray) -> np.ndarray:
  return np.unpackbits(data, axis=1, bitorder="little")


def detect_counters(data: np.ndarray, valid: np.ndarray) -> np.ndarray:
  """bool per bit: 4-bit nibbles or bytes that mostly step by +1 (mod 16/256; repeats and skips allowed)."""
  n, nbytes = data.shape
  out = np.zeros(nbytes * 8, dtype=bool)
  if n < 32:
    return out
  for j in range(nbytes):
    ok = valid[1:, j] & valid[:-1, j]
    if ok.sum() < 16:
      continue
    col = data[:, j].astype(np.int32)
    # full 8-bit counter: needs most of the 256 values, so a 4-bit counter plus a few signal bits in the other
    # nibble (e.g. MG4 GAS_PEDAL.BrkPdlSw next to the counter) doesn't qualify
    d8 = (col[1:] - col[:-1])[ok] % 256
    if len(np.unique(col)) >= 128 and np.mean(d8 == 1) >= 0.5 and np.mean(d8 <= 2) >= 0.9:
      out[j * 8:(j + 1) * 8] = True
      continue
    for shift in (0, 4):
      v = (col >> shift) & 0xF
      d = (v[1:] - v[:-1])[ok] % 16
      # MG4 counters run 0..14 (the 14 -> 0 wrap is a step of 2) and senders repeat and skip values
      if len(np.unique(v)) >= 8 and np.mean(d == 1) >= 0.5 and np.mean(d <= 2) >= 0.9:
        out[j * 8 + shift:j * 8 + shift + 4] = True
  return out


def analyze(ms: MsgSeries, dbc_msg: DbcMsg | None = None, rare_max: int = 20, rare_max_ratio: float = 0.02,
            max_times: int = 1000) -> MsgStats:
  data, n = ms.data, ms.count
  nbytes = ms.maxlen
  valid = np.arange(nbytes)[None, :] < ms.lens[:, None]           # (n, nbytes)
  bits = _bit_matrix(data)                                          # (n, nbits)
  vbits = np.repeat(valid, 8, axis=1)
  pair_ok = vbits[1:] & vbits[:-1]
  changed = (bits[1:] != bits[:-1]) & pair_ok
  flips = changed.sum(axis=0)
  pairs = pair_ok.sum(axis=0)
  ones = (bits * vbits).sum(axis=0) / np.maximum(vbits.sum(axis=0), 1)

  counter = detect_counters(data, valid)
  checksum = np.zeros_like(counter)
  if dbc_msg is not None:
    for b, sig in dbc_msg.bit_to_sig.items():
      if b < len(counter):
        up = sig.upper()
        if "COUNTER" in up:
          counter[b] = True
        elif "CHECKSUM" in up or up.startswith("CRC"):
          checksum[b] = True
  if counter.any() and n >= 32:
    # a CRC over a counter changes in (nearly) every frame, with most of its bits toggling often. With an otherwise
    # static payload it only takes as many values as the counter does, so don't require many distinct values.
    ratio = flips / np.maximum(pairs, 1)
    for j in range(nbytes):
      sl = slice(j * 8, (j + 1) * 8)
      if counter[sl].any():
        continue
      ok = valid[1:, j] & valid[:-1, j]
      if ok.sum() < 16:
        continue
      byte_change = np.mean(data[1:, j][ok] != data[:-1, j][ok])
      if byte_change >= 0.9 and np.sum(ratio[sl] > NOISY_RATIO) >= 4:
        checksum[sl] = True

  st = MsgStats(ms.bus, ms.addr, n, ms.rate(), sorted(set(ms.lens.tolist())), nbytes * 8, flips, pairs, ones,
                counter, checksum, dbc=dbc_msg)
  st.set_rare(rare_max, rare_max_ratio)
  for b in np.nonzero(st.rare)[0]:
    idx = np.nonzero(changed[:, b])[0][:max_times]
    st.change_times[int(b)] = [float(ms.t[i + 1]) for i in idx]  # rare bits change <= rare_max times
  return st


def inventory(log: CanLog, dbc: dict[int, DbcMsg], buses=None, dbc_buses=(0, 2), min_rate=0.0, include_tx=False,
              rare_max=20, rare_max_ratio=0.02, diag=True) -> list[MsgStats]:
  out = []
  for key in log.keys(buses, include_tx, min_rate, diag):
    bus, addr = key
    dm = dbc.get(addr) if (bus & 0x7F) in dbc_buses else None
    out.append(analyze(log.msgs[key], dm, rare_max, rare_max_ratio))
  return out


# ---------------------------------------------------------------- output

def fmt_addr(addr: int) -> str:
  return f"0x{addr:03X}"


def fmt_bit(b: int) -> str:
  return f"{b // 8}.{b % 8}"


def sig_label(st: MsgStats, b: int) -> str:
  if st.dbc is None:
    return ""
  return st.dbc.bit_to_sig.get(b, "")


def wall_str(log: CanLog, t: float) -> str:
  if log.wall_start is None:
    return ""
  return datetime.datetime.fromtimestamp(log.wall_start + t, datetime.UTC).strftime("%H:%M:%S")


def write_csvs(stats: list[MsgStats], prefix: str, rare_max: int) -> list[str]:
  msg_csv, bit_csv = prefix + ".csv", prefix + "_bits.csv"
  with open(msg_csv, "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["bus", "addr", "addr_hex", "dbc_name", "count", "rate_hz", "lens", "changing_bits", "rare_bits",
                "counter_bits", "checksum_bits"])
    for st in stats:
      w.writerow([st.bus, st.addr, fmt_addr(st.addr), st.dbc.name if st.dbc else "", st.count, f"{st.rate:.2f}",
                  "/".join(map(str, st.lens)), int(st.changing.sum()), int(st.rare.sum()),
                  int(st.counter.sum()), int(st.checksum.sum())])
  with open(bit_csv, "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["bus", "addr_hex", "bit", "byte", "bit_in_byte", "flips", "flip_ratio", "ones_frac", "flag",
                "dbc_signal"])
    for st in stats:
      ratio = st.flip_ratio
      for b in np.nonzero(st.changing | st.excluded)[0]:
        flag = "counter" if st.counter[b] else "checksum" if st.checksum[b] else \
               "rare" if st.rare[b] else "noisy" if ratio[b] > NOISY_RATIO else ""
        w.writerow([st.bus, fmt_addr(st.addr), b, b // 8, b % 8, int(st.flips[b]), f"{ratio[b]:.4f}",
                    f"{st.ones[b]:.4f}", flag, sig_label(st, b)])
  rare_csv = prefix + "_rare.csv"
  with open(rare_csv, "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["bus", "addr_hex", "dbc_name", "bits", "dbc_signals", "changes", "ones_frac", "change_times_s",
                "carstate_match", "carstate_mcc", "carstate_lag_s"])
    for st in stats:
      for bits in rare_groups(st):
        note = st.notes.get(bits[0])
        w.writerow([st.bus, fmt_addr(st.addr), st.dbc.name if st.dbc else "", fmt_bits(bits),
                    ";".join(dict.fromkeys(x for x in (sig_label(st, b) for b in bits) if x)), int(st.flips[bits[0]]),
                    "/".join(f"{st.ones[b]:.4f}" for b in bits),
                    " ".join(f"{t:.2f}" for t in st.change_times.get(bits[0], [])),
                    note[0] if note else "", f"{note[1]:.3f}" if note else "", f"{note[2]:.2f}" if note else ""])
  return [msg_csv, bit_csv, rare_csv]


def render_markdown(log: CanLog, stats: list[MsgStats], rare_max: int, dbc_name: str | None,
                    title: str = "CAN inventory", bitmaps: bool = True, annotate_min: float | None = None) -> str:
  L = [f"# {title}", ""]
  L.append(f"- Logs: {len(log.sources)} file(s), {log.duration:.1f} s"
           + (f", t=0 at {datetime.datetime.fromtimestamp(log.wall_start, datetime.UTC):%Y-%m-%d %H:%M:%S} UTC"
              if log.wall_start else ""))
  L.append(f"- DBC: `{dbc_name or 'none'}`; rare = changed 1..{rare_max} times and in ≤2% of frames by default; bits are `byte.bit` (bit 0 = LSB)")
  L.append("")
  for bus in sorted({s.bus for s in stats}):
    bstats = [s for s in stats if s.bus == bus]
    L.append(f"## Bus {bus}")
    L.append("")
    L.append(f"{len(bstats)} addresses, {sum(s.count for s in bstats)} frames, " +
             f"{sum(1 for s in bstats if s.dbc is None)} not in the DBC.")
    L.append("")
    L.append("| addr | dec | DBC name | count | Hz | len | changing bits | rare bits | ctr/crc bits |")
    L.append("|---|---:|---|---:|---:|---|---:|---:|---:|")
    for s in bstats:
      name = s.dbc.name if s.dbc else "**—**"
      addr = fmt_addr(s.addr) if s.dbc else f"**{fmt_addr(s.addr)}**"
      L.append(f"| {addr} | {s.addr} | {name} | {s.count} | {s.rate:.1f} | {'/'.join(map(str, s.lens))} | " +
               f"{int(s.changing.sum())} | " +
               f"{int(s.rare.sum())} | {int(s.counter.sum())}/{int(s.checksum.sum())} |")
    L.append("")
  L += render_rare(log, stats, rare_max, annotate_min)
  if bitmaps:
    L.append("## Bitmaps")
    L.append("")
    L.append("One char per bit, bytes MSB first: `.` constant, `r` rare, `x` changes, `#` noisy, `C` counter, " +
             "`K` checksum.")
    L.append("")
    for s in stats:
      if not (s.changing.any()):
        continue
      L.append(f"<details><summary>bus {s.bus} {fmt_addr(s.addr)} {s.dbc.name if s.dbc else ''}</summary>")
      L.append("")
      L.append("```")
      L.append(s.bitmap())
      L.append("```")
      L.append("</details>")
      L.append("")
  return "\n".join(L) + "\n"


def fmt_bits(bits: list[int]) -> str:
  """[48, 49, 50, 51, 60] -> '6.0-6.3, 7.4' (runs of consecutive bit indices)"""
  runs: list[list[int]] = []
  for b in sorted(bits):
    if runs and b == runs[-1][-1] + 1:
      runs[-1].append(b)
    else:
      runs.append([b])
  return ", ".join(fmt_bit(r[0]) if len(r) == 1 else f"{fmt_bit(r[0])}-{fmt_bit(r[-1])}" for r in runs)


def rare_groups(st: MsgStats) -> list[list[int]]:
  """rare bits of one message, grouped when they change at exactly the same frames (= one multi-bit field)"""
  groups: dict[tuple, list[int]] = {}
  for b in np.nonzero(st.rare)[0]:
    groups.setdefault(tuple(st.change_times.get(int(b), [])), []).append(int(b))
  return list(groups.values())


def _rare_rows(log: CanLog, stats: list[MsgStats]):
  for s in stats:
    for bits in rare_groups(s):
      yield s, bits, s.change_times.get(bits[0], []), s.notes.get(bits[0])


def _rare_line(log: CanLog, s: MsgStats, bits: list[int], times: list[float], note, annotated: bool) -> str:
  ts = ", ".join(f"{t:.1f}" + (f" [{wall_str(log, t)}]" if log.wall_start else "") for t in times[:4])
  if len(times) > 4:
    ts += ", …"
  sigs = ", ".join(dict.fromkeys(x for x in (sig_label(s, b) for b in bits) if x))
  ones = [100 * s.ones[b] for b in bits]
  pct = f"{ones[0]:.1f}" if len(bits) == 1 else f"{min(ones):.0f}-{max(ones):.0f}"
  addr = fmt_addr(s.addr) if s.dbc else f"**{fmt_addr(s.addr)}**"
  line = (f"| {s.bus} | {addr} | {s.dbc.name if s.dbc else '—'} | {fmt_bits(bits)} | {sigs} | " +
          f"{int(s.flips[bits[0]])} | {pct} | {ts} |")
  if annotated:
    line += f" {note[0]} {note[1]:+.2f}" + (f" @{note[2]:+.1f}s" if note[2] else "") + " |" if note else " |"
  return line


def render_rare(log: CanLog, stats: list[MsgStats], rare_max: int, annotate_min: float | None = None) -> list[str]:
  """rare-bit tables. With annotations (see can_correlate.annotate_rare), split into unexplained candidates and
  bits whose best carState match has |MCC| >= annotate_min."""
  annotated = annotate_min is not None
  L = ["## Rarely changing bits", ""]
  L.append(f"Bits that changed 1..{rare_max} times (counters/checksums excluded); bits that always change together " +
           "are one row. Change times are seconds from log start"
           + (" (UTC wall clock in brackets)" if log.wall_start else "") + ". Addresses not in the DBC are bold.")
  if annotated:
    L.append("The last column is the carState ground truth that matches best (MCC, lag); rows with |MCC| >= " +
             f"{annotate_min} are listed separately as explained.")
  L.append("")
  head = "| bus | addr | DBC name | bits | DBC signal | changes | % set | first changes (s) |"
  sep = "|---:|---|---|---|---|---:|---:|---|"
  if annotated:
    head, sep = head + " best carState match |", sep + "---|"
  rows = list(_rare_rows(log, stats))
  if not annotated:
    L += [head, sep] + [_rare_line(log, *r, False) for r in rows] + [""]
    return L

  def explained(r):
    return r[3] is not None and abs(r[3][1]) >= annotate_min
  for title, sel in (("Unexplained (candidates)", [r for r in rows if not explained(r)]),
                     ("Explained by carState", [r for r in rows if explained(r)])):
    L += [f"### {title}", "", f"{len(sel)} group(s).", "", head, sep] + [_rare_line(log, *r, True) for r in sel] + [""]
  return L


def build_parser() -> argparse.ArgumentParser:
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  add_load_args(p)
  p.add_argument("--bus", default=None, help="comma separated buses (default: all received buses, src < 128)")
  p.add_argument("--min-rate", type=float, default=0.0, help="skip addresses below this rate (Hz)")
  p.add_argument("--dbc", default="mg_canfd", help="opendbc DBC name or path, 'none' to disable (default mg_canfd)")
  p.add_argument("--dbc-buses", default="0,2", help="buses the DBC applies to (default 0,2 = MG4 pt + camera)")
  p.add_argument("--rare-max", type=int, default=20, help="max changes for a 'rarely changing' bit (default 20)")
  p.add_argument("--rare-max-ratio", type=float, default=0.02,
                 help="max fraction of frames in which a rare bit may change (default 0.02)")
  p.add_argument("--include-tx", action="store_true", help="also include openpilot TX echoes (src >= 128)")
  p.add_argument("--no-diag", action="store_true", help="skip diagnostic addresses (0x700-0x7FF, 0x18DAxxxx/0x18DBxxxx)")
  p.add_argument("--no-bitmaps", action="store_true", help="leave the per-address bitmaps out of the Markdown")
  p.add_argument("--annotate", action="store_true",
                 help="match each rare bit against carState ground truths (blinkers, doors, gear, ...) and split " +
                 "the rare list into unexplained candidates and explained bits")
  p.add_argument("--annotate-min", type=float, default=0.7, help="|MCC| that counts as explained (default 0.7)")
  p.add_argument("--title", default="CAN inventory")
  p.add_argument("--out", default=None, help="output prefix: writes PREFIX.md, PREFIX.csv, PREFIX_bits.csv, " +
                 "PREFIX_rare.csv (default: Markdown to stdout)")
  return p


def main(argv=None):
  args = build_parser().parse_args(argv)
  log = load_from_args(args)
  dbc = load_dbc(args.dbc)
  stats = inventory(log, dbc, parse_int_list(args.bus), parse_int_list(args.dbc_buses) or [], args.min_rate,
                    args.include_tx, args.rare_max, args.rare_max_ratio, not args.no_diag)
  if args.annotate:
    from tuxpilot.tools.can_correlate import annotate_rare
    annotate_rare(log, stats)
  md = render_markdown(log, stats, args.rare_max, args.dbc, args.title, not args.no_bitmaps,
                       args.annotate_min if args.annotate else None)
  if args.out:
    prefix = args.out[:-3] if args.out.endswith(".md") else args.out
    os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)
    with open(prefix + ".md", "w") as f:
      f.write(md)
    written = [prefix + ".md"] + write_csvs(stats, prefix, args.rare_max)
    print("wrote " + ", ".join(written), file=sys.stderr)
  else:
    sys.stdout.write(md)
  return stats


if __name__ == "__main__":
  main()
