# TuxPilot

TuxPilot is a personal fork of [openpilot](https://github.com/commaai/openpilot) for one car: an
**MG4 EV (2022)** running on a **comma four**. The name and penguin are a nod to Linux and Tux. They
are a joke on the surface only. Underneath, TuxPilot stays as close to stock openpilot as possible.

## What TuxPilot is

- **Stock openpilot** (commaai release line) plus the **MG4 EV port** by Lukas Lötkolben.
- A small set of fork-specific additions, kept isolated so upstream syncs stay cheap:
  - `tuxpilot/` holds openpilot-side code (tools, services, UI glue).
  - `opendbc_repo/opendbc/car/mg/` holds car-port changes (in the `amolberg/opendbc` `tuxpilot` branch).
  - `docs/tuxpilot/` holds all docs, specs, proposals and the progress ledger.
- Selected features cherry-picked from upstream and from sunnypilot (MIT), one feature per commit,
  attribution kept.

## What TuxPilot is not

- It is not a general-purpose openpilot distribution and makes no claims of support for other cars.
- It makes no change to what openpilot sends to the car (panda safety, steering/accel limits, CAN TX)
  without a written proposal in [`proposals/`](proposals/) that has been explicitly approved.

## Branches

| Repo | Branch | Purpose |
|---|---|---|
| `amolberg/tuxpilot` | `tuxpilot` | Development branch. All TuxPilot work lands here. |
| `amolberg/tuxpilot` | `mg-4-custom` | What the car runs. Promoted from `tuxpilot` only after a manual OK. Never pushed to by development. |
| `amolberg/opendbc` | `tuxpilot` | Car port (submodule `opendbc_repo`). Same rules. |
| `amolberg/opendbc` | `mg-4-custom` | Car port as running in the car. |

## Docs index

- [ROADMAP.md](ROADMAP.md): phased plan
- [PROGRESS.md](PROGRESS.md): milestone ledger, open questions, items blocked on car data
- [PATCHES.md](PATCHES.md): every edit to an upstream file, and how to re-apply it after a rebase
- [UPSTREAM-SYNC.md](UPSTREAM-SYNC.md): how to pull upstream, Lukas's MG4 branches and sunnypilot features
- [SIGNALS.md](SIGNALS.md): MG4 CAN signal inventory and gap list *(M1)*
- [DRIVE-CAPTURE.md](DRIVE-CAPTURE.md): what to note on a drive so signals can be decoded *(M1)*
- [SUNNYPILOT-MENU.md](SUNNYPILOT-MENU.md): sunnypilot features worth taking *(M3)*
- [CAR-BRIDGE.md](CAR-BRIDGE.md): design for the head-unit app bridge *(M4)*
- [BRANDING.md](BRANDING.md): where the TuxPilot name and mascot may appear *(M5)*
- [`tasks/`](tasks/): specs handed to worker threads
- [`proposals/`](proposals/): safety-relevant change proposals (need explicit approval)

## Credits

- **openpilot** and **opendbc** by [comma.ai](https://comma.ai), MIT license.
- **MG4 EV port** (DBC, car state, radar, lateral, longitudinal, panda safety) by
  [Lukas Lötkolben](https://github.com/lukasloetkolben) (`lukasloetkolben/openpilot` `mg-4`,
  `lukasloetkolben/opendbc` `mg4-ev-*`).
- **sunnypilot** by the [sunnypilot](https://github.com/sunnypilot/sunnypilot) contributors, MIT
  license. Any code taken from sunnypilot keeps its copyright header, and its commit links the source.
- Tux the penguin was created by Larry Ewing with The GIMP. Any TuxPilot mascot will be an original
  drawing inspired by it, not the original artwork.

TuxPilot is distributed under the same MIT license as openpilot (see [`/LICENSE`](../../LICENSE)).
Like openpilot, it is alpha-quality driver-assistance software: the driver stays responsible at all times.
