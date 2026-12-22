"""Offline tests for the RE toolkit (synthetic log, no network). Run from the repo root:

  OPENDBC_REPO=/path/to/opendbc_repo python -m pytest tuxpilot/tools/tests
  OPENDBC_REPO=/path/to/opendbc_repo python -m unittest discover -s tuxpilot/tools/tests -t .
"""
import contextlib
import datetime
import io
import os
import shutil
import tempfile
import unittest

import numpy as np

from tuxpilot.tools import can_correlate, can_inventory, canlog, timeline
from tuxpilot.tools.tests import synthetic as syn


class SyntheticLogTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.tmp = tempfile.mkdtemp(prefix="tuxpilot-test-")
    cls.rlog = syn.write_rlog(os.path.join(cls.tmp, "rlog.zst"))
    cls.cache = os.path.join(cls.tmp, "cache")
    cls.log = canlog.load(cls.rlog, cache_dir=cls.cache, verbose=False)
    cls.dbc = can_inventory.load_dbc("mg_canfd")
    cls.stats = {(s.bus, s.addr): s for s in can_inventory.inventory(cls.log, cls.dbc)}

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.tmp, ignore_errors=True)

  def run_cli(self, main, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
      res = main(argv + ["--cache-dir", self.cache])
    return res, out.getvalue()

  # ---- loader
  def test_load(self):
    log = self.log
    self.assertEqual(set(log.msgs), {(0, 0x123), (0, 0x0C0), (1, 0x456), (2, 0x789)})
    ms = log.msgs[(0, 0x123)]
    self.assertEqual(ms.count, int(syn.DURATION * 100))
    self.assertEqual(ms.data.shape, (ms.count, 24))
    self.assertAlmostEqual(ms.t[0], 0.0)
    self.assertAlmostEqual(ms.rate(), 100.0, places=3)
    self.assertAlmostEqual(log.msgs[(1, 0x456)].rate(), 50.0, places=3)
    self.assertAlmostEqual(log.wall_start, syn.WALL_START, places=3)
    t, v = log.carstate["leftBlinker"]
    self.assertEqual(len(t), int(syn.DURATION * 20))
    self.assertTrue(v.any())
    self.assertEqual(log.carstate_enums["gearShifter"][int(log.carstate["gearShifter"][1][0])], "drive")

  def test_cache_roundtrip(self):
    cached = canlog.load(self.rlog, cache_dir=self.cache, verbose=False)
    npz = os.listdir(os.path.join(self.cache, "npz"))
    self.assertEqual(len(npz), 1)
    for key, ms in self.log.msgs.items():
      np.testing.assert_array_equal(cached.msgs[key].data, ms.data)
      np.testing.assert_array_equal(cached.msgs[key].t, ms.t)
    self.assertEqual(cached.carstate_enums, self.log.carstate_enums)
    self.assertEqual(cached.t0_ns, self.log.t0_ns)

  def test_minimal_reader_matches_logreader(self):
    from openpilot.cereal import log as capnp_log
    import zstandard
    with open(self.rlog, "rb") as f:
      dat = zstandard.ZstdDecompressor().stream_reader(f.read()).read()
    n = sum(len(e.can) for e in capnp_log.Event.read_multiple_bytes(dat) if e.which() == "can")
    self.assertEqual(n, sum(ms.count for ms in self.log.msgs.values()))

  def test_parse_segments(self):
    self.assertEqual(canlog.parse_segments("0:3", 27), [0, 1, 2])
    self.assertEqual(canlog.parse_segments("3", 27), [3])
    self.assertEqual(canlog.parse_segments("1,4-6", 27), [1, 4, 5, 6])
    self.assertEqual(canlog.parse_segments(None, 3), [0, 1, 2])
    self.assertEqual(canlog.parse_segments("-2:", 5), [3, 4])
    self.assertIsNotNone(canlog.ROUTE_RE.match("73d49d6e14131585/00000122--524c127afa/0:3"))
    self.assertIsNotNone(canlog.ROUTE_RE.match("73d49d6e14131585|00000122--524c127afa"))
    self.assertIsNone(canlog.ROUTE_RE.match("some/local/file.zst"))

  # ---- inventory
  def test_inventory_flags(self):
    st = self.stats[(0, 0x123)]
    self.assertTrue(st.counter[5 * 8:5 * 8 + 4].all(), "counter nibble")
    self.assertFalse(st.counter[5 * 8 + 4:6 * 8].any())
    self.assertTrue(st.checksum[4 * 8:5 * 8].all(), "checksum byte")
    self.assertTrue(st.rare[syn.EVENT_BIT], "event bit is a rare-change candidate")
    self.assertEqual(st.flips[syn.EVENT_BIT], 2 * len(syn.EVENTS))
    self.assertFalse(st.rare[6 * 8:7 * 8].any(), "noisy analog byte is not rare")
    self.assertFalse(st.changing[7 * 8:8 * 8].any(), "constant byte")
    self.assertEqual(len(st.change_times[syn.EVENT_BIT]), 2 * len(syn.EVENTS))
    self.assertAlmostEqual(st.change_times[syn.EVENT_BIT][0], syn.EVENTS[0][0] + syn.EVENT_LAG, places=2)
    decoy = self.stats[(1, 0x456)]
    self.assertTrue(decoy.rare[7 * 8 + 7])
    self.assertEqual(decoy.flips[7 * 8 + 7], 1)
    self.assertFalse(decoy.counter.any() or decoy.checksum.any())
    self.assertFalse(self.stats[(2, 0x789)].changing.any())

  def test_inventory_dbc_names(self):
    st = self.stats[(0, 0x0C0)]
    self.assertEqual(st.dbc.name, "TURN_SIGNALS")
    self.assertEqual(can_inventory.sig_label(st, 16 * 8 + 7), "TurnIndLeft")
    self.assertTrue(st.checksum[4 * 8:5 * 8].all() and st.counter[5 * 8:5 * 8 + 4].all())
    self.assertIsNone(self.stats[(0, 0x123)].dbc)

  def test_signal_bits(self):
    self.assertEqual(can_inventory.signal_bits(135, 1, False), [135])
    self.assertEqual(can_inventory.signal_bits(55, 16, False), list(range(55, 47, -1)) + list(range(63, 55, -1)))
    self.assertEqual(can_inventory.signal_bits(3, 4, True), [3, 4, 5, 6])

  def test_inventory_cli(self):
    prefix = os.path.join(self.tmp, "inv", "out")
    stats, _ = self.run_cli(can_inventory.main, [self.rlog, "--out", prefix, "--bus", "0,1"])
    self.assertEqual({s.bus for s in stats}, {0, 1})
    md = open(prefix + ".md").read()
    self.assertIn("**0x123**", md)  # not in the DBC -> bold
    self.assertIn("TURN_SIGNALS", md)
    self.assertIn("| 16.3 |", md)  # the event bit in the rare-bit table
    bits_csv = open(prefix + "_bits.csv").read()
    self.assertIn("0,0x123,131,16,3,12,", bits_csv)
    _, out = self.run_cli(can_inventory.main, [self.rlog, "--min-rate", "60", "--no-bitmaps"])
    self.assertNotIn("0x456", out)

  # ---- correlation
  def write_timeline(self) -> str:
    tz = datetime.timezone(datetime.timedelta(hours=1))  # notes in CET, phone 2 s fast
    lines = ["# synthetic notes", "label,start_s,end_s,note"]
    for k, (a, b) in enumerate(syn.EVENTS):
      a_j, b_j = a + (0.4 if k % 2 else -0.3), b + 0.2  # notes are a bit off
      if k == 0:
        lines.append(f"bsd_left,{a_j},,point event")
      elif k == 1:
        wa = datetime.datetime.fromtimestamp(syn.WALL_START + a_j + 2, tz).strftime("%H:%M:%S")
        wb = datetime.datetime.fromtimestamp(syn.WALL_START + b_j + 2, tz).strftime("%H:%M:%S")
        lines.append(f"bsd_left,{wa},{wb},wall clock")
      elif k == 2:
        lines.append(f"bsd_left,{int(a_j // 60)}m{a_j % 60:.1f},{int(b_j // 60)}m{b_j % 60:.1f}")
      else:
        lines.append(f"bsd_left , {a_j:.1f} , {b_j:.1f} , note, with comma")
    path = os.path.join(self.tmp, "events.csv")
    with open(path, "w") as f:
      f.write("\n".join(lines) + "\n")
    return path

  def test_correlate_timeline_ranks_event_bit_first(self):
    tl = self.write_timeline()
    for extra in ([], ["--fields"]):
      results, out = self.run_cli(can_correlate.main, [self.rlog, "--timeline", tl, "--tz", "+01:00",
                                                       "--clock-offset", "2"] + extra)
      top = results["bsd_left"][0]
      self.assertEqual((top.feature.bus, top.feature.addr, top.feature.kind, top.feature.index),
                       (0, syn.EVENT_ADDR, "bit", syn.EVENT_BIT), out)
      self.assertGreater(top.mcc, 0.8)
      self.assertAlmostEqual(top.lag, syn.EVENT_LAG, delta=0.3)
      self.assertEqual(can_correlate.find_rank(results["bsd_left"], 0, syn.EVENT_ADDR, syn.EVENT_BIT)[0], 1)
      self.assertIn("| 1 | 0 | 0x123 |", out)

  def test_correlate_excludes_counters(self):
    tl = self.write_timeline()
    results, _ = self.run_cli(can_correlate.main, [self.rlog, "--timeline", tl, "--tz", "+01:00"])
    for s in results["bsd_left"]:
      for f in [s.feature, *s.also]:
        if f.addr in (0x123, 0x0C0) and f.bus == 0:
          self.assertFalse(32 <= f.index < 44, f"counter/checksum bit {f.where()} scored")

  def test_from_carstate(self):
    results, _ = self.run_cli(can_correlate.main, [self.rlog, "--from-carstate", "leftBlinker", "--envelope", "1.0",
                                                   "--expect", "0:0xC0:16.7", "--out", os.path.join(self.tmp, "corr")])
    md = open(os.path.join(self.tmp, "corr.md")).read()
    self.assertIn("| leftBlinker | bus0 0x0C0 16.7 | 2 |", md)  # raw bit is #2 behind its own 'toggling' envelope
    self.assertEqual(can_correlate.parse_expect("1:0x1F5:7.1"), (1, 0x1F5, 57))
    top = results["leftBlinker"][0]
    self.assertEqual((top.feature.addr, top.feature.index, top.feature.kind), (0x0C0, 16 * 8 + 7, "env"))
    self.assertEqual(top.feature.signal, "TurnIndLeft")
    self.assertGreater(top.mcc, 0.9)
    # without the envelope the raw blinking bit still ranks first, at a lower score (~50% duty)
    results, _ = self.run_cli(can_correlate.main, [self.rlog, "--from-carstate", "leftBlinker"])
    top = results["leftBlinker"][0]
    self.assertEqual((top.feature.addr, top.feature.index), (0x0C0, 16 * 8 + 7))
    self.assertTrue(os.path.exists(os.path.join(self.tmp, "corr.csv")))

  def test_carstate_expressions(self):
    grid = np.arange(0, syn.DURATION, 0.05)
    self.assertTrue(can_correlate.carstate_indicator(self.log, "gearShifter=drive", grid).all())
    self.assertTrue(can_correlate.carstate_indicator(self.log, "vEgo>10", grid).all())
    self.assertFalse(can_correlate.carstate_indicator(self.log, "vEgo<10", grid).any())
    with self.assertRaises(ValueError):
      can_correlate.carstate_indicator(self.log, "gearShifter=reverse", grid)
    ivs = can_correlate.carstate_intervals(self.log, "leftBlinker")
    self.assertEqual(len(ivs), len(syn.BLINKS))
    self.assertAlmostEqual(ivs[0].start, syn.BLINKS[0][0], delta=0.06)

  def test_mcc_math(self):
    y = np.array([0, 0, 1, 1, 1, 0, 0, 0, 0, 0], bool)
    X = np.stack([y, ~y, np.roll(y, 1), np.zeros_like(y)], axis=1).astype(np.uint8)
    mcc, *_ = can_correlate.score_block(X, y[:, None])
    np.testing.assert_allclose(mcc[:, 0], [1.0, -1.0, (2 * 6 - 1 * 1) / np.sqrt(3 * 7 * 3 * 7), 0.0], atol=1e-6)
    np.testing.assert_array_equal(can_correlate.shifted(y.astype(int), 1)[3:6], [1, 1, 1])


class TimelineTest(unittest.TestCase):
  def test_parse_times(self):
    P = timeline.parse_time
    self.assertEqual(P("123.5"), timeline.TimeRef("rel", 123.5))
    self.assertEqual(P("12m30"), timeline.TimeRef("rel", 750))
    self.assertEqual(P("12m30.5s"), timeline.TimeRef("rel", 750.5))
    self.assertEqual(P("1h2m3s"), timeline.TimeRef("rel", 3723))
    self.assertEqual(P("5m"), timeline.TimeRef("rel", 300))
    self.assertEqual(P("14:03:22"), timeline.TimeRef("wall", 14 * 3600 + 3 * 60 + 22))
    self.assertEqual(P("9:05:00.5"), timeline.TimeRef("wall", 9 * 3600 + 300.5))
    for bad in ("", "abc", "12:30", "25:00:00", "1:2:3"):
      with self.assertRaises(ValueError, msg=bad):
        P(bad)

  def test_parse_file(self):
    text = "\ufeff# comment\n\nlabel,start_s,end_s,note\nbsd_left,10,12,overtaken\n door , 30 ,, \nx,1,2,a,b\n"
    evs = timeline.parse_timeline(text.lstrip("\ufeff"))
    self.assertEqual([e.label for e in evs], ["bsd_left", "door", "x"])
    self.assertIsNone(evs[1].end)
    self.assertEqual(evs[0].note, "overtaken")
    self.assertEqual(evs[2].note, "a,b")
    self.assertEqual(evs[0].line, 4)
    with self.assertRaisesRegex(ValueError, "line 1"):
      timeline.parse_timeline("bsd_left,soon\n")
    with self.assertRaisesRegex(ValueError, "line 1"):
      timeline.parse_timeline("onlylabel\n")

  def test_resolve(self):
    wall0 = datetime.datetime(2026, 12, 3, 19, 41, 0, tzinfo=datetime.UTC).timestamp()
    evs = timeline.parse_timeline("a,20:41:30,20:41:40\nb,100,\nc,23:59:59,\n")
    ivs = timeline.resolve(evs[:2], window=4, log_wall_start=wall0, log_duration=600, tz="Europe/Berlin",
                           clock_offset=3)
    self.assertAlmostEqual(ivs[0].start, 27.0)  # 20:41:30 CET = 19:41:30 UTC, phone 3 s fast
    self.assertAlmostEqual(ivs[0].end, 37.0)
    self.assertEqual((ivs[1].start, ivs[1].end, ivs[1].point), (98.0, 102.0, True))
    # 23:59:59 UTC the day before is closer than the same day for a log starting just after midnight
    after_midnight = datetime.datetime(2026, 12, 4, 0, 0, 30, tzinfo=datetime.UTC).timestamp()
    iv = timeline.resolve([evs[2]], window=0, log_wall_start=after_midnight, log_duration=60)[0]
    self.assertAlmostEqual(iv.start, -31.0)
    with self.assertRaisesRegex(ValueError, "wall clock"):
      timeline.resolve(evs[:1], log_wall_start=None)
    with self.assertRaisesRegex(ValueError, "end before start"):
      timeline.resolve(timeline.parse_timeline("a,10,5\n"))

  def test_parse_tz(self):
    self.assertEqual(timeline.parse_tz("+01:00").utcoffset(None), datetime.timedelta(hours=1))
    self.assertEqual(timeline.parse_tz("-0530").utcoffset(None), -datetime.timedelta(hours=5, minutes=30))
    self.assertEqual(timeline.parse_tz("UTC"), datetime.UTC)


if __name__ == "__main__":
  unittest.main()
