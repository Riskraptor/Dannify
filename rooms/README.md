# Rooms relay

The relay Dannify's listening rooms go through, run on Render as the
service `dannify-rooms` (root directory `rooms`, start command
`python server.py`).

    python -m pytest rooms/test_server.py

With `ROOMS_STATS_TOKEN` set, the relay also answers `GET /stats` (with
`Authorization: Bearer <token>`) with counts only: rooms, people, people
away. Never a code, a name or anything said. Unset, that path is a plain
health check.

The owner's control site is in [control](../control/README.md).
