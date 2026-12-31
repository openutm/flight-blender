# Ground control station connector

[Digital Airspace Connector](https://github.com/openutm/utm-adapter) (`utm-adapter`) is a separate OpenUTM desktop application. It receives telemetry forwarded by a ground control station (GCS), records sessions locally, and exchanges data with Flight Blender over HTTP.

Adapter statements on this page come from its public documentation at commit [`47e4fbf`](https://github.com/openutm/utm-adapter/tree/47e4fbf426cb3af1231075cf861bfc1ad618fe96), which describes version 0.2.1. Later adapter revisions may differ.

## Project boundary

| Flight Blender (this repository) | Digital Airspace Connector (`utm-adapter`) |
| --- | --- |
| Declarations, geofences, live telemetry ingestion and the session archive API | Desktop application, GCS integrations, local records and exports |
| Server database and migrations | Local SQLite database and upload queue |
| Bearer token validation, scopes and archive ownership | Storage of client credentials in the operating system's credential store |

The connector has its own source, packages and releases; none of them ship with Flight Blender. It does not create declarations: planning and declaration creation stay in Flight Spotlight / Flight Blender. Aircraft control stays with the GCS.

Aerobridge fleet integration and its Trusted Flight workflows are optional connector features. They are not provided by Flight Blender.

## Flight Blender interfaces

| Purpose | Endpoint | Scope |
| --- | --- | --- |
| Read declarations | `GET /flight_declaration_ops/flight_declaration` | `flightblender.read` |
| Read geofences | `GET /geo_fence_ops/geo_fence` | `flightblender.read` |
| Send live telemetry | `PUT /flight_stream/set_telemetry` | `flightblender.write` |
| Upload a session archive | `PUT /adapter_ops/sessions/{UUID}` | `flightblender.write` |
| Read a session archive | `GET /adapter_ops/sessions/{UUID}` | `flightblender.read` |

The archive endpoints require the `a218_session_records` database migration.

## Authentication

- Flight Blender validates bearer tokens and scopes. HTTPS is required outside local development.
- An archive belongs to the token's issuer and subject (`iss`, `sub`). Another identity gets 404 when reading it and 403 when writing to it, so renewed credentials must keep the same issuer and subject.
- Flight Blender checks that the referenced declaration exists, but not that the caller owns it. Account for this when granting access.
- Pilot details in an archive are recorded data, not an authenticated identity.

## Data lifecycle

1. **Local record.** The connector stores each session, its assignment and its samples in SQLite. Recording does not depend on live delivery.
2. **Live telemetry.** Only fresh positions are sent. Acceptance by the live endpoint does not confirm durable historical storage.
3. **Archive upload.** Samples are uploaded separately, in batches of up to 200. Pending batches survive a connector restart, and identical retries do not create duplicates.
4. **Completion.** The archive is complete once the session is closed and every sequence up to its final count is stored. The receipt then reports `archive.complete: true`. HTTP 200 alone only confirms that the batch was stored.

Ending a session does not mean its archive has been uploaded. Keep the local records until completion is reported.

Local records and exports contain pilot contact details and positions. The connector does not encrypt its database or delete samples automatically, and its audit events are not tamper-proof certification.

See the [session archive API](SESSION_ARCHIVE.md) for the payload, receipts, errors and legacy client compatibility.

## Installation and reference

Installation and configuration are maintained in the adapter repository:

- [Releases](https://github.com/openutm/utm-adapter/releases)
- [Installation and checksum verification](https://github.com/openutm/utm-adapter/blob/47e4fbf426cb3af1231075cf861bfc1ad618fe96/docs/INSTALLATION.md)
- [Compatibility](https://github.com/openutm/utm-adapter/blob/47e4fbf426cb3af1231075cf861bfc1ad618fe96/COMPATIBILITY.md)
- [Architecture](https://github.com/openutm/utm-adapter/blob/47e4fbf426cb3af1231075cf861bfc1ad618fe96/docs/ARCHITECTURE.md)
- [Issue #218 acceptance record](https://github.com/openutm/utm-adapter/blob/47e4fbf426cb3af1231075cf861bfc1ad618fe96/docs/ISSUE_218_ACCEPTANCE.md)

The stable [v0.2.1 release](https://github.com/openutm/utm-adapter/releases/tag/v0.2.1) was published on 2026-12-01. The releases page is authoritative for newer versions and available packages.

## Validation status

The adapter's compatibility and acceptance records report the following. "Not established" means those records list the check as outstanding.

| Area | Reported evidence | Not established |
| --- | --- | --- |
| Flight Blender | Contract tests against the actual FastAPI application, covering restart, duplicate uploads and readback. They used synthetic telemetry, temporary SQLite and a development JWT-signature bypass; separate server tests covered RSA verification, scopes and ownership. | Production identity provider and deployed services |
| QGroundControl 5.1.4 | CI builds, native restriction rendering tests and packaged application boot | Connected-aircraft forwarding and interactive map use |
| Mission Planner 1.3.83 | CI plugin compilation and load, initialize and unload checks | Connected-aircraft forwarding and interactive map use |
| Aerobridge (optional) | Fixture tests and an isolated application run with authentication enforcement disabled | Production authentication and deployment |
| macOS | Local native build and UI smoke test. Packages are ad-hoc signed and not notarized. | Install and upgrade trials of packaged builds |
| Windows x64 | CI builds and packages | Interactive installer, tray and credential store use |
| Linux x64 | CI builds and packages; the archive executable ran in an emulated Ubuntu 24.04 container | Native desktop use; the AppImage launch was inconclusive under emulation |

CI results apply to the revisions tested, not to every later one. These checks do not establish a live end-to-end flight integration or physical hardware compatibility.

## Known limitations

- GCS restriction overlays are display aids, not enforcement; consult the adapter compatibility documentation for limitations.
- Cached declarations contain only the revisions the connector observed, not a full server change history.
- An archive cannot switch between the legacy and version 2 payloads. Finish legacy archives with the legacy client before upgrading.
