# Requirements Document

## Introduction

The DrewLinq Mac Bridge trial-and-licensing system controls access to diagnostic features
based on a two-tier model: **free** and **premium**. New installations receive a 7-day trial
that grants full premium access from first launch. After the trial expires the application
drops to the free tier. A paid license key — bound to the machine's macOS Hardware UUID and
validated offline via HMAC-SHA256 — permanently unlocks the premium tier.

The system integrates at three layers: the CLI entry point enforces the trial gate before the
server starts, the Flask server exposes REST endpoints for license queries and activation, and
the embedded HTML/JS UI renders locked-feature overlays and an upgrade-prompt banner.

---

## Glossary

- **LicenseManager**: The Python class (`src/licensing/license_manager.py`) that is the single
  source of truth for license state. It reads, writes, and validates the license file and
  exposes the current tier to all other components.
- **FeatureGate**: The Python class (`src/licensing/feature_gate.py`) that maps feature names
  to required tiers and enforces access at the Flask route level.
- **LicenseKeyGenerator**: The offline developer utility (`src/licensing/key_generator.py`)
  used to mint and validate license keys. Not shipped in the production app bundle.
- **License_File**: The JSON file stored at `~/.drewlinq/license.json` that persists trial
  start time, hardware UUID binding, tier, and optional license key.
- **Hardware_UUID**: The macOS platform identifier retrieved via
  `ioreg -rd1 -c IOPlatformExpertDevice | grep IOPlatformUUID`. Used to bind the trial and
  license key to a specific physical machine.
- **Tier**: An enumerated value — `trial`, `free`, or `premium` — that determines which
  features are accessible.
- **TRIAL**: The tier active during the first 7 days after first launch. Grants full premium
  access.
- **FREE**: The tier active after the trial expires and no valid license key is present.
  Grants access to read-only diagnostic features only.
- **PREMIUM**: The tier active when a valid, hardware-bound license key is present. Grants
  full access to all features indefinitely.
- **LicenseStatus**: A dataclass returned by `LicenseManager.check_license()` containing
  `tier`, `days_remaining`, `trial_start`, `license_key` (masked), `hardware_uuid` (masked),
  and `activated_at`.
- **ActivationResult**: A dataclass returned by `LicenseManager.activate()` containing
  `success` (bool) and an optional `error` string.
- **FeatureNotAvailableError**: The exception raised by `FeatureGate.require()` when a
  premium feature is accessed on the FREE tier. Maps to HTTP 403.
- **FEATURE_TIERS**: The canonical mapping of feature name strings to required tier strings
  (`"free"` or `"premium"`).
- **SECRET_KEY**: A compile-time constant embedded in `key_generator.py` used as the HMAC
  key. Never stored in user-readable config files.
- **DiagnosticServer**: The Flask + SocketIO web server (`src/ui/server.py`) that serves the
  diagnostic UI and REST/WebSocket API.

---

## Requirements

### Requirement 1: Trial Initialization

**User Story:** As a new user, I want a 7-day free trial that starts automatically on first
launch, so that I can evaluate all premium features before purchasing a license.

#### Acceptance Criteria

