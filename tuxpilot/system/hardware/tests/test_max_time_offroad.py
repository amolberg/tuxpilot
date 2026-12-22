from tuxpilot.tests import stubs
from tuxpilot.tests.fake_params import FakeParams, load_param_keys
from tuxpilot.system.hardware.max_time_offroad import max_time_offroad_exceeded

stubs.install()

from openpilot.system.hardware import power_monitoring as pm_mod
from openpilot.system.hardware.power_monitoring import PowerMonitoring, MAX_TIME_OFFROAD_S, DELAY_SHUTDOWN_TIME_S

H = 3600


class TestMaxTimeOffroadFunction:
  def test_registered_default_is_stock_30h(self):
    flags, t, default = load_param_keys()["MaxTimeOffroad"]
    assert "PERSISTENT" in flags and t == "INT"
    assert int(default) * 60 == MAX_TIME_OFFROAD_S == 30 * H

  def test_default(self):
    # unset (before manager writes defaults) and the registered default both give the stock 30 h
    for p in (FakeParams(), FakeParams({"MaxTimeOffroad": FakeParams().get("MaxTimeOffroad", return_default=True)})):
      assert not max_time_offroad_exceeded(p, 30 * H - 1, MAX_TIME_OFFROAD_S)
      assert max_time_offroad_exceeded(p, 30 * H + 1, MAX_TIME_OFFROAD_S)

  def test_unset_follows_stock_constant(self):
    assert max_time_offroad_exceeded(FakeParams(), 3600, 3599)
    assert not max_time_offroad_exceeded(FakeParams(), 3600, 3600)

  def test_set_value_minutes(self):
    p = FakeParams({"MaxTimeOffroad": 90})
    assert not max_time_offroad_exceeded(p, 90 * 60 - 1, MAX_TIME_OFFROAD_S)
    assert max_time_offroad_exceeded(p, 90 * 60, MAX_TIME_OFFROAD_S)
    # longer than stock is allowed too
    p.put("MaxTimeOffroad", 48 * 60)
    assert not max_time_offroad_exceeded(p, 31 * H, MAX_TIME_OFFROAD_S)
    assert max_time_offroad_exceeded(p, 48 * H, MAX_TIME_OFFROAD_S)

  def test_zero_is_no_limit(self):
    p = FakeParams({"MaxTimeOffroad": 0})
    for t in (0, 30 * H + 1, 1000 * H):
      assert not max_time_offroad_exceeded(p, t, MAX_TIME_OFFROAD_S)

  def test_invalid_falls_back_to_stock(self):
    for value in (-5, "garbage"):
      p = FakeParams()
      p.store["MaxTimeOffroad"] = str(value)
      assert not max_time_offroad_exceeded(p, 30 * H - 1, MAX_TIME_OFFROAD_S)
      assert max_time_offroad_exceeded(p, 30 * H + 1, MAX_TIME_OFFROAD_S)

  def test_params_error_falls_back_to_stock(self):
    class Broken:
      def get(self, *args, **kwargs):
        raise RuntimeError("disk")
    assert max_time_offroad_exceeded(Broken(), 30 * H + 1, MAX_TIME_OFFROAD_S)
    assert not max_time_offroad_exceeded(Broken(), 30 * H - 1, MAX_TIME_OFFROAD_S)


class TestPowerMonitoringHook:
  """should_shutdown() with a good battery, no ignition, in car: only the offroad timer can shut down."""

  def _should_shutdown(self, mocker, params, offroad_time):
    mocker.patch.object(pm_mod, "Params", lambda: params)
    now = 1e6
    mocker.patch("time.monotonic", return_value=now)
    pm = PowerMonitoring()
    pm.car_voltage_mV = 12.5e3
    pm.car_battery_capacity_uWh = 1e6
    return pm.should_shutdown(ignition=False, in_car=True, offroad_timestamp=now - offroad_time, started_seen=True)

  def test_default_30h(self, mocker):
    for p in (FakeParams(), FakeParams({"MaxTimeOffroad": 1800})):
      assert not self._should_shutdown(mocker, p, 30 * H - 10)
      assert self._should_shutdown(mocker, p, 30 * H + 10)

  def test_set_value(self, mocker):
    p = FakeParams({"MaxTimeOffroad": 60})
    assert not self._should_shutdown(mocker, p, 59 * 60)
    assert self._should_shutdown(mocker, p, 61 * 60)

  def test_set_value_below_delay_still_waits_for_delay(self, mocker):
    p = FakeParams({"MaxTimeOffroad": 1})
    assert not self._should_shutdown(mocker, p, DELAY_SHUTDOWN_TIME_S - 1)
    assert self._should_shutdown(mocker, p, DELAY_SHUTDOWN_TIME_S + 1)

  def test_no_limit(self, mocker):
    assert not self._should_shutdown(mocker, FakeParams({"MaxTimeOffroad": 0}), 100 * H)

  def test_no_limit_keeps_low_voltage_shutdown(self, mocker):
    p = FakeParams({"MaxTimeOffroad": 0})
    mocker.patch.object(pm_mod, "Params", lambda: p)
    mocker.patch("time.monotonic", return_value=1e6)
    pm = PowerMonitoring()
    pm.car_voltage_mV = 11.0e3
    assert pm.should_shutdown(ignition=False, in_car=True, offroad_timestamp=1e6 - 2 * DELAY_SHUTDOWN_TIME_S, started_seen=True)

  def test_ignition_blocks(self, mocker):
    p = FakeParams({"MaxTimeOffroad": 60})
    mocker.patch.object(pm_mod, "Params", lambda: p)
    mocker.patch("time.monotonic", return_value=1e6)
    pm = PowerMonitoring()
    assert not pm.should_shutdown(ignition=True, in_car=True, offroad_timestamp=1e6 - 2 * H, started_seen=True)
