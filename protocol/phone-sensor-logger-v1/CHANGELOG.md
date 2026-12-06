# Protocol changelog

Versions follow the rules in [v1.md, section 7](v1.md#7-compatibility-rules). Each version is tagged in Git as `protocol-vX.Y.Z`.

## 1.2.0 (2026-12-06)

- `screen` readings may carry `unlocked: true` (section 4): someone unlocked the phone. A notification can light the screen by itself, so `on` alone doesn't mean the phone was used. Optional and additive: older receivers ignore the field.

## 1.1.0 (2026-12-03)

- Setup codes (section 11.1): a receiver may give a phone a one-time code, or a link holding it, instead of a QR code with the token; the phone swaps it at `POST /v1/setup/claim` for the provisioning JSON. A QR code may hold the setup link. Optional for receivers; nothing in the batch format changes.

## 1.0.0 (2026-11-17)

First stable version.

- Upload batch: `phone-sensor-logger/v1`, with batch identity, readings and per-minute summaries.
- Sensors: `steps_total`, `light_lux`, `battery`, `screen`, `activity`, `motion`, `location`.
- Compatibility, privacy, response, error and retry rules.
- Provisioning QR code format, version 1.
- JSON Schemas and contract-test examples with a manifest.
