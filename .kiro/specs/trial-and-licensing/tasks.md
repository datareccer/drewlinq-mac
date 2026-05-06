# Implementation Plan: Trial and Licensing System

## Overview

Implement the two-tier (free / premium) trial-and-licensing system for DrewLinq Mac Bridge.
The work proceeds in four phases: (1) core licensing module, (2) feature gate, (3) server
integration, and (4) CLI / startup wiring. Each phase is independently testable before the
next begins.

## Tasks

- [x] 1. Add test dependencies to requirements.txt
  - Append `hypothesis>=6.100.0` and `freezegun>=1.4.0` to `requirements.txt`
  - _Requirements: 3.2 (property tests), testing strategy_

- [x] 2. Create the `src/licensing/` package and data models
  - Create `src/licensing/__init__.py` (empty package marker)
  - In `src/licensing/license_manager.py`, define:
    - `Tier(str, Enum)` with values `TRIAL`, `FREE`, `PREMIUM`
    - `LicenseStatus` dataclass with fields: `tier`, `days_remaining`, `trial_start`,
      `license_key`, `hardware_uuid`, `activated_at`
    - `ActivationResult` dataclass with fields: `success`, `error`
  - _Requirements: 1.1, 1.2, 2.1, 2.3_

- [ ] 3. Implement `LicenseManager` — hardware UUID and file I/O
  - [x] 3.1 Implement `get_hardware_uuid()` private method
    - Run `ioreg -rd1 -c IOPlatformExpertDevice | grep IOPlatformUUID` via `subprocess.run`
    - Parse the UUID from the output with a regex
    - On any failure (non-macOS, subprocess error, parse error), fall back to
      `platform.node() + str(uuid.getnode())` and log a warning
    - Cache the result in `self._hw_uuid` so `ioreg` is called only once per process
    - _Requirements: 6.5, 9.1_

  - [x] 3.2 Implement `compute_checksum()` and `verify_checksum()` private methods
    - `compute_checksum(hw_uuid, trial_start, tier, license_key)` →
      `sha256(hw_uuid + "|" + trial_start + "|" + tier + "|" + (license_key or "")).hexdigest()`
    - `verify_checksum(data: dict) -> bool` — recompute and compare
    - _Requirements: 4.1, 4.2_

  - [x] 3.3 Implement `check_license()` public method
    - If `~/.drewlinq/license.json` does not exist: create it with `hw_uuid`, `trial_start=now_utc()`,
      `tier="trial"`, `license_key=null`, `activated_at=null`, `schema_version=1`, and a valid checksum;
      return `LicenseStatus(tier=TRIAL, days_remaining=7, ...)`
    - If file exists: read and parse JSON; on invalid JSON log warning and return FREE status
      without overwriting the file
    - Verify checksum; on failure return FREE status
    - Verify `hw_uuid` matches current machine; on mismatch log debug and return FREE status
    - If `license_key` is present and HMAC is valid, return `LicenseStatus(tier=PREMIUM, days_remaining=-1, ...)`
    - Compute `elapsed_days = (now_utc() - trial_start).days`; if `trial_start` is in the future
      treat `elapsed_days` as 0
    - If `elapsed_days < 7` return `LicenseStatus(tier=TRIAL, days_remaining=7 - elapsed_days, ...)`
    - Otherwise return `LicenseStatus(tier=FREE, days_remaining=0, ...)`
    - Wrap entire method body in a broad `except Exception` that logs and returns FREE status
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 4.1–4.6, 9.2–9.4_

  - [x] 3.4 Implement `activate()`, `get_current_tier()`, `get_days_remaining()`, `get_status_dict()`
    - `activate(license_key)`: validate format with regex `DREW-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}`;
      on mismatch return `ActivationResult(success=False, error="Invalid key format")`; verify HMAC;
      on success write updated license file with `tier="premium"`, `license_key`, `activated_at=now_utc()`,
      recomputed checksum; update in-memory `_status`; return `ActivationResult(success=True)`
    - `get_current_tier()` → `self._status.tier` (reads from in-memory cache only)
    - `get_days_remaining()` → `self._status.days_remaining`
    - `get_status_dict()` → dict with `tier`, `days_remaining`, `license_key` (masked last 4 chars
      or null), `hardware_uuid` (masked), `activated_at`
    - Wrap `activate()` body in broad `except Exception` that logs and returns
      `ActivationResult(success=False, error="Internal error")`
    - _Requirements: 2.1–2.4, 6.5, 9.5_

