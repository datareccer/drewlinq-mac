# Design Document: Trial and Licensing System

## Overview

The DrewLinq Mac Bridge trial-and-licensing system provides a 7-day free trial from first launch,
a free tier with limited diagnostic capabilities, and a premium tier with full access to all
bi-directional tests, ECM flashing, and advanced features. The system is designed to be
tamper-resistant on macOS while remaining lightweight — no network calls are required for
offline validation, and the license key is validated cryptographically using HMAC-SHA256.

The system integrates at three layers: the CLI entry point (`main.py`) enforces the trial gate
before the server starts, the Flask server exposes a `/api/license` REST endpoint for UI queries
and activation, and the embedded HTML/JS UI renders locked feature overlays and an upgrade prompt
banner when the user is on the free or expired tier.

---

## Architecture

```mermaid
graph TD
    A[main.py CLI] -->|1. check on startup| B[LicenseManager]
    B -->|reads/writes| C[~/.drewlinq/license.json]
    B -->|reads| D[macOS Hardware UUID\nvia ioreg]
    B -->|HMAC-SHA256 verify| E[License Key]

    A -->|2. passes tier to| F[DiagnosticServer]
    F -->|injects tier into| G[HTML/JS UI]
    F -->|exposes| H[/api/license GET]
    F -->|exposes| I[/api/license/activate POST]

    G -->|locked overlay| J[Premium Feature Buttons]
    G -->|upgrade banner| K[Trial Countdown / Upgrade CTA]

    subgraph Feature Gate
        L[FeatureGate.check] -->|reads tier from| B
        L -->|raises| M[FeatureNotAvailableError]
    end

    F -->|wraps routes with| L
```

---

## Sequence Diagrams

### Startup License Check

```mermaid
sequenceDiagram
    participant CLI as main.py
    participant LM as LicenseManager
    participant FS as ~/.drewlinq/license.json
    participant HW as ioreg (macOS)

    CLI->>LM: check_license()
    LM->>FS: read license.json
    alt File not found (first launch)
        LM->>HW: get_hardware_uuid()
        LM->>FS: write {trial_start, hw_uuid, tier="trial"}
        LM-->>CLI: LicenseStatus(tier=TRIAL, days_remaining=7)
    else File exists
        LM->>HW: get_hardware_uuid()
        LM->>LM: verify hw_uuid matches
        LM->>LM: compute trial_days_elapsed
        alt Trial still valid
            LM-->>CLI: LicenseStatus(tier=TRIAL, days_remaining=N)
        else Trial expired, no license key
            LM-->>CLI: LicenseStatus(tier=FREE, days_remaining=0)
        else Valid license key present
            LM->>LM: verify_license_key(key, hw_uuid)
            LM-->>CLI: LicenseStatus(tier=PREMIUM, days_remaining=-1)
        end
    end
    CLI->>CLI: print tier banner
    CLI->>DiagnosticServer: pass license_status
```

### License Activation Flow

```mermaid
sequenceDiagram
    participant UI as Browser UI
    participant API as /api/license/activate
    participant LM as LicenseManager
    participant FS as ~/.drewlinq/license.json

    UI->>API: POST {license_key: "DREW-XXXX-XXXX-XXXX"}
    API->>LM: activate(license_key)
    LM->>LM: validate_key_format(license_key)
    LM->>LM: get_hardware_uuid()
    LM->>LM: verify_hmac(license_key, hw_uuid, SECRET)
    alt Valid key
        LM->>FS: write {license_key, tier="premium", activated_at}
        LM-->>API: ActivationResult(success=True, tier=PREMIUM)
        API-->>UI: {success: true, tier: "premium"}
        UI->>UI: reload page, remove locked overlays
    else Invalid key
        LM-->>API: ActivationResult(success=False, error="Invalid key")
        API-->>UI: {success: false, error: "Invalid license key"}
        UI->>UI: show error toast
    end
```

### Feature Gate Check

