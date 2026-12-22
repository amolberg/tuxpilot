"""RFC 6455 framing and the upgrade handshake (tuxpilot/bridge/ws.py), without sockets."""
import asyncio
import struct

import pytest

from tuxpilot.bridge.tests.helpers import run
from tuxpilot.bridge.ws import (OP_BINARY, OP_CLOSE, OP_CONT, OP_PING, OP_PONG, OP_TEXT, ConnectionClosed,
                                HandshakeError, WebSocket, accept_key, close_payload, encode_frame,
                                parse_upgrade_request, read_frame)

MASK = b"\x37\xfa\x21\x3d"
MAX = 1024


class FakeWriter:
  def __init__(self):
    self.data = bytearray()
    self.closed = False

  def write(self, b):
    self.data += b

  def is_closing(self):
    return self.closed

  def close(self):
    self.closed = True

  async def wait_closed(self):
    pass

  async def drain(self):
    pass

  @property
  def transport(self):
    return None

  def frames(self):
    out, buf = [], bytes(self.data)
    while buf:
      b0, b1 = buf[0], buf[1]
      n, off = b1 & 0x7F, 2
      if n == 126:
        n, off = struct.unpack("!H", buf[2:4])[0], 4
      elif n == 127:
        n, off = struct.unpack("!Q", buf[2:10])[0], 10
      assert not b1 & 0x80, "server frames must not be masked"
      out.append((b0 & 0x0F, buf[off:off + n]))
      buf = buf[off + n:]
    return out


def frame(op, payload=b"", fin=True, masked=True, rsv=0):
  return encode_frame(op, payload, fin=fin, mask=MASK if masked else None, rsv=rsv)


async def _ws(data: bytes, eof=True):
  reader = asyncio.StreamReader()
  reader.feed_data(data)
  if eof:
    reader.feed_eof()
  writer = FakeWriter()
  return WebSocket(reader, writer, MAX), writer


def recv_all(data: bytes):
  """Messages received until the connection ends -> (messages, close code, frames the server wrote)."""
  async def main():
    ws, writer = await _ws(data)
    msgs = []
    try:
      while True:
        msgs.append(await ws.recv())
    except ConnectionClosed as e:
      return msgs, e.code, writer.frames()
  return run(main())


def test_masked_text():
  msgs, code, _ = recv_all(frame(OP_TEXT, "héllo".encode()) + frame(OP_CLOSE, close_payload(1000)))
  assert msgs == ["héllo"] and code == 1000


def test_16_bit_length():
  big = b"x" * 300
  msgs, _, _ = recv_all(frame(OP_TEXT, big))
  assert msgs == ["x" * 300]


def test_fragmented_message_with_ping_in_between():
  data = (frame(OP_TEXT, b"ab", fin=False) + frame(OP_PING, b"p1") + frame(OP_CONT, b"cd", fin=False) +
          frame(OP_CONT, b"ef") + frame(OP_CLOSE, close_payload(1000, "bye")))
  msgs, code, written = recv_all(data)
  assert msgs == ["abcdef"] and code == 1000
  assert (OP_PONG, b"p1") in written                       # ping answered with the same payload
  assert written[-1][0] == OP_CLOSE and written[-1][1][:2] == b"\x03\xe8"  # close echoed


