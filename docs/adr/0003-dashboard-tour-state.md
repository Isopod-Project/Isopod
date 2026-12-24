# Dashboard tours keep their state on the server, per install

The dashboard offers a first-time walkthrough and per-release "What's New" tours (#302). Each one should be offered once. Isopod has a single admin account that people often open from several browsers, so state kept in `localStorage` would offer the same tour again on every new browser. Tour state is kept on the server instead, in `.isopod_tours.json` under `SERVERS_DIR` (`backend/tours.py`): the tour ids already taken or skipped, and the last Isopod version the dashboard ran on.

The tours themselves live in the frontend (`frontend/src/lib/tours.ts`), since they point at the frontend's own `data-tour` anchors. The backend stores ids and a version and makes no decisions.

## Who gets which tour

- `last_version` is empty on a new install. The dashboard offers the walkthrough, and taking or skipping it saves the running version. New installs never see What's New tours for releases they never ran.
- An older `last_version` means an upgrade. The dashboard offers every unseen update tour whose version falls after it, up to the running version, as one combined tour. If there are none, it just saves the new version.
- Installs from before tours existed have an admin but no tour file. At startup, the backend writes `last_version: v0.5.0` for them, so they're treated as returning users and get What's New tours, not the welcome offer.

## Limits

- The state is per install, not per person. Everyone who logs in shares it, which matched the single admin account it was made for. Since #64 there can be more admins; other users get no tours.
- A release has to add its tour to `UPDATE_TOURS` under the version it ships as. A tour filed under a version that never ships appears with the next release above it.
- Deleting `.isopod_tours.json` on an install that has an admin makes it look like an upgrade from v0.5.0 at the next start.