- [ ] 4. Write unit tests for `LicenseManager`
  - [ ]* 4.1 Write unit tests for trial initialization and expiry
    - Mock `subprocess.run` to return a fixed UUID; mock `pathlib.Path` read/write with `tmp_path`
    - Test: first launch creates file with correct checksum and returns `tier=TRIAL, days_remaining=7`
    - Test: trial with 3 days elapsed returns `days_remaining=4`
    - Test: trial with 7 days elapsed returns `tier=FREE, days_remaining=0`
    - Use `freezegun` to control `datetime.now(timezone.utc)`
    - _Requirements: 1.1, 1.2, 1.3, 1.4_

  - [ ]* 4.2 Write unit tests for tamper detection and machine binding
    - Test: corrupted checksum returns FREE without overwriting file
    - Test: mismatched `hw_uuid` returns FREE
    - Test: invalid JSON returns FREE without overwriting file
    - Test: `trial_start` in the future treats `elapsed_days` as 0
    - _Requirements: 4.2, 4.4, 4.5, 4.6, 9.2, 9.3_

  - [ ]* 4.3 Write unit tests for activation
    - Test: valid HMAC key activates PREMIUM tier and updates file
    - Test: invalid HMAC key returns `success=False` and leaves file unchanged
    - Test: malformed key format returns `success=False, error="Invalid key format"`
    - _Requirements: 2.1, 2.2, 2.4_

  - [ ]* 4.4 Write unit tests for error fallback paths
    - Test: `ioreg` unavailable → fallback UUID used, no exception raised
    - Test: any unhandled exception in `check_license()` returns FREE status
    - Test: any unhandled exception in `activate()` returns `ActivationResult(success=False, error="Internal error")`
    - _Requirements: 1.5, 9.1, 9.4, 9.5_

- [ ] 5. Checkpoint — Ensure all LicenseManager tests pass
  - Run `python -m pytest tests/test_license_manager.py -v` and confirm all tests pass.
    Ask the user if any questions arise.

- [x] 6. Implement `LicenseKeyGenerator` (`src/licensing/key_generator.py`)
  - Implement `generate_license_key(hardware_uuid: str, secret: str) -> str`
    - Compute `hmac.new(secret.encode(), hardware_uuid.encode(), hashlib.sha256).digest()[:16]`
    - Base32-encode the 16 bytes (no padding), split into four 4-char groups
    - Return `"DREW-" + "-".join(groups)`
  - Implement `validate_license_key(key: str, hardware_uuid: str, secret: str) -> bool`
    - Strip `"DREW-"` prefix and dashes; base32-decode; on any decode error return `False`
    - Recompute expected bytes; compare with `hmac.compare_digest`; return result
    - Wrap in `except Exception` returning `False`
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

- [ ] 7. Write property-based tests for `LicenseKeyGenerator`
  - [ ]* 7.1 Write property test for round-trip key validity (Property 4 / Property 6 partial)
    - **Property 3.2: Round-trip — generate then validate returns True**
    - **Validates: Requirements 3.2**
    - Use `hypothesis.strategies.text` (UUID-like strings) as input
    - Assert `validate_license_key(generate_license_key(uuid, secret), uuid, secret) is True`

  - [ ]* 7.2 Write property test for key non-transferability (Property 6)
    - **Property 3.3: Non-transferability — key for UUID A is invalid for UUID B**
    - **Validates: Requirements 3.3**
    - Draw two distinct UUID strings; assert `validate_license_key(key_for_a, uuid_b, secret) is False`

  - [ ]* 7.3 Write property test for key format invariant (Property 7)
    - **Property 3.1: Key format — output always matches DREW-XXXX-XXXX-XXXX-XXXX pattern**
    - **Validates: Requirements 3.1**
    - Assert generated key matches `re.fullmatch(r"DREW-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}", key)`

  - [ ]* 7.4 Write property test for decode-error safety (Property 3 partial)
    - **Property 3.5: Validate never raises — arbitrary strings return False without exception**
    - **Validates: Requirements 3.5**
    - Draw arbitrary strings; assert `validate_license_key(s, uuid, secret)` returns `bool` without raising