@pytest.mark.parametrize("data,code", [
  (frame(OP_TEXT, b"hi", masked=False), 1002),                              # unmasked client frame
  (frame(OP_TEXT, b"hi", rsv=4), 1002),                                     # RSV1 without extension
  (frame(0x3, b"hi"), 1002),                                                # reserved opcode
  (frame(OP_PING, b"x", fin=False), 1002),                                  # fragmented control frame
  (frame(OP_PING, b"x" * 126), 1002),                                       # control frame > 125 bytes
  (frame(OP_CONT, b"x"), 1002),                                             # continuation without a message
  (frame(OP_TEXT, b"a", fin=False) + frame(OP_TEXT, b"b"), 1002),          # new message inside a fragmented one
  (frame(OP_TEXT, b"x" * (MAX + 1)), 1009),                                 # oversized frame
  (frame(OP_TEXT, b"x" * 600, fin=False) + frame(OP_CONT, b"x" * 600), 1009),  # oversized after reassembly
  (frame(OP_TEXT, b"\xff\xfe"), 1007),                                      # invalid UTF-8
  (frame(OP_TEXT, b"\xe2\x82", fin=False) + frame(OP_CONT, b"\x28"), 1007),  # invalid UTF-8 across fragments
  (frame(OP_BINARY, b"\x00\x01"), 1003),                                    # binary not supported
  (frame(OP_CLOSE, b"\x03"), 1002),                                         # 1-byte close payload
  (frame(OP_CLOSE, struct.pack("!H", 1005)), 1002),                         # reserved close code on the wire
  (frame(OP_CLOSE, struct.pack("!H", 1000) + b"\xff"), 1007),               # invalid UTF-8 close reason
  (bytes([0x81, 0xFF]) + struct.pack("!Q", 1 << 63) + MASK, 1002),         # 64-bit length with the high bit set
])
def test_protocol_errors_close_with_code(data, code):
  msgs, got, written = recv_all(data)
  assert msgs == []
  assert got == code
  assert written[-1][0] == OP_CLOSE and struct.unpack("!H", written[-1][1][:2])[0] == code


def test_close_without_code_and_eof():
  _, code, _ = recv_all(frame(OP_CLOSE))
  assert code is None
  _, code, _ = recv_all(frame(OP_TEXT, b"x")[:3])  # truncated -> connection lost
  assert code == 1006


def test_pong_counted_not_returned():
  async def main():
    ws, _ = await _ws(frame(OP_PONG, b"") + frame(OP_TEXT, b"x"))
    assert await ws.recv() == "x"
    assert ws.pongs == 1
  run(main())


def test_server_frames_unmasked_and_roundtrip():
  async def main():
    reader = asyncio.StreamReader()
    reader.feed_data(encode_frame(OP_TEXT, b"x" * 70000))
    reader.feed_eof()
    fin, op, payload = await read_frame(reader, 1 << 20, require_mask=False)
    assert fin and op == OP_TEXT and len(payload) == 70000
  run(main())


# ---------------------------------------------------------------- handshake

def req(path="/v1", version="13", key="dGhlIHNhbXBsZSBub25jZQ==", proto="tuxpilot.bridge.v1", method="GET",
        upgrade="websocket", connection="keep-alive, Upgrade"):
  lines = [f"{method} {path} HTTP/1.1", "Host: x", f"Upgrade: {upgrade}", f"Connection: {connection}",
           f"Sec-WebSocket-Key: {key}", f"Sec-WebSocket-Version: {version}"]
  if proto:
    lines.append(f"Sec-WebSocket-Protocol: chat, {proto}")
  return "\r\n".join(lines).encode()


def test_accept_key_rfc_example():
  assert accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


def test_handshake_ok_and_subprotocol():
  assert parse_upgrade_request(req(), "/v1", "tuxpilot.bridge.v1") == ("s3pPLMBiTxaQ9kYGzzhZRbK+xOo=",
                                                                       "tuxpilot.bridge.v1")
  assert parse_upgrade_request(req(proto=None), "/v1", "tuxpilot.bridge.v1")[1] is None
  assert parse_upgrade_request(req(path="/v1?x=1"), "/v1", "p")[0]


@pytest.mark.parametrize("kw,status", [
  ({"path": "/v2"}, 404), ({"method": "POST"}, 405), ({"version": "8"}, 426), ({"key": "short"}, 400),
  ({"key": "dG9vIHNob3J0"}, 400), ({"upgrade": "h2c"}, 426), ({"connection": "close"}, 426),
])
def test_handshake_rejects(kw, status):
  with pytest.raises(HandshakeError) as e:
    parse_upgrade_request(req(**kw), "/v1", "tuxpilot.bridge.v1")
  assert e.value.status == status