```mermaid
sequenceDiagram
    participant Route as Flask Route
    participant FG as FeatureGate
    participant LM as LicenseManager

    Route->>FG: require_premium("ecm_flash")
    FG->>LM: get_current_tier()
    alt Tier is PREMIUM or TRIAL (within 7 days)
        LM-->>FG: PREMIUM / TRIAL
        FG-->>Route: allowed (no-op)
        Route->>Route: execute handler
    else Tier is FREE or TRIAL_EXPIRED
        LM-->>FG: FREE
        FG-->>Route: raise FeatureNotAvailableError
        Route-->>Browser: 403 {error: "premium_required", feature: "ecm_flash"}
    end
```

---

## Components and Interfaces

### Component 1: LicenseManager (`src/licensing/license_manager.py`)

**Purpose**: Single source of truth for license state. Reads, writes, and validates the
license file. Provides the current tier to all other components.

**Interface**:
```python
class LicenseManager:
    def check_license(self) -> LicenseStatus: ...
    def activate(self, license_key: str) -> ActivationResult: ...
    def get_current_tier(self) -> Tier: ...
    def get_days_remaining(self) -> int: ...   # -1 = unlimited (premium)
    def get_status_dict(self) -> dict: ...     # for /api/license JSON response
```

**Responsibilities**:
- Read and write `~/.drewlinq/license.json` (macOS user home, not app bundle)
- Bind trial start to the macOS Hardware UUID via `ioreg` to resist copy/paste attacks
- Compute trial expiry from `trial_start` timestamp (monotonic wall-clock, not modifiable by user)
- Validate license keys using HMAC-SHA256 with a compile-time embedded secret
- Expose the current `Tier` enum to `FeatureGate` and `DiagnosticServer`

---

### Component 2: FeatureGate (`src/licensing/feature_gate.py`)

**Purpose**: Declarative feature access control. Maps feature names to required tiers and
enforces them at the Flask route level.

**Interface**:
```python
class FeatureGate:
    def __init__(self, license_manager: LicenseManager) -> None: ...
    def check(self, feature: str) -> bool: ...
    def require(self, feature: str) -> None: ...   # raises FeatureNotAvailableError
    def get_feature_map(self) -> dict[str, str]: ...  # feature -> required_tier
```

**Responsibilities**:
- Maintain the canonical `FEATURE_TIERS` mapping (see Data Models)
- Raise `FeatureNotAvailableError` (HTTP 403) when a premium feature is accessed on free tier
- Provide `get_feature_map()` so the UI can render locked states without extra round-trips

---

### Component 3: LicenseKeyGenerator (`src/licensing/key_generator.py`)

**Purpose**: Offline key generation utility for the developer/vendor. Not shipped in the
production app bundle — used to mint keys for customers.

**Interface**:
```python
def generate_license_key(hardware_uuid: str, secret: str) -> str: ...
def validate_license_key(key: str, hardware_uuid: str, secret: str) -> bool: ...
```

**Responsibilities**:
- Produce keys in the format `DREW-XXXX-XXXX-XXXX-XXXX` (base32-encoded HMAC fragment)
- Validate keys by recomputing the HMAC and comparing in constant time (`hmac.compare_digest`)

---

### Component 4: License UI Layer (embedded in `src/ui/server.py`)

**Purpose**: Renders the trial countdown banner, locked feature overlays, and the license
activation modal in the existing dark hacker UI.

**Responsibilities**:
- Inject `window.__LICENSE__` JSON into the HTML template at render time (server-side)
- Render a top-of-page trial banner with days remaining and an "ACTIVATE LICENSE" CTA
- Overlay premium-only buttons with a lock icon and `cursor: not-allowed` style
- Show an activation modal with a key input field and real-time validation feedback
- On successful activation, reload the page to reflect the new tier

---

## Data Models

### Tier Enum

```python
from enum import Enum

class Tier(str, Enum):
    TRIAL   = "trial"    # 7-day full access from first launch
    FREE    = "free"     # trial expired, limited features only
    PREMIUM = "premium"  # valid license key, full access
```

### LicenseStatus

```python
from dataclasses import dataclass
from datetime import datetime

@dataclass
class LicenseStatus:
    tier: Tier
    days_remaining: int        # 0 = expired, -1 = unlimited (premium)
    trial_start: datetime | None
    license_key: str | None    # masked in API responses
    hardware_uuid: str         # masked in API responses
    activated_at: datetime | None
```