- [ ] 8. Write property-based tests for `LicenseManager` checksum and tamper detection
  - [ ]* 8.1 Write property test for checksum tamper detection (Property 8)
    - **Property 4.3: Single-character mutation causes checksum failure**
    - **Validates: Requirements 4.3**
    - Draw a valid license data dict; mutate one character in `hw_uuid`, `trial_start`, `tier`,
      or `license_key`; assert `verify_checksum()` returns `False`

  - [ ]* 8.2 Write property test for trial lifecycle correctness (Property 1)
    - **Property 1: Trial lifecycle — days_remaining = 7 - elapsed for d in [0,6], FREE for d >= 7**
    - **Validates: Requirements 1.2, 1.3, 1.4**
    - Draw `d` from `integers(min_value=0, max_value=20)`; freeze time at `trial_start + d days`;
      assert correct tier and `days_remaining`

- [ ] 9. Checkpoint — Ensure all key generator and property tests pass
  - Run `python -m pytest tests/test_license_key_generator.py tests/test_license_manager.py -v`
    and confirm all tests pass. Ask the user if any questions arise.

- [x] 10. Implement `FeatureGate` (`src/licensing/feature_gate.py`)
  - Define `FeatureNotAvailableError(Exception)` with `feature` attribute
  - Define `FEATURE_TIERS` dict mapping:
    - `"free"` tier: `dtc_read`, `live_data_basic`, `oem_profiles_view`
    - `"premium"` tier: `dtc_clear`, `live_data_full`, `ecm_flash`, `dpf_regen`,
      `cylinder_cutout`, `bidir_tests`, `j1708_access`, `export_logs`
  - Implement `FeatureGate.__init__(self, license_manager: LicenseManager)`
  - Implement `check(self, feature: str) -> bool`
    - Return `True` if `FEATURE_TIERS[feature] == "free"` or current tier is not FREE
    - Return `False` if feature is premium and tier is FREE
  - Implement `require(self, feature: str) -> None`
    - No-op if `check()` returns `True`; raise `FeatureNotAvailableError(feature)` otherwise
  - Implement `get_feature_map(self) -> dict[str, str]` — return a copy of `FEATURE_TIERS`
  - _Requirements: 5.1–5.7_

- [ ] 11. Write unit tests for `FeatureGate`
  - [ ]* 11.1 Write unit tests for all tier/feature combinations
    - Test: free feature + any tier → `require()` does not raise
    - Test: premium feature + TRIAL tier → `require()` does not raise
    - Test: premium feature + PREMIUM tier → `require()` does not raise
    - Test: premium feature + FREE tier → `require()` raises `FeatureNotAvailableError`
    - Test: all 11 features in `FEATURE_TIERS` are present and correctly classified
    - _Requirements: 5.1–5.7_

  - [ ]* 11.2 Write property test for feature gate access control (Property 10)
    - **Property 5: Feature gate — free features never raise; premium features raise only on FREE tier**
    - **Validates: Requirements 5.1, 5.2, 5.3, 5.4**
    - Draw `(feature, tier)` pairs from the full `FEATURE_TIERS` × `Tier` space
    - Assert the raise/no-raise invariant holds for every combination

- [ ] 12. Checkpoint — Ensure all FeatureGate tests pass
  - Run `python -m pytest tests/test_feature_gate.py -v` and confirm all tests pass.
    Ask the user if any questions arise.

