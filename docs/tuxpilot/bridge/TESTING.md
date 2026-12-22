# Car bridge: tests and mock on a clean PC

Everything here runs on any Linux PC (or WSL) with Python 3.12 and [`uv`](https://docs.astral.sh/uv/). No comma
device, no openpilot SCons build. These packages are **dev-only**: on the comma, `tuxbridged` uses only the stdlib
and what openpilot already ships.

## One-time setup

From the root of a checkout of `amolberg/tuxpilot` (branch `tuxpilot`):

```bash
git submodule update --init opendbc_repo   # the MG4 car port; or set OPENDBC_REPO=/path/to/an/opendbc checkout
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python \
  pytest pytest-mock "pycapnp==2.1.0" numpy zstandard pyyaml cryptography jsonschema setproctitle websockets
```

| Package | Why |
|---|---|
| `pytest` | test runner |
| `pytest-mock` | only for the rest of the `tuxpilot/` suite (M7 tests); the bridge tests don't need it |
| `pycapnp==2.1.0` | openpilot's cereal messages (same pin as openpilot) |
| `numpy`, `zstandard` | openpilot's log reader (route replay) and QR module |
| `pyyaml`, `setproctitle` | imported by openpilot modules the bridge code loads |
| `cryptography` | creating the self-signed TLS certificate (on the comma it comes with openpilot's `PyJWT[crypto]`) |
| `jsonschema` | validating every frame against `schema/v1.json` |
| `websockets` | an independent client for the end-to-end TLS tests. Without it, one test is skipped |

Versions last verified (2026-12-22): pytest 9.2.0, pytest-mock 3.17.0, pycapnp 2.1.0, numpy 2.5.5, zstandard
0.26.0, pyyaml 6.0.5, cryptography 51.0.1, jsonschema 4.26.0, setproctitle 1.3.8, websockets 17.4.

## Run the tests

Always from the repo root (the root and `opendbc_repo/` are found automatically from there):

```bash
.venv/bin/python -m pytest -q tuxpilot/bridge   # bridge only: 126 passed
.venv/bin/python -m pytest -q tuxpilot          # all TuxPilot tests: 299 passed, 2 skipped
```

If `opendbc_repo/` isn't checked out, prefix the command with `OPENDBC_REPO=/path/to/opendbc_repo`. With the code
run from somewhere other than the repo root, also set `PYTHONPATH=<repo root>:<opendbc checkout>`.

The schema-drift check on its own: `.venv/bin/python -m tuxpilot.bridge.schema --check` prints `up to date`.

## Start the mock server

```bash
.venv/bin/python -m tuxpilot.bridge.mock            # wss://127.0.0.1:8473/v1, synthetic "tour" scenario
```

It prints the URL, the certificate pin and a pairing payload/code. Options (`--scenario`, `--interactive`,
`--route`, `--speed`, `--host 0.0.0.0` for LAN testing) are in [MOCK.md](MOCK.md). The contract is in
[CONTRACT.md](CONTRACT.md).

These exact commands were verified in a fresh venv under `env -i` (no inherited environment): 126 bridge tests
passed, 299 + 2 skipped for the whole suite, and the mock started and printed a pairing.
