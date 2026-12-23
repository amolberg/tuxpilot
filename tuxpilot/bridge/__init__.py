"""TuxPilot car-screen bridge (`tuxbridged`): a versioned JSON/WebSocket feed of openpilot state, plus (v1.1) writes
of a small settings allowlist while the owner allows it.

Contract: docs/tuxpilot/bridge/CONTRACT.md. Design: docs/tuxpilot/CAR-BRIDGE.md.
The bridge only observes the car: it never publishes cereal messages and never touches CAN. It writes Params only
through store.py (its own pairing/token keys) and settings.py (the allowlisted settings, behind TuxBridgeWrites).
"""
