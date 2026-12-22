"""TuxPilot car-screen bridge (`tuxbridged`): a read-only, versioned JSON/WebSocket feed of openpilot state.

Contract: docs/tuxpilot/bridge/CONTRACT.md. Design: docs/tuxpilot/CAR-BRIDGE.md.
The bridge only observes: it never publishes cereal messages, never touches CAN, and writes no Params except its
own pairing/token keys (see store.py).
"""