### License File Schema (`~/.drewlinq/license.json`)

```json
{
  "schema_version": 1,
  "hw_uuid": "XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX",
  "trial_start": "2026-03-12T08:21:53Z",
  "tier": "trial",
  "license_key": null,
  "activated_at": null,
  "checksum": "<sha256 of the above fields>"
}
```

**Validation Rules**:
- `hw_uuid` must match the current machine's Hardware UUID (from `ioreg`)
- `trial_start` must be a valid ISO-8601 UTC timestamp, not in the future
- `checksum` must match `sha256(hw_uuid + trial_start + tier + license_key)` to detect manual edits
- If the file is missing, corrupted, or the checksum fails → treat as first launch (reset trial)
- If `hw_uuid` mismatches → treat as copied license file → reset to FREE tier

### FEATURE_TIERS Mapping

```python
FEATURE_TIERS: dict[str, str] = {
    # FREE tier — always available
    "dtc_read":          "free",    # DM1/DM2 read
    "live_data_basic":   "free",    # RPM, coolant temp, speed, battery voltage
    "oem_profiles_view": "free",    # view OEM profile list

    # PREMIUM tier — trial or paid license required
    "dtc_clear":         "premium", # DM11/DM3 clear
    "live_data_full":    "premium", # all 20+ live parameters
    "ecm_flash":         "premium", # ECM firmware flashing
    "dpf_regen":         "premium", # DPF/regen reset commands
    "cylinder_cutout":   "premium", # cylinder cutout bi-directional test
    "bidir_tests":       "premium", # all other bi-directional test parameters
    "j1708_access":      "premium", # J1708 protocol access
    "export_logs":       "premium", # session log export
}
```

---

## License Storage Location on macOS

The license file is stored at `~/.drewlinq/license.json` — the user's home directory, not
inside the app bundle or a temp directory. This location:

- Persists across app reinstalls (the app bundle can be deleted and reinstalled without
  resetting the trial)
- Is not cleared by macOS app sandboxing (the app is a CLI tool, not a sandboxed .app bundle)
- Is writable without elevated privileges
- Is not synced by iCloud Drive by default (avoids cross-machine license sharing)

The Hardware UUID binding (`ioreg -rd1 -c IOPlatformExpertDevice | grep IOPlatformUUID`) ties
the trial to the physical machine, so copying `~/.drewlinq/license.json` to another Mac
will fail the UUID check and reset to FREE tier.

---

## Algorithmic Pseudocode

### Main License Check Algorithm

```pascal
ALGORITHM check_license()
INPUT:  none (reads from filesystem and ioreg)
OUTPUT: LicenseStatus

BEGIN
  hw_uuid ← get_hardware_uuid()   // ioreg call

  IF license_file_exists() THEN
    data ← read_license_file()

    // Tamper detection
    IF NOT verify_checksum(data) THEN
      RETURN LicenseStatus(tier=FREE, days_remaining=0, ...)
    END IF

    // Machine binding check
    IF data.hw_uuid ≠ hw_uuid THEN
      RETURN LicenseStatus(tier=FREE, days_remaining=0, ...)
    END IF

    // Premium key path
    IF data.license_key IS NOT NULL THEN
      IF verify_hmac(data.license_key, hw_uuid) THEN
        RETURN LicenseStatus(tier=PREMIUM, days_remaining=-1, ...)
      ELSE
        // Key tampered — fall through to trial/free check
      END IF
    END IF

    // Trial path
    elapsed_days ← (now_utc() - data.trial_start).days
    IF elapsed_days < 7 THEN
      RETURN LicenseStatus(tier=TRIAL, days_remaining=7 - elapsed_days, ...)
    ELSE
      RETURN LicenseStatus(tier=FREE, days_remaining=0, ...)
    END IF

  ELSE
    // First launch
    hw_uuid ← get_hardware_uuid()
    data ← {
      schema_version: 1,
      hw_uuid: hw_uuid,
      trial_start: now_utc(),
      tier: "trial",
      license_key: null,
      activated_at: null,
    }
    data.checksum ← compute_checksum(data)
    write_license_file(data)
    RETURN LicenseStatus(tier=TRIAL, days_remaining=7, ...)
  END IF
END
```

