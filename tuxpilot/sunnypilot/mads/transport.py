"""TuxPilot MADS state transport (not sunnypilot code; proposal 0001 section 6.2, question 4 a).

selfdrived publishes the MADS state on the existing `customReservedRawData0` service (`Event.customReservedRawData0 @124
:Data`), so no cereal struct and no new service is needed. Payload, 3 bytes:

  byte 0: format version (FORMAT_VERSION)
  byte 1: flags, bit0 available (Mads on and supported), bit1 enabled (includes paused), bit2 active (steering)
  byte 2: state (MadsState)

It is sent with every selfdriveState, and only while MADS is available: with `Mads` off nothing new is on the bus.
services.py declares the service at 100 Hz, so a SubMaster reader can tell a stale sender (`alive`). Every reader
treats a missing, stale, invalid or unknown payload as "MADS off".
"""
from enum import IntEnum
from typing import NamedTuple

SERVICE = "customReservedRawData0"
FORMAT_VERSION = 1

FLAG_AVAILABLE = 1 << 0
FLAG_ENABLED = 1 << 1
FLAG_ACTIVE = 1 << 2


class MadsState(IntEnum):
  # sunnypilot custom.ModularAssistiveDrivingSystem.ModularAssistiveDrivingSystemState, same order
  disabled = 0
  paused = 1
  enabled = 2
  softDisabling = 3
  overriding = 4


class MadsStatus(NamedTuple):
  available: bool = False
  enabled: bool = False
  active: bool = False
  state: MadsState = MadsState.disabled


MADS_OFF = MadsStatus()


def encode(status: MadsStatus) -> bytes:
  flags = (FLAG_AVAILABLE if status.available else 0) | (FLAG_ENABLED if status.enabled else 0) | (FLAG_ACTIVE if status.active else 0)
  return bytes((FORMAT_VERSION, flags, int(status.state)))


def decode(data: bytes | None) -> MadsStatus:
  """The status in a payload, MADS_OFF for anything that is not a valid payload of this version"""
  if data is None or len(data) != 3 or data[0] != FORMAT_VERSION or data[2] not in MadsState._value2member_map_:
    return MADS_OFF
  flags = data[1]
  if flags & ~(FLAG_AVAILABLE | FLAG_ENABLED | FLAG_ACTIVE):
    return MADS_OFF
  status = MadsStatus(bool(flags & FLAG_AVAILABLE), bool(flags & FLAG_ENABLED), bool(flags & FLAG_ACTIVE), MadsState(data[2]))
  # an unavailable MADS is never enabled or active
  return status if status.available else MADS_OFF


def read(sm) -> MadsStatus:
  """The current MADS status from a SubMaster that subscribes to SERVICE, MADS_OFF unless it is fresh and valid"""
  if not (sm.seen[SERVICE] and sm.alive[SERVICE] and sm.valid[SERVICE]):
    return MADS_OFF
  return decode(bytes(sm[SERVICE]))


def read_last(sm) -> MadsStatus:
  """The last MADS status received, even if stale (for soundd's alarm when selfdrived stops)"""
  if not sm.seen[SERVICE]:
    return MADS_OFF
  return decode(bytes(sm[SERVICE]))


# for SubMaster(..., ignore_alive=, ignore_avg_freq=, ignore_valid=): the service is absent with Mads off, so it must
# never make a reader's all_checks() fail
IGNORE_CHECKS = [SERVICE]
