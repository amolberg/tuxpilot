"""Which address the bridge binds to. Never 0.0.0.0 / :: (that would include LTE).

The setting (param `TuxBridgeInterface`, default `wlan0`) is either an interface name or an IPv4 literal:
- interface name: its current IPv4 address (stdlib ioctl SIOCGIFADDR). On the comma four `wlan0` carries the
  hotspot address 192.168.43.1 when tethering is on (network option A), or the address the head unit's hotspot
  gave it (option B). The modem (LTE) is a different interface, so it is never reachable over LTE.
- IPv4 literal: used as is (must be assigned to a local interface, or bind fails).
No address (Wi-Fi off) -> None: bridged waits and re-checks every few seconds, and rebinds when it changes.
"""
from __future__ import annotations

import fcntl
import ipaddress
import socket
import struct

SIOCGIFADDR = 0x8915
DEFAULT_SETTING = "wlan0"
HOTSPOT_IP = "192.168.43.1"  # openpilot.system.ui.lib.wifi_manager.TETHERING_IP_ADDRESS


class BindRefused(ValueError):
  pass


def iface_ipv4(name: str) -> str | None:
  if not name or len(name) > 15:
    return None
  with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
    try:
      res = fcntl.ioctl(s.fileno(), SIOCGIFADDR, struct.pack("256s", name.encode()))
    except OSError:
      return None
  return socket.inet_ntoa(res[20:24])


def check_bind_address(addr: str, allow_loopback: bool = True) -> str:
  ip = ipaddress.ip_address(addr)
  if ip.is_unspecified:
    raise BindRefused(f"refusing to bind {addr}: it would listen on every interface, including LTE")
  if ip.is_loopback and not allow_loopback:
    raise BindRefused(f"refusing to bind {addr} on the device")
  return str(ip)


def resolve_bind_address(setting: str | None, on_device: bool) -> str | None:
  setting = (setting or DEFAULT_SETTING).strip()
  try:
    ipaddress.ip_address(setting)
    is_literal = True
  except ValueError:
    is_literal = False
  addr = setting if is_literal else iface_ipv4(setting)
  if addr is None:
    return None
  return check_bind_address(addr, allow_loopback=not on_device)
