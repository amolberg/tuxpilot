"""TuxPilot MADS state transport on customReservedRawData0: encode/decode and the freshness check."""
import itertools

import pytest

from tuxpilot.tests import stubs

stubs.install()

import openpilot.cereal.messaging as messaging
from openpilot.cereal.services import SERVICE_LIST
from tuxpilot.sunnypilot.mads.transport import (FORMAT_VERSION, MADS_OFF, SERVICE, MadsState, MadsStatus, decode, encode, read,
                                                read_last)


def test_service_declared_at_100hz():
  # the SubMaster alive check only works for a service with a frequency
  assert SERVICE_LIST[SERVICE].frequency == 100.
  assert SERVICE_LIST[SERVICE].should_log


@pytest.mark.parametrize("enabled,active,state", list(itertools.product((False, True), (False, True), MadsState)))
def test_roundtrip(enabled, active, state):
  status = MadsStatus(True, enabled, active, state)
  data = encode(status)
  assert len(data) == 3 and data[0] == FORMAT_VERSION
  assert decode(data) == status


def test_layout():
  assert encode(MadsStatus(True, True, True, MadsState.enabled)) == bytes((1, 0b111, 2))
  assert encode(MadsStatus(True, True, False, MadsState.paused)) == bytes((1, 0b011, 1))
  assert encode(MADS_OFF) == bytes((1, 0, 0))


@pytest.mark.parametrize("data", [None, b"", b"\x01\x07", b"\x01\x07\x02\x00", b"\x02\x07\x02", b"\x00\x07\x02",
                                  b"\x01\x07\x05", b"\x01\x0f\x02", b"\x01\x06\x02"])
def test_invalid_is_off(data):
  # wrong length, unknown version, unknown state, unknown flag bits, or enabled without available
  assert decode(data) == MADS_OFF


def _msg(payload: bytes, valid=True):
  return messaging.new_message(None, valid=valid, **{SERVICE: payload})


def test_message_carries_payload():
  msg = _msg(encode(MadsStatus(True, True, True, MadsState.enabled)))
  assert msg.which() == SERVICE
  assert decode(bytes(getattr(msg.as_reader(), SERVICE))).active


class TestRead:
  def setup_method(self):
    self.sm = messaging.SubMaster([SERVICE, 'selfdriveState'])
    self.active = encode(MadsStatus(True, True, True, MadsState.enabled))

  def test_never_received(self):
    self.sm.update_msgs(0., [])
    assert read(self.sm) == MADS_OFF
    assert read_last(self.sm) == MADS_OFF

  def test_fresh(self):
    self.sm.update_msgs(1.0, [_msg(self.active)])
    assert read(self.sm).active

  def test_stale(self):
    self.sm.update_msgs(1.0, [_msg(self.active)])
    self.sm.update_msgs(1.09, [])
    assert read(self.sm).active
    # more than 10 periods (0.1 s) without a message
    self.sm.update_msgs(1.11, [])
    assert read(self.sm) == MADS_OFF
    # soundd's alarm needs the last state even when it is stale
    assert read_last(self.sm).enabled

  def test_invalid_message(self):
    self.sm.update_msgs(1.0, [_msg(self.active, valid=False)])
    assert read(self.sm) == MADS_OFF