1. WHEN the application is launched and the License_File does not exist, THE LicenseManager
   SHALL create the License_File at `~/.drewlinq/license.json` containing `schema_version`,
   `hw_uuid` (current machine's Hardware_UUID), `trial_start` (current UTC timestamp),
   `tier="trial"`, `license_key=null`, `activated_at=null`, and a valid `checksum`.

2. WHEN the application is launched and the License_File does not exist, THE LicenseManager
   SHALL return a LicenseStatus with `tier=TRIAL` and `days_remaining=7`.

3. WHILE the trial period is active (elapsed days since `trial_start` is less than 7), THE
   LicenseManager SHALL return a LicenseStatus with `tier=TRIAL` and `days_remaining` equal
   to `7 - elapsed_days`.

4. WHEN the trial period has elapsed (elapsed days since `trial_start` is greater than or
   equal to 7) and no valid license key is present, THE LicenseManager SHALL return a
   LicenseStatus with `tier=FREE` and `days_remaining=0`.

5. THE LicenseManager SHALL never raise an exception from `check_license()`; all I/O errors
   (missing `ioreg`, unreadable file, corrupt JSON) SHALL result in a LicenseStatus with
   `tier=FREE` and `days_remaining=0`.

---

### Requirement 2: License Key Activation

**User Story:** As a paying customer, I want to activate a license key so that I can unlock
permanent premium access on my machine.

#### Acceptance Criteria

1. WHEN a valid license key is submitted to `LicenseManager.activate()`, THE LicenseManager
   SHALL update the License_File with `tier="premium"`, the provided `license_key`, and the
   current UTC timestamp as `activated_at`, and SHALL return `ActivationResult(success=True)`.

2. WHEN an invalid license key is submitted to `LicenseManager.activate()`, THE LicenseManager
   SHALL return `ActivationResult(success=False, error=<descriptive message>)` without
   modifying the License_File.

3. WHEN a license key is successfully activated, THE LicenseManager SHALL return a
   LicenseStatus with `tier=PREMIUM` and `days_remaining=-1` on all subsequent
   `check_license()` calls within the same process lifetime.

4. WHEN a license key with an invalid format (not matching `DREW-XXXX-XXXX-XXXX-XXXX` or
   failing base32 decoding) is submitted, THE LicenseManager SHALL return
   `ActivationResult(success=False, error="Invalid key format")` without modifying the
   License_File.

---

### Requirement 3: License Key Generation and Validation

**User Story:** As the software vendor, I want to generate hardware-bound license keys offline
so that I can issue keys to customers without requiring a license server.

#### Acceptance Criteria

1. THE LicenseKeyGenerator SHALL produce license keys in the format
   `DREW-XXXX-XXXX-XXXX-XXXX` where the variable segments are base32-encoded fragments of an
   HMAC-SHA256 digest computed from the Hardware_UUID and SECRET_KEY.

2. FOR ALL valid Hardware_UUID strings, a key produced by `generate_license_key(uuid, secret)`
   SHALL be validated as `True` by `validate_license_key(key, uuid, secret)` (round-trip
   property).

3. FOR ALL pairs of distinct Hardware_UUID strings A and B, a key generated for UUID A SHALL
   be validated as `False` by `validate_license_key(key, uuid_b, secret)` (non-transferability
   property).

4. THE LicenseKeyGenerator SHALL use `hmac.compare_digest` for all key comparisons to prevent
   timing-based oracle attacks.

5. THE `validate_license_key` function SHALL return `False` for any input that causes a
   decoding error, without raising an exception.

---

### Requirement 4: Tamper Detection and Machine Binding

**User Story:** As the software vendor, I want the license file to be tamper-resistant and
machine-bound so that users cannot share or manually edit license files to gain unauthorized
premium access.

#### Acceptance Criteria

1. THE LicenseManager SHALL compute the License_File checksum as
   `sha256(hw_uuid + "|" + trial_start + "|" + tier + "|" + (license_key or ""))` and store
   it in the `checksum` field.

2. WHEN the `checksum` field in the License_File does not match the recomputed checksum of
   the current field values, THE LicenseManager SHALL return a LicenseStatus with `tier=FREE`
   and `days_remaining=0`.

3. FOR ALL License_File instances, any single-character mutation to the `hw_uuid`,
   `trial_start`, `tier`, or `license_key` fields SHALL cause `verify_checksum()` to return
   `False`.

4. WHEN the `hw_uuid` stored in the License_File does not match the Hardware_UUID of the
   current machine, THE LicenseManager SHALL return a LicenseStatus with `tier=FREE` and
   `days_remaining=0`.

5. WHEN the License_File contains invalid JSON or fails checksum verification, THE
   LicenseManager SHALL NOT overwrite the License_File automatically (to preserve evidence of
   tampering).

6. WHEN the `trial_start` timestamp in the License_File is in the future relative to the
   current UTC time, THE LicenseManager SHALL treat `elapsed_days` as `0` and return a
   LicenseStatus with `tier=TRIAL`.

---

### Requirement 5: Feature Access Control

**User Story:** As a user, I want the application to enforce feature access based on my
current tier so that free-tier users see only the features they are entitled to.

#### Acceptance Criteria

1. WHEN `FeatureGate.require(feature)` is called for a feature whose `FEATURE_TIERS` value is
   `"free"`, THE FeatureGate SHALL allow access regardless of the current Tier (no-op).

2. WHEN `FeatureGate.require(feature)` is called for a feature whose `FEATURE_TIERS` value is
   `"premium"` and the current Tier is TRIAL, THE FeatureGate SHALL allow access (no-op).

3. WHEN `FeatureGate.require(feature)` is called for a feature whose `FEATURE_TIERS` value is
   `"premium"` and the current Tier is PREMIUM, THE FeatureGate SHALL allow access (no-op).

4. WHEN `FeatureGate.require(feature)` is called for a feature whose `FEATURE_TIERS` value is
   `"premium"` and the current Tier is FREE, THE FeatureGate SHALL raise
   FeatureNotAvailableError.

5. WHEN a premium Flask route is accessed and the current Tier is FREE, THE DiagnosticServer
   SHALL return HTTP 403 with a JSON body containing `error="premium_required"` and the
   `feature` name.

6. THE FEATURE_TIERS mapping SHALL classify the following features as `"free"`: `dtc_read`,
   `live_data_basic`, `oem_profiles_view`.

7. THE FEATURE_TIERS mapping SHALL classify the following features as `"premium"`:
   `dtc_clear`, `live_data_full`, `ecm_flash`, `dpf_regen`, `cylinder_cutout`,
   `bidir_tests`, `j1708_access`, `export_logs`.

---

### Requirement 6: Startup License Enforcement

**User Story:** As a user, I want the application to display my current license status at
startup so that I know how many trial days remain or whether I need to activate a license.

#### Acceptance Criteria

1. WHEN the application starts and the current Tier is TRIAL, THE CLI entry point SHALL print
   a banner indicating trial mode and the number of days remaining.

2. WHEN the application starts and the current Tier is FREE, THE CLI entry point SHALL print
   a banner indicating the trial has expired and prompting the user to activate a license.

3. WHEN the application starts and the current Tier is PREMIUM, THE CLI entry point SHALL
   proceed without printing a trial or expiry banner.

4. THE LicenseManager SHALL be initialized and `check_license()` SHALL be called before the
   DiagnosticServer starts accepting connections.

5. THE Hardware_UUID SHALL be retrieved once at startup via `ioreg` and cached in memory for
   the lifetime of the process; subsequent calls to `get_current_tier()` SHALL read from the
   in-memory cache only.

---

### Requirement 7: License REST API

**User Story:** As a user, I want to query and activate my license through the web UI so that
I can manage my license without using the command line.

#### Acceptance Criteria

1. THE DiagnosticServer SHALL expose a `GET /api/license` endpoint that returns a JSON object
   containing at minimum: `tier` (string), `days_remaining` (integer), and `license_key`
   (masked string or null).

2. THE DiagnosticServer SHALL expose a `POST /api/license/activate` endpoint that accepts a
   JSON body with a `license_key` field.

3. WHEN a valid license key is submitted to `POST /api/license/activate`, THE DiagnosticServer
   SHALL return HTTP 200 with `{"success": true, "tier": "premium"}`.

4. WHEN an invalid license key is submitted to `POST /api/license/activate`, THE
   DiagnosticServer SHALL return HTTP 400 with `{"success": false, "error": <message>}`.

---

### Requirement 8: UI License Presentation

**User Story:** As a user, I want the web UI to clearly show my license status and lock
premium features when I am on the free tier, so that I understand what is available to me
and how to upgrade.

#### Acceptance Criteria

1. WHEN the DiagnosticServer renders the HTML page, THE DiagnosticServer SHALL inject a
   `window.__LICENSE__` JavaScript object containing `tier` and `days_remaining` derived from
   the current LicenseStatus.

2. WHEN the current Tier is TRIAL, THE UI SHALL display a top-of-page banner showing the
   number of days remaining and an "ACTIVATE LICENSE" call-to-action.

3. WHEN the current Tier is FREE, THE UI SHALL display a top-of-page banner indicating the
   trial has expired and prompting the user to activate a license.

4. WHEN the current Tier is FREE, THE UI SHALL render all premium-only feature buttons as
   disabled with a lock indicator and `cursor: not-allowed` styling.

5. WHEN a license key is successfully activated via the activation modal, THE UI SHALL reload
   the page so that locked overlays are removed and the premium tier is reflected.

6. THE UI license state (rendered via `window.__LICENSE__`) SHALL always match the backend
   LicenseManager state at the time the page is rendered.

---

### Requirement 9: Error Handling and Fallback Behavior

**User Story:** As a user, I want the application to handle license-related errors gracefully
so that a corrupted or missing license file never prevents me from using the free-tier
features.

#### Acceptance Criteria

1. WHEN the `ioreg` subprocess is unavailable or returns unexpected output, THE LicenseManager
   SHALL derive a fallback Hardware_UUID from `platform.node()` and `uuid.getnode()` and log
   a warning.

2. WHEN the License_File contains invalid JSON, THE LicenseManager SHALL return a LicenseStatus
   with `tier=FREE` and `days_remaining=0`, log a warning, and SHALL NOT overwrite the
   License_File.

3. WHEN the License_File exists but the `hw_uuid` field does not match the current machine's
   Hardware_UUID, THE LicenseManager SHALL return a LicenseStatus with `tier=FREE` and
   `days_remaining=0` and log a debug message.

4. IF any unhandled exception occurs during `check_license()`, THEN THE LicenseManager SHALL
   catch the exception, log an error, and return a LicenseStatus with `tier=FREE` and
   `days_remaining=0`.

5. IF any unhandled exception occurs during `activate()`, THEN THE LicenseManager SHALL catch
   the exception, log an error, and return `ActivationResult(success=False, error="Internal
   error")` without modifying the License_File.
