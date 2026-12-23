# TuxPilot roadmap

Each phase ends with a review. Nothing reaches the car (`mg-4-custom`) until it has been reviewed and
the owner has OK'd it. Items marked 🔒 touch what openpilot sends to the car. They need a written
proposal in [`proposals/`](proposals/) and an explicit go before any code is written.

## Phase 1: foundation, signals, designs (current)

| # | Milestone | Output |
|---|---|---|
| M0 | Foundation | `docs/tuxpilot/` skeleton, upstream remotes, README header, sync process |
| M1 | MG4 signal inventory + RE toolkit | [SIGNALS.md](SIGNALS.md), `tuxpilot/tools/`, [DRIVE-CAPTURE.md](DRIVE-CAPTURE.md) |
| M2 | Blind-spot detection (data-gated) | carstate/DBC scaffold + tests. It stays disabled until confirmed on a drive log |
| M3 | sunnypilot feature menu | [SUNNYPILOT-MENU.md](SUNNYPILOT-MENU.md), including a detailed MADS analysis |
| M4 | Car-screen bridge design | [CAR-BRIDGE.md](CAR-BRIDGE.md) |
| M5 | Branding plan | [BRANDING.md](BRANDING.md) |

## Phase 2: data and full MG4 support (read-only signals first)

- Record a drive following [DRIVE-CAPTURE.md](DRIVE-CAPTURE.md) and run the RE toolkit on it.
- **Blind spot**: confirm the BSD/LCA signal, enable `leftBlindspot`/`rightBlindspot`, and verify that
  lane-change assist waits for a clear blind spot. Highest priority.
- Fill more `CarState` fields from the gap list in SIGNALS.md: doors/seatbelts detail, gear,
  turn signals and hazards, wipers, lights, brake lights, EPB, cruise/ACC detail, TPMS, SOC/battery.
  All are RX-only parsing with tests.
- Decide whether to sync onto Lukas's newer dated branch (`mg4-ev-20261203` and later). That branch
  restructures the DBC and safety files.

## Phase 3: features (owner picks from the menu)

- 🔒 **MADS** (Modular Assistive Driving System, from sunnypilot): lateral control independent of
  ACC engagement. Needs a panda safety hook for MG4 and a proposal.
- Other sunnypilot features chosen from [SUNNYPILOT-MENU.md](SUNNYPILOT-MENU.md), one feature per
  commit, attribution kept.
- **TuxPilot branding**: name, mascot and settings header. No change to the AGNOS boot splash.
- **TuxPilot sound pack**: alternative alert sounds with the same timing and urgency semantics as stock.
  Safety-critical alerts must stay clearly recognizable.

## Phase 4: car-screen integration

- **Comma bridge service** on the device: a versioned, authenticated, rate-limited JSON/WebSocket
  contract. It started read-only (live state, M10); v1.1 adds the allowlisted settings write path ("allow changes"
  on the comma, off by default) and a car-screen pairing page in the comma's settings.
- **MG Utility "Comma" plugin** (Android head unit, Kotlin/Compose, plugin system): mirrors openpilot
  live on the 1920x720 car screen and edits allowlisted settings.

## Phase 5: Kernel Panic mode

- Meme voice personality using the head-unit microphone and speaker.
- **Talk-only**: it never controls driving and never changes settings that affect driving.
- **Silent during alerts**: it must never talk over or mask an openpilot alert, and it yields to any
  active alert or warning state.
- It gets its context from the bridge's `context` feed (see CAR-BRIDGE.md). It never uses the settings writes.

## Principles

1. Stay close to upstream. Isolate fork code, and list every upstream edit in [PATCHES.md](PATCHES.md).
2. Read before write: decoding car signals is safe. Sending to the car goes through the proposal gate.
3. Every change has tests, or a written reason why it can't.
4. Nothing reaches the car without review and an OK.