**Preconditions**:
- `ioreg` is available on the host macOS system
- `~/.drewlinq/` directory is writable

**Postconditions**:
- Returns a valid `LicenseStatus` in all code paths (never raises)
- If the license file is created, it contains a valid checksum and the current machine's UUID
- `days_remaining` is in range `[0, 7]` for TRIAL, `0` for FREE, `-1` for PREMIUM

**Loop Invariants**: N/A (no loops)

---

### License Key Validation Algorithm

```pascal
ALGORITHM verify_hmac(license_key, hw_uuid)
INPUT:  license_key: str (format "DREW-XXXX-XXXX-XXXX-XXXX")
        hw_uuid: str
OUTPUT: is_valid: bool

BEGIN
  // Strip prefix and dashes
  raw ← license_key.replace("DREW-", "").replace("-", "")

  // Decode base32 to get the embedded HMAC fragment
  TRY
    key_bytes ← base32_decode(raw)
  CATCH DecodeError
    RETURN false
  END TRY

  // Recompute expected HMAC
  message ← hw_uuid.encode("utf-8")
  expected ← hmac_sha256(SECRET_KEY, message)[:16]  // first 16 bytes

  // Constant-time comparison to prevent timing attacks
  RETURN hmac.compare_digest(key_bytes, expected)
END
```

**Preconditions**:
- `license_key` is a non-empty string
- `hw_uuid` is a non-empty string
- `SECRET_KEY` is a compile-time constant (not user-supplied)

**Postconditions**:
- Returns `true` if and only if the key was generated for this exact `hw_uuid` using `SECRET_KEY`
- Comparison is constant-time (no early exit on mismatch)
- Never raises an exception (all errors return `false`)

---

### Checksum Computation

```pascal
ALGORITHM compute_checksum(data)
INPUT:  data: dict (license file fields)
OUTPUT: checksum: str (hex-encoded SHA-256)

BEGIN
  // Deterministic field ordering to prevent reordering attacks
  payload ← data.hw_uuid
           + "|" + data.trial_start
           + "|" + data.tier
           + "|" + (data.license_key OR "")
  RETURN sha256(payload.encode("utf-8")).hexdigest()
END
```

---

## Key Functions with Formal Specifications

### `LicenseManager.check_license()`

```python
def check_license(self) -> LicenseStatus
```

**Preconditions**:
- macOS system with `ioreg` available
- `~/.drewlinq/` is writable (or does not yet exist)

**Postconditions**:
- Returns `LicenseStatus` with `tier` in `{TRIAL, FREE, PREMIUM}`
- If `tier == TRIAL`: `0 < days_remaining <= 7`
- If `tier == FREE`: `days_remaining == 0`
- If `tier == PREMIUM`: `days_remaining == -1`
- Never raises; all I/O errors degrade gracefully to `FREE` tier

---

### `LicenseManager.activate(license_key)`

```python
def activate(self, license_key: str) -> ActivationResult
```

**Preconditions**:
- `license_key` is a non-empty string
- License file exists (trial or free state)

**Postconditions**:
- If key is valid: license file updated with `tier="premium"`, `license_key`, `activated_at`; returns `ActivationResult(success=True)`
- If key is invalid: license file unchanged; returns `ActivationResult(success=False, error=...)`
- Checksum is recomputed and written on success

---

### `FeatureGate.require(feature)`

```python
def require(self, feature: str) -> None
```

**Preconditions**:
- `feature` is a key in `FEATURE_TIERS`
- `LicenseManager` is initialized

**Postconditions**:
- If `FEATURE_TIERS[feature] == "free"`: always returns (no-op)
- If `FEATURE_TIERS[feature] == "premium"` and tier is `TRIAL` or `PREMIUM`: returns (no-op)
- If `FEATURE_TIERS[feature] == "premium"` and tier is `FREE`: raises `FeatureNotAvailableError`
- No side effects on license state

---

## Example Usage

### Startup Integration (`main.py`)

