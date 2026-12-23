#!/usr/bin/env python3
"""Generate the JSON Schema (draft 2020-12) of every v1 message, and the topic tables of CONTRACT.md, from
topics.py + protocol.py.

  python -m tuxpilot.bridge.schema --write    # regenerate docs/tuxpilot/bridge/schema/v1.json + CONTRACT.md tables
                                              (topics, params allowlist, errors)
  python -m tuxpilot.bridge.schema --check    # exit 1 if either is out of date (tests/test_schema.py does this too)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from tuxpilot.bridge import protocol as P
from tuxpilot.bridge.topics import TOPICS, Field

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCHEMA_PATH = os.path.join(REPO, "docs", "tuxpilot", "bridge", "schema", "v1.json")
CONTRACT_PATH = os.path.join(REPO, "docs", "tuxpilot", "bridge", "CONTRACT.md")
TABLES_BEGIN = "<!-- generated:topics:begin (python -m tuxpilot.bridge.schema --write) -->"
TABLES_END = "<!-- generated:topics:end -->"
ERRORS_BEGIN = "<!-- generated:errors:begin -->"
ERRORS_END = "<!-- generated:errors:end -->"
PARAMS_BEGIN = "<!-- generated:params:begin -->"
PARAMS_END = "<!-- generated:params:end -->"

ID = {"type": ["integer", "string"], "maxLength": 64, "description": "Optional request id, echoed in the reply"}
STR = {"type": "string"}


def _desc(f: Field) -> str:
  parts = [f.desc] if f.desc else []
  if f.unit:
    parts.append(f"[{f.unit}]")
  if f.source:
    parts.append(f"(source: {f.source})")
  return " ".join(parts)


def field_schema(f: Field) -> dict:
  if f.type == "bool":
    s: dict = {"type": "boolean"}
  elif f.type in ("number", "integer", "string"):
    s = {"type": f.type}
    if f.minimum is not None:
      s["minimum"] = f.minimum
    if f.maximum is not None:
      s["maximum"] = f.maximum
  elif f.type == "enum":
    s = {"enum": list(f.enum)}
  elif f.type == "point":
    s = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
  elif f.type == "object":
    s = obj({c.name: field_schema(c) for c in f.fields}, [c.name for c in f.fields if not c.optional])
  elif f.type == "array":
    assert f.items is not None
    s = {"type": "array", "items": field_schema(f.items)}
  else:
    raise ValueError(f"unknown field type {f.type}")
  if f.nullable:
    if "enum" in s:
      s["enum"] = s["enum"] + [None]
    else:
      s["type"] = [s["type"], "null"]
  d = _desc(f)
  if d:
    s = {"description": d, **s}
  return s


def obj(props: dict, required: list[str] | None = None, extra: bool = False) -> dict:
  return {"type": "object", "properties": props, "required": list(props) if required is None else required,
          "additionalProperties": extra}


def msg(t: str, props: dict, required: list[str], desc: str) -> dict:
  props = {"t": {"const": t}, "v": {"const": P.PROTOCOL_VERSION}, **props}
  return {"description": desc, **obj(props, ["t", "v"] + required)}


def topic_data_schema(name: str) -> dict:
  t = TOPICS[name]
  return {"description": t.desc, **obj({f.name: field_schema(f) for f in t.fields},
                                       [f.name for f in t.fields if not f.optional])}


def build_schema() -> dict:
  topic_names = list(TOPICS)
  allow = list(P.PARAMS_ALLOWLIST)
  hz = {"type": ["number", "null"], "minimum": 0}
  client = {
    "hello": msg("hello", {"token": {"type": "string", "minLength": 1, "maxLength": 256}, "app": STR, "app_version": STR,
                           "id": ID}, ["token"], "Authenticate with a device token. MUST be the first frame (or after `paired`)."),
    "pair": msg("pair", {"secret": {"type": "string", "minLength": 1, "maxLength": 128},
                         "code": {"type": "string", "pattern": "^[0-9]{6}$"},
                         "label": {"type": "string", "maxLength": P.LABEL_MAX_LEN}, "app": STR, "app_version": STR,
                         "id": ID}, [],
                ("Exchange the one-time pairing secret (QR) or 6-digit code for a device token. Exactly one of " +
                "`secret` / `code`.")),
    "sub": msg("sub", {"topics": {"type": "object", "minProperties": 1, "propertyNames": {"enum": topic_names},
                                  "additionalProperties": hz}, "id": ID}, ["topics"],
               "Subscribe/update rates: {topic: Hz}. 0 = on change, null = the topic's default rate."),
    "unsub": msg("unsub", {"topics": {"type": "array", "items": {"enum": topic_names}}, "id": ID}, ["topics"],
                 "Unsubscribe."),
    "params.get": msg("params.get", {"keys": {"type": "array", "minItems": 1, "maxItems": 32, "items": {"enum": allow}},
                                     "id": ID}, ["keys"], "Read allowlisted params."),
    "params.list": msg("params.list", {"id": ID}, [], "The allowlist with current values and writability."),
    "params.set": msg("params.set", {"key": {"enum": allow}, "value": {"type": ["boolean", "integer"]}, "id": ID},
                      ["key", "value"],
                      ("v1.1: write one allowlisted param (only if `welcome.features` has `params.write`). Answered " +
                       "with `result` {key, value read back} or an error. A v1.0 server always answers `not_supported`.")),
    "ping": msg("ping", {"id": ID}, [], "Liveness; send every 5 s. Answered with `pong`."),
  }
  client["pair"]["oneOf"] = [{"required": ["secret"]}, {"required": ["code"]}]

  state_variants = [obj({"t": {"const": "state"}, "v": {"const": P.PROTOCOL_VERSION}, "topic": {"const": n},
                         "seq": {"type": "integer", "minimum": 1}, "mono_ms": {"type": "integer"},
                         "age_ms": {"type": "integer", "minimum": 0}, "stale": {"type": "boolean"},
                         "data": {"$ref": f"#/$defs/topic.{n}"}}) for n in topic_names]
  param_value = {"type": ["boolean", "integer", "null"]}
  server = {
    "welcome": msg("welcome", {
      "server": {"const": P.SERVER_NAME}, "server_version": STR, "protocol": {"const": P.PROTOCOL},
      "features": {"type": "array", "items": {"enum": ["state", "params.read", "params.write"]}},
      "device": obj({"onroad": {"type": ["boolean", "null"]}, "op_version": STR, "branch": STR,
                     "mock": {"type": "boolean"}}),
      "limits": obj({k: {"type": "number"} for k in P.LIMITS}),
      "topics": obj({n: obj({"default_hz": {"type": "number", "minimum": 0}, "max_hz": {"type": "number"}})
                     for n in topic_names}),
      "session": obj({"token_id": STR, "label": STR}),
      "mono_ms": {"type": "integer"},
    }, ["server", "server_version", "protocol", "features", "device", "limits", "topics", "session", "mono_ms"],
      "First frame after a successful hello."),
    "paired": msg("paired", {"token": {"type": "string", "minLength": 43, "maxLength": 43}, "token_id": STR,
                             "label": STR}, ["token", "token_id", "label"],
                  "Pairing succeeded. Store `token` securely; send `hello` with it (same or new connection)."),
    "subscribed": msg("subscribed", {"id": ID, "topics": {"type": "object", "propertyNames": {"enum": topic_names},
                                                          "additionalProperties": {"type": "number", "minimum": 0}}},
                      ["topics"], "Reply to sub/unsub: every current subscription with its effective rate (0 = on change)."),
    "state": {"description": "A topic value. `data` per topic: $defs/topic.<name>.", "oneOf": state_variants},
    "result": msg("result", {"id": ID, "ok": {"const": True}, "data": {"oneOf": [
      {"type": "object", "propertyNames": {"enum": allow}, "additionalProperties": param_value},
      obj({"params": {"type": "array", "items": obj({
        "key": {"enum": allow}, "type": {"enum": ["bool", "int"]}, "when": {"enum": ["live", "offroad"]},
        "label": STR, "value": param_value,
        "writable": {"type": "boolean", "description": "Can be written right now (v1.0: always false)"},
        "reason": {"enum": list(P.REASONS), "description": "v1.1, only when writable is false: why"},
        "min": {"type": "integer"}, "max": {"type": "integer"},
        "unit": {"enum": list(P.UNITS), "description": "v1.1: min, s, or speed (km/h when IsMetric, else mph)"}},
        ["key", "type", "when", "label", "value", "writable"])}}),
      obj({"key": {"enum": allow}, "value": {"type": ["boolean", "integer"],
                                              "description": "Read back from Params after the write"}}),
    ]}}, ["ok", "data"], ("Successful reply to params.get ({key: value}), params.list ({params: [...]}) or " +
                          "params.set ({key, value}).")),
    "error": msg("error", {"id": ID, "code": {"enum": list(P.ERRORS)}, "msg": STR,
                           "retry_after_ms": {"type": "integer", "minimum": 0},
                           "supported": {"type": "array", "items": {"type": "integer"}},
                           "topics": {"type": "array", "items": STR}, "keys": {"type": "array", "items": STR}},
                 ["code", "msg"], "Error; see the error code table. Some are followed by a close."),
    "pong": msg("pong", {"id": ID, "mono_ms": {"type": "integer"}}, ["mono_ms"],
                "Reply to ping, with the server's monotonic clock (ms) for staleness math."),
  }
  defs: dict = {}
  for k, v in client.items():
    defs[f"client.{k}"] = v
  for k, v in server.items():
    defs[f"server.{k}"] = v
  for n in topic_names:
    defs[f"topic.{n}"] = topic_data_schema(n)
  defs["client"] = {"oneOf": [{"$ref": f"#/$defs/client.{k}"} for k in client]}
  defs["server"] = {"oneOf": [{"$ref": f"#/$defs/server.{k}"} for k in server]}
  return {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:tuxpilot:bridge:v1",
    "title": P.PROTOCOL,
    "description": ("Every frame of the TuxPilot car bridge protocol v1 (JSON text frames over WebSocket). " +
                   "Generated by `python -m tuxpilot.bridge.schema --write` from tuxpilot/bridge/topics.py and " +
                   "protocol.py; do not edit by hand. Validate client frames against #/$defs/client and server " +
                   "frames against #/$defs/server. Receivers MUST ignore unknown fields and treat unknown enum " +
                   "values as 'unknown'; this schema is strict so that tests catch drift."),
    "oneOf": [{"$ref": "#/$defs/client"}, {"$ref": "#/$defs/server"}],
    "$defs": defs,
  }


def schema_text() -> str:
  return json.dumps(build_schema(), indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- CONTRACT.md tables

def _type_str(f: Field) -> str:
  if f.type == "enum":
    s = " \\| ".join(f"`{v}`" for v in f.enum)
  elif f.type == "point":
    s = "[x, y]"
  elif f.type == "array":
    assert f.items is not None
    s = f"array of {_type_str(f.items)}"
  else:
    s = f.type
  return s + (" \\| null" if f.nullable else "") + (" (optional)" if f.optional else "")


def _rows(fields, prefix: str = "") -> list[str]:
  rows = []
  for f in fields:
    rng = f.range or (f"{f.minimum:g}..{f.maximum:g}" if f.minimum is not None and f.maximum is not None else
                      f">= {f.minimum:g}" if f.minimum is not None else "")
    src = f.source.replace("|", "\\|")
    rows.append(f"| `{prefix}{f.name}` | {_type_str(f)} | {f.unit} | {rng} | {src} | {f.desc} |")
    if f.type == "object":
      rows += _rows(f.fields, f"{prefix}{f.name}.")
    elif f.type == "array" and f.items is not None and f.items.type == "object":
      rows += _rows(f.items.fields, f"{prefix}{f.name}[].")
  return rows


def topic_tables() -> str:
  out = ["| Topic | Default Hz | Max Hz | Stale after | Sources |", "|---|---|---|---|---|"]
  for n, t in TOPICS.items():
    dflt = "0 (on change)" if t.default_hz == 0 else f"{t.default_hz:g}"
    out.append(f"| `{n}` | {dflt} | {t.max_hz:g} | {f'{t.stale_ms} ms' if t.stale_ms else '-'} | " +
               f"{', '.join(f'`{s}`' for s in t.services) or 'derived'} |")
  for n, t in TOPICS.items():
    out += ["", f"#### `{n}`", "", t.desc + ".", "",
            "| Field | Type | Unit | Range | Source | Description |", "|---|---|---|---|---|---|"]
    out += _rows(t.fields)
  return "\n".join(out)


def error_table() -> str:
  out = ["| Code | Then closes with | Meaning |", "|---|---|---|"]
  for e in P.ERRORS.values():
    out.append(f"| `{e.code}` | {e.close or '- (connection stays open)'} | {e.desc} |")
  out += ["", "| Close code | Meaning |", "|---|---|"]
  out += [f"| {c} | {m} |" for c, m in P.CLOSE_CODES.items()]
  return "\n".join(out)


def params_table() -> str:
  units = {"min": "min", "s": "s", "speed": "speed (km/h when `IsMetric`, else mph)"}
  out = ["| Key | Type / range | Unit | `when` | Locked by | Label |", "|---|---|---|---|---|---|"]
  for key, p in P.PARAMS_ALLOWLIST.items():
    rng = f"{p.type} {p.minimum}..{p.maximum}" if p.minimum is not None else p.type
    lock = "always (read-only)" if p.read_only else (f"`{p.lock_key}`" if p.lock_key else "")
    out.append(f"| `{key}` | {rng} | {units.get(p.unit or '', '')} | {p.when} | {lock} | {p.label} |")
  return "\n".join(out)


def _replace_block(text: str, begin: str, end: str, body: str) -> str:
  i, j = text.index(begin), text.index(end)
  return text[:i + len(begin)] + "\n" + body + "\n" + text[j:]


def contract_text(current: str) -> str:
  current = _replace_block(current, TABLES_BEGIN, TABLES_END, topic_tables())
  current = _replace_block(current, PARAMS_BEGIN, PARAMS_END, params_table())
  return _replace_block(current, ERRORS_BEGIN, ERRORS_END, error_table())


def main(argv=None) -> int:
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  g = p.add_mutually_exclusive_group(required=True)
  g.add_argument("--write", action="store_true")
  g.add_argument("--check", action="store_true")
  args = p.parse_args(argv)
  with open(CONTRACT_PATH) as f:
    contract = f.read()
  want_schema, want_contract = schema_text(), contract_text(contract)
  if args.write:
    os.makedirs(os.path.dirname(SCHEMA_PATH), exist_ok=True)
    with open(SCHEMA_PATH, "w") as f:
      f.write(want_schema)
    with open(CONTRACT_PATH, "w") as f:
      f.write(want_contract)
    print(f"wrote {SCHEMA_PATH} and the generated blocks of {CONTRACT_PATH}")
    return 0
  ok = True
  try:
    with open(SCHEMA_PATH) as f:
      ok &= f.read() == want_schema
  except FileNotFoundError:
    ok = False
  ok &= contract == want_contract
  print("up to date" if ok else "OUT OF DATE: run python -m tuxpilot.bridge.schema --write")
  return 0 if ok else 1


if __name__ == "__main__":
  sys.exit(main())