- [ ] 13. Integrate licensing into `src/ui/server.py`
  - [-] 13.1 Update `DiagnosticServer.__init__()` to accept `license_manager` and `feature_gate` params
    - Add `license_manager: LicenseManager` and `feature_gate: FeatureGate` keyword parameters
    - Store as `self._license_manager` and `self._feature_gate`
    - _Requirements: 7.1, 7.2, 8.1_

  - [~] 13.2 Inject `window.__LICENSE__` into the HTML template
    - In the route that serves the HTML page, call `self._license_manager.get_status_dict()`
    - Inject `<script>window.__LICENSE__ = {{ license_json | safe }};</script>` into the `<head>`
      of `_HTML` (or render it dynamically via a template string substitution at serve time)
    - _Requirements: 8.1, 8.6_

  - [~] 13.3 Add `GET /api/license` endpoint
    - Return `jsonify(self._license_manager.get_status_dict())` with HTTP 200
    - _Requirements: 7.1_

  - [~] 13.4 Add `POST /api/license/activate` endpoint
    - Parse `license_key` from `request.json`; call `self._license_manager.activate(key)`
    - On success return `{"success": True, "tier": "premium"}` with HTTP 200
    - On failure return `{"success": False, "error": result.error}` with HTTP 400
    - _Requirements: 7.2, 7.3, 7.4_

  - [~] 13.5 Wrap premium Flask routes with `feature_gate.require()`
    - Add `FeatureNotAvailableError` handler (or inline try/except) to the following routes,
      returning `jsonify({"error": "premium_required", "feature": <name>}), 403`:
      - `POST /api/dtcs/clear/active` → `"dtc_clear"`
      - `POST /api/dtcs/clear/prev` → `"dtc_clear"`
      - `POST /api/ecm/flash` (if present) → `"ecm_flash"`
      - `POST /api/dpf/regen` (if present) → `"dpf_regen"`
      - `POST /api/cylinder/cutout` (if present) → `"cylinder_cutout"`
      - `POST /api/bidir` (if present) → `"bidir_tests"`
      - `GET /api/j1708` (if present) → `"j1708_access"`
      - `GET /api/logs/export` (if present) → `"export_logs"`
    - _Requirements: 5.5_

  - [~] 13.6 Add trial banner, lock overlays, and activation modal to the embedded HTML/JS UI
    - Add a `<div id="license-banner">` element above `<main>` that is hidden by default
    - In the JS `applyFeatureGating()` function (called on page load):
      - If `LICENSE.tier === 'trial'`: show banner with days remaining and "ACTIVATE LICENSE" button
      - If `LICENSE.tier === 'free'`: show expired banner with "ACTIVATE LICENSE" button
    - Add `data-requires="premium"` attribute to all premium-feature buttons
      (`CLEAR ACTIVE`, `CLEAR PREV ACTIVE`, and any ECM/DPF/bidir controls)
    - When `LICENSE.tier === 'free'`: disable those buttons, add lock icon, set `cursor: not-allowed`
    - Add an activation modal (`<div id="activation-modal">`) with a license key `<input>` field,
      a submit button, and an error message area
    - On successful `POST /api/license/activate` response: call `window.location.reload()`
    - On failure: display the error message in the modal
    - _Requirements: 8.2, 8.3, 8.4, 8.5_

- [ ] 14. Checkpoint — Ensure server integration tests pass
  - Run `python -m pytest tests/ -v` and confirm all tests pass.
    Ask the user if any questions arise.

- [~] 15. Update `main.py` to wire in licensing at startup
  - Import `LicenseManager` from `src.licensing.license_manager` and `FeatureGate` from
    `src.licensing.feature_gate`
  - After step 4 (print banner) and before step 5 (USB init), instantiate `LicenseManager`
    and call `check_license()`
  - Print the appropriate tier banner:
    - TRIAL: `"⚠  TRIAL MODE — N day(s) remaining. Activate a license for permanent access."`
    - FREE: `"⚠  TRIAL EXPIRED — Free tier active. Activate a license for full access."`
    - PREMIUM: (no banner, proceed silently)
  - Instantiate `FeatureGate(license_mgr)`
  - Pass `license_manager=license_mgr` and `feature_gate=feature_gate` to `DiagnosticServer(...)`
  - _Requirements: 6.1, 6.2, 6.3, 6.4_

- [ ] 16. Final checkpoint — Full test suite passes
  - Run `python -m pytest tests/ -v` and confirm all tests pass.
    Ask the user if any questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation at each phase boundary
- Property tests (tasks 7, 8, 11.2) validate universal correctness properties from the design
- Unit tests validate specific examples and edge cases
- `hypothesis` and `freezegun` are test-only dependencies; they do not affect the runtime bundle