```python
from src.licensing.license_manager import LicenseManager
from src.licensing.feature_gate import FeatureGate

# After loading config, before starting the server:
license_mgr = LicenseManager()
status = license_mgr.check_license()

if status.tier == Tier.FREE:
    console.print("[bold red]⚠  TRIAL EXPIRED[/bold red] — Free tier active. Activate a license for full access.")
elif status.tier == Tier.TRIAL:
    console.print(f"[bold yellow]⚠  TRIAL MODE[/bold yellow] — {status.days_remaining} day(s) remaining.")

feature_gate = FeatureGate(license_mgr)

server = DiagnosticServer(
    config=cfg,
    bridge=bridge,
    dtc_reader=dtc_reader,
    live_stream=live_stream,
    simulated=usb.get_mode() == "simulated",
    license_manager=license_mgr,
    feature_gate=feature_gate,
)
```

### Feature Gate in a Flask Route

```python
@app.route("/api/dtcs/clear/active", methods=["POST"])
def api_clear_active():
    try:
        self._feature_gate.require("dtc_clear")
    except FeatureNotAvailableError:
        return jsonify({"error": "premium_required", "feature": "dtc_clear"}), 403

    ch = self._channel
    ok = self._dtc_reader.clear_active_dtcs(ch) if ch else self._simulated
    return jsonify({"success": bool(ok)})
```

### License Activation API

```python
@app.route("/api/license/activate", methods=["POST"])
def api_activate():
    key = request.json.get("license_key", "").strip()
    result = self._license_manager.activate(key)
    if result.success:
        return jsonify({"success": True, "tier": "premium"})
    return jsonify({"success": False, "error": result.error}), 400
```

### UI Locked Overlay (injected into HTML template)

