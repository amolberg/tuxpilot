# Proposals (safety gate)

Any change to panda safety (`opendbc/safety/**`), steering/accel limits, `carcontroller.py`, CAN TX,
or anything else that changes what openpilot sends to the car needs a proposal here **before** any code.
It also needs an explicit go. Read-only parsing (DBC RX signals, carstate) does not need a proposal.

File name: `NNNN-<short-name>.md`. Template:

```markdown
# NNNN: <title>
Status: DRAFT | APPROVED (date) | REJECTED
## What changes on the wire / in safety
## Why
## Limits and failure modes (what if the signal is wrong, stale, missing?)
## Tests (safety unit tests, replay)
## Rollback
```
