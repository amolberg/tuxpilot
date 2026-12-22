"""Code <-> schema <-> contract drift: the committed schema and the generated CONTRACT.md blocks must equal what
the code generates now, and every JSON example in CONTRACT.md must be a valid frame."""
import json
import re

import jsonschema

from tuxpilot.bridge.tests.helpers import SCHEMA, validate_client, validate_server
from tuxpilot.bridge import protocol as P
from tuxpilot.bridge import schema as S
from tuxpilot.bridge.topics import TOPICS

FIX = "regenerate with: python -m tuxpilot.bridge.schema --write (and commit)"


def test_schema_is_valid_draft_2020_12():
  jsonschema.Draft202012Validator.check_schema(SCHEMA)
  assert SCHEMA["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_committed_schema_matches_code():
  with open(S.SCHEMA_PATH) as f:
    assert f.read() == S.schema_text(), f"docs/tuxpilot/bridge/schema/v1.json is out of date; {FIX}"


def test_contract_generated_blocks_match_code():
  with open(S.CONTRACT_PATH) as f:
    text = f.read()
  assert text == S.contract_text(text), f"CONTRACT.md topic/error tables are out of date; {FIX}"


def _contract_examples():
  with open(S.CONTRACT_PATH) as f:
    text = f.read()
  return [json.loads(b) for b in re.findall(r"```json\n(.*?)```", text, re.S)]


def test_every_contract_example_is_a_valid_frame():
  examples = _contract_examples()
  assert len(examples) >= 20
  client_types = {"hello", "pair", "sub", "unsub", "params.get", "params.list", "params.set", "ping"}
  seen = set()
  for ex in examples:
    (validate_client if ex["t"] in client_types else validate_server)(ex)
    seen.add(ex["t"] if ex["t"] != "state" else f"state.{ex['topic']}")
  assert client_types <= seen
  assert {"welcome", "paired", "subscribed", "result", "error", "pong", "state.context", "state.drive"} <= seen


def test_welcome_example_matches_code():
  w = next(e for e in _contract_examples() if e["t"] == "welcome")
  assert w["limits"] == P.LIMITS
  assert w["topics"] == {n: {"default_hz": t.default_hz, "max_hz": t.max_hz} for n, t in TOPICS.items()}
  assert w["features"] == list(P.FEATURES)


def test_contract_states_the_limits():
  with open(S.CONTRACT_PATH) as f:
    text = f.read()
  for needle in (f"wss://<host>:{P.PORT}{P.PATH}", "64 KiB", "**2 minutes**", "10 per second", "after 10 min",
                 "15 s", "older than 2 s"):
    assert needle in text, needle
  for key in P.PARAMS_ALLOWLIST:
    assert f"`{key}`" in text