```javascript
// Injected server-side: window.__LICENSE__ = { tier: "free", days_remaining: 0 }
const LICENSE = window.__LICENSE__;

function applyFeatureGating() {
  const premiumFeatures = document.querySelectorAll('[data-requires="premium"]');
  premiumFeatures.forEach(el => {
    if (LICENSE.tier === 'free') {
      el.disabled = true;
      el.title = 'Activate a license to unlock this feature';
      el.classList.add('locked');
    }
  });
}

// Trial banner
if (LICENSE.tier === 'trial') {
  showTrialBanner(LICENSE.days_remaining);
} else if (LICENSE.tier === 'free') {
  showExpiredBanner();
}
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions
of a system — essentially, a formal statement about what the system should do. Properties
serve as the bridge between human-readable specifications and machine-verifiable correctness
guarantees.*

### Property 1: Trial Lifecycle Correctness

*For any* valid Hardware UUID and any elapsed day count `d` in `[0, 6]`, calling
`check_license()` on a machine whose trial started `d` days ago SHALL return
`tier=TRIAL` and `days_remaining = 7 - d`. For any `d >= 7` with no license key present,
it SHALL return `tier=FREE` and `days_remaining = 0`.

**Validates: Requirements 1.2, 1.3, 1.4**

---

### Property 2: First-Launch File Integrity

*For any* valid Hardware UUID string, when `check_license()` is called and no License_File
exists, the newly created License_File SHALL contain `hw_uuid` equal to the current
Hardware UUID, a `trial_start` timestamp not in the future, `tier="trial"`, and a
`checksum` that passes `verify_checksum()`.

**Validates: Requirements 1.1, 4.1**

---

### Property 3: Graceful Degradation Under All Error Conditions

*For any* error condition during `check_license()` — including missing `ioreg`, unreadable
file, corrupt JSON, invalid checksum, or any unhandled exception — the function SHALL return
a LicenseStatus with `tier=FREE` and `days_remaining=0` without raising an exception.

**Validates: Requirements 1.5, 9.2, 9.4**

---

### Property 4: Activation Round-Trip

*For any* valid Hardware UUID, a key generated by `generate_license_key(uuid, secret)` SHALL
cause `activate(key)` to return `ActivationResult(success=True)`, and a subsequent
`check_license()` call SHALL return `tier=PREMIUM` and `days_remaining=-1`.

**Validates: Requirements 2.1, 2.3, 3.2**

---

### Property 5: Invalid Key Leaves License File Unchanged

*For any* string that is not a valid license key for the current Hardware UUID (including
malformed formats, keys for other machines, and random strings), calling `activate(key)`
SHALL return `ActivationResult(success=False)` and the License_File SHALL be byte-for-byte
identical to its state before the call.

**Validates: Requirements 2.2, 2.4, 9.3**

---

### Property 6: Key Non-Transferability

*For any* two distinct Hardware UUID strings `A` and `B`, a key generated by
`generate_license_key(A, secret)` SHALL be validated as `False` by
`validate_license_key(key, B, secret)`.

**Validates: Requirements 3.3**

---

### Property 7: Key Format Invariant

*For any* valid Hardware UUID string, the key produced by `generate_license_key(uuid, secret)`
SHALL match the pattern `DREW-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}`.

**Validates: Requirements 3.1**

---

### Property 8: Checksum Tamper Detection

*For any* valid License_File, any single-character mutation applied to the `hw_uuid`,
`trial_start`, `tier`, or `license_key` fields SHALL cause `verify_checksum()` to return
`False`, and `check_license()` SHALL return `tier=FREE`.

**Validates: Requirements 4.2, 4.3**

---

### Property 9: Machine Binding Enforcement

*For any* two distinct Hardware UUID strings `A` and `B`, a License_File written with
`hw_uuid=A` SHALL cause `check_license()` to return `tier=FREE` when executed on a machine
whose Hardware UUID is `B`.

**Validates: Requirements 4.4**

---

### Property 10: Feature Gate Access Control

*For any* feature name in `FEATURE_TIERS` and any Tier value:
- If the feature's required tier is `"free"`, `FeatureGate.require(feature)` SHALL NOT raise
  for any Tier.
- If the feature's required tier is `"premium"` and the current Tier is TRIAL or PREMIUM,
  `FeatureGate.require(feature)` SHALL NOT raise.
- If the feature's required tier is `"premium"` and the current Tier is FREE,
  `FeatureGate.require(feature)` SHALL raise `FeatureNotAvailableError`.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4**

---

### Property 11: UI License State Consistency

*For any* LicenseStatus returned by `LicenseManager.check_license()`, the `window.__LICENSE__`
object injected into the rendered HTML page SHALL contain `tier` and `days_remaining` values
that exactly match the LicenseStatus fields.

**Validates: Requirements 8.1, 8.6**

---

### Property 12: API License Response Completeness

*For any* current LicenseStatus, the response from `GET /api/license` SHALL be a valid JSON
object containing at minimum the fields `tier` (string), `days_remaining` (integer), and
`license_key` (string or null).

**Validates: Requirements 7.1**

---

## Error Handling

### Scenario 1: `ioreg` unavailable or returns unexpected output

**Condition**: Running on a non-macOS system or `ioreg` subprocess fails.
**Response**: `get_hardware_uuid()` returns a fallback UUID derived from `platform.node()` +
`uuid.getnode()` (MAC address). Logs a warning.
**Recovery**: System continues with the fallback UUID. Trial binding is weaker but functional.

### Scenario 2: License file corrupted (invalid JSON or bad checksum)

**Condition**: `~/.drewlinq/license.json` exists but fails JSON parsing or checksum verification.
**Response**: Log a warning. Treat as FREE tier for this session. Do NOT overwrite the file
automatically (preserve evidence of tampering).
**Recovery**: User can delete the file manually to restart the trial, or activate a license key.

### Scenario 3: License file from a different machine

**Condition**: `hw_uuid` in the file does not match the current machine's UUID.
**Response**: Return FREE tier. Log a debug message (not a warning, to avoid alarming legitimate
users who restored from a Time Machine backup).
**Recovery**: User activates a license key for the current machine.

### Scenario 4: Clock manipulation (system clock set back)

**Condition**: `trial_start` is in the future relative to `now_utc()`.
**Response**: Treat `elapsed_days` as 0 (not negative). Trial proceeds normally.
**Note**: Setting the clock forward to expire the trial early is not a concern — the user
would only be hurting themselves.

### Scenario 5: Invalid license key format submitted via UI

**Condition**: User submits a key that doesn't match `DREW-XXXX-XXXX-XXXX-XXXX` pattern or
fails base32 decoding.
**Response**: Return `ActivationResult(success=False, error="Invalid key format")` immediately,
without touching the license file.
**Recovery**: User re-enters the correct key.

---

## Testing Strategy

### Unit Testing Approach

Test `LicenseManager` in isolation by mocking:
- `subprocess.run` (for `ioreg` calls) → return a fixed UUID string
- `pathlib.Path.read_text` / `write_text` → use `tmp_path` fixtures
- `datetime.now(timezone.utc)` → use `freezegun` or monkeypatching

Key test cases:
- First launch creates a valid license file with correct checksum
- Trial expiry after 7 days returns FREE tier
- Trial with 3 days elapsed returns `days_remaining=4`
- Corrupted checksum returns FREE tier
- Mismatched `hw_uuid` returns FREE tier
- Valid HMAC key activates PREMIUM tier
- Invalid HMAC key returns error without modifying the file

### Property-Based Testing Approach

**Property Test Library**: `hypothesis`

Properties to test:
- `verify_hmac(generate_license_key(uuid, secret), uuid, secret)` is always `True`
  for any valid UUID string
- `verify_hmac(key, different_uuid, secret)` is always `False` when `different_uuid ≠ uuid`
- `compute_checksum(data) == compute_checksum(data)` (deterministic, no randomness)
- Any single-character mutation to `license_key`, `hw_uuid`, `trial_start`, or `tier`
  in the license file causes `verify_checksum()` to return `False`

### Integration Testing Approach

- Start `DiagnosticServer` with a `LicenseManager` in FREE tier; assert that
  `POST /api/dtcs/clear/active` returns HTTP 403
- Start with TRIAL tier; assert the same route returns HTTP 200
- Submit a valid key to `POST /api/license/activate`; assert tier upgrades to PREMIUM
  and subsequent premium routes return HTTP 200

---

## Performance Considerations

- `ioreg` subprocess is called once at startup and the result is cached in `LicenseManager._hw_uuid`.
  Subsequent calls to `get_current_tier()` read from memory only.
- License file reads are performed once at startup. The in-memory `LicenseStatus` is the
  authoritative state for the lifetime of the process.
- HMAC computation is O(1) with respect to feature count — it is only performed during
  `activate()` and the initial `check_license()`.

---

## Security Considerations

- **Secret key storage**: `SECRET_KEY` is embedded as a compile-time constant in
  `src/licensing/key_generator.py`. It is not stored in `config/settings.yaml` or any
  user-readable config file. For production, consider loading it from an environment variable
  or a compiled-in byte literal.
- **No network validation**: The system is intentionally offline-first. There is no license
  server to be DDoS'd or to cause false "license invalid" errors for paying customers.
- **Timing attack resistance**: All key comparisons use `hmac.compare_digest`.
- **No root required**: All file operations are in `~/.drewlinq/`, writable by the current user.
- **Threat model**: This system is designed to deter casual circumvention (deleting files,
  editing JSON). It is not designed to resist a determined reverse engineer with access to
  the Python source. For stronger protection, consider compiling to a binary with PyInstaller
  and obfuscating the secret key.

---

## Dependencies

| Dependency | Purpose | Already in requirements.txt? |
|---|---|---|
| `hmac` (stdlib) | HMAC-SHA256 key validation | Yes (stdlib) |
| `hashlib` (stdlib) | SHA-256 checksum | Yes (stdlib) |
| `base64` (stdlib) | Base32 key encoding | Yes (stdlib) |
| `subprocess` (stdlib) | `ioreg` Hardware UUID lookup | Yes (stdlib) |
| `pathlib` (stdlib) | License file I/O | Yes (stdlib) |
| `dataclasses` (stdlib) | `LicenseStatus`, `ActivationResult` | Yes (stdlib) |
| `hypothesis` | Property-based testing | No — add to `requirements.txt` |
| `freezegun` | Time mocking in tests | No — add to `requirements.txt` |

No new runtime dependencies are required. `hypothesis` and `freezegun` are test-only.
