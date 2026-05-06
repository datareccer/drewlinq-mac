"""
LicenseManager — single source of truth for trial/freemium/premium state.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton

License file: ~/.drewlinq/license.json
Tiers: TRIAL (7-day full access) → FREE (read-only) → PREMIUM (paid key)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import platform
import re
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

log = logging.getLogger("drewlinq")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_LICENSE_DIR  = Path.home() / ".drewlinq"
_LICENSE_FILE = _LICENSE_DIR / "license.json"
_TRIAL_DAYS   = 7
_SCHEMA_VERSION = 1

# HMAC secret — embedded at compile time.
# In production, load from an env var or obfuscated byte literal.
_SECRET_KEY = b"DrewLinqMacBridge-DigitalDamage-2026-SecretKey-v1"

# ---------------------------------------------------------------------------
# Enums and dataclasses
# ---------------------------------------------------------------------------

class Tier(str, Enum):
    TRIAL   = "trial"    # 7-day full access from first launch
    FREE    = "free"     # trial expired, limited features only
    PREMIUM = "premium"  # valid license key, full access


@dataclass
class LicenseStatus:
    tier: Tier
    days_remaining: int          # 0 = expired, -1 = unlimited (premium)
    trial_start: Optional[datetime]
    license_key: Optional[str]   # masked in API responses
    hardware_uuid: str           # masked in API responses
    activated_at: Optional[datetime]


@dataclass
class ActivationResult:
    success: bool
    error: Optional[str] = field(default=None)


# ---------------------------------------------------------------------------
# LicenseManager
# ---------------------------------------------------------------------------

class LicenseManager:
    """
    Manages the DrewLinq trial and license state.

    Reads/writes ~/.drewlinq/license.json, binds the trial to the macOS
    Hardware UUID, and validates license keys via HMAC-SHA256.
    """

    def __init__(self) -> None:
        self._hw_uuid: Optional[str] = None   # cached after first ioreg call
        self._status: Optional[LicenseStatus] = None

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def check_license(self) -> LicenseStatus:
        """
        Read and validate the license file, returning the current LicenseStatus.

        Never raises — all errors degrade gracefully to FREE tier.
        """
        try:
            hw_uuid = self._get_hardware_uuid()
            status  = self._load_and_validate(hw_uuid)
            self._status = status
            return status
        except Exception as exc:
            log.error(f"check_license() unexpected error: {exc}")
            fallback = self._free_status(self._hw_uuid or "unknown")
            self._status = fallback
            return fallback

    def activate(self, license_key: str) -> ActivationResult:
        """
        Attempt to activate a license key.

        Returns ActivationResult(success=True) on success, or
        ActivationResult(success=False, error=...) on failure.
        Never raises.
        """
        try:
            # Format check
            pattern = r"^DREW-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}$"
            if not re.match(pattern, license_key.strip().upper()):
                return ActivationResult(success=False, error="Invalid key format")

            key = license_key.strip().upper()
            hw_uuid = self._get_hardware_uuid()

            if not self._verify_hmac(key, hw_uuid):
                return ActivationResult(success=False, error="Invalid license key")

            # Write updated license file
            now_str = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            data = self._read_raw_file() or {}
            data["tier"]         = Tier.PREMIUM.value
            data["license_key"]  = key
            data["activated_at"] = now_str
            data["hw_uuid"]      = hw_uuid
            if "trial_start" not in data:
                data["trial_start"] = now_str
            data["schema_version"] = _SCHEMA_VERSION
            data["checksum"] = self._compute_checksum(
                data["hw_uuid"],
                data["trial_start"],
                data["tier"],
                data["license_key"],
            )
            self._write_file(data)

            # Update in-memory status
            self._status = LicenseStatus(
                tier=Tier.PREMIUM,
                days_remaining=-1,
                trial_start=None,
                license_key=key,
                hardware_uuid=hw_uuid,
                activated_at=datetime.now(timezone.utc),
            )
            log.info("License activated — PREMIUM tier unlocked.")
            return ActivationResult(success=True)

        except Exception as exc:
            log.error(f"activate() unexpected error: {exc}")
            return ActivationResult(success=False, error="Internal error")

    def get_current_tier(self) -> Tier:
        """Return the current tier from the in-memory cache."""
        if self._status is None:
            self.check_license()
        return self._status.tier  # type: ignore[union-attr]

    def get_days_remaining(self) -> int:
        """Return days remaining (-1 = unlimited for PREMIUM, 0 = expired)."""
        if self._status is None:
            self.check_license()
        return self._status.days_remaining  # type: ignore[union-attr]

    def get_status_dict(self) -> dict:
        """Return a safe dict for the /api/license JSON response."""
        if self._status is None:
            self.check_license()
        s = self._status
        masked_key = None
        if s.license_key:
            masked_key = "****-****-****-" + s.license_key[-4:]
        masked_uuid = "****" if s.hardware_uuid else "unknown"
        return {
            "tier":           s.tier.value,
            "days_remaining": s.days_remaining,
            "license_key":    masked_key,
            "hardware_uuid":  masked_uuid,
            "activated_at":   s.activated_at.isoformat() if s.activated_at else None,
            "trial_start":    s.trial_start.isoformat() if s.trial_start else None,
        }

    # -----------------------------------------------------------------------
    # Hardware UUID
    # -----------------------------------------------------------------------

    def _get_hardware_uuid(self) -> str:
        """
        Return the macOS Hardware UUID, cached after first call.

        Falls back to a platform-derived identifier if ioreg is unavailable.
        """
        if self._hw_uuid is not None:
            return self._hw_uuid

        try:
            result = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            match = re.search(
                r'"IOPlatformUUID"\s*=\s*"([0-9A-F-]{36})"',
                result.stdout,
                re.IGNORECASE,
            )
            if match:
                self._hw_uuid = match.group(1).upper()
                return self._hw_uuid
        except Exception as exc:
            log.warning(f"ioreg unavailable, using fallback UUID: {exc}")

        # Fallback: derive from hostname + MAC address
        fallback = hashlib.sha256(
            f"{platform.node()}-{uuid.getnode()}".encode()
        ).hexdigest()[:36]
        # Format as UUID-like string
        self._hw_uuid = (
            f"{fallback[0:8]}-{fallback[8:12]}-"
            f"{fallback[12:16]}-{fallback[16:20]}-{fallback[20:32]}"
        ).upper()
        log.warning(f"Using fallback hardware identifier (not macOS Hardware UUID).")
        return self._hw_uuid

    # -----------------------------------------------------------------------
    # Checksum
    # -----------------------------------------------------------------------

    @staticmethod
    def _compute_checksum(
        hw_uuid: str,
        trial_start: str,
        tier: str,
        license_key: Optional[str],
    ) -> str:
        """SHA-256 checksum over the four mutable license fields."""
        payload = f"{hw_uuid}|{trial_start}|{tier}|{license_key or ''}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _verify_checksum(data: dict) -> bool:
        """Return True if the stored checksum matches the recomputed value."""
        try:
            expected = LicenseManager._compute_checksum(
                data.get("hw_uuid", ""),
                data.get("trial_start", ""),
                data.get("tier", ""),
                data.get("license_key"),
            )
            return hmac.compare_digest(expected, data.get("checksum", ""))
        except Exception:
            return False

    # -----------------------------------------------------------------------
    # HMAC key validation
    # -----------------------------------------------------------------------

    @staticmethod
    def _verify_hmac(license_key: str, hw_uuid: str) -> bool:
        """
        Validate a license key against the current Hardware UUID.

        Keys are base32-encoded HMAC-SHA256 fragments generated by key_generator.py.
        """
        try:
            raw = license_key.replace("DREW-", "").replace("-", "")
            # Pad to multiple of 8 for base32
            padding = (8 - len(raw) % 8) % 8
            key_bytes = base64.b32decode(raw + "=" * padding)
            expected = hmac.new(
                _SECRET_KEY,
                hw_uuid.encode("utf-8"),
                hashlib.sha256,
            ).digest()[:16]
            return hmac.compare_digest(key_bytes, expected)
        except Exception:
            return False

    # -----------------------------------------------------------------------
    # File I/O
    # -----------------------------------------------------------------------

    def _load_and_validate(self, hw_uuid: str) -> LicenseStatus:
        """Core license check logic — reads file and returns appropriate status."""
        if not _LICENSE_FILE.exists():
            return self._create_trial_file(hw_uuid)

        # Read file
        data = self._read_raw_file()
        if data is None:
            log.warning("License file is corrupt (invalid JSON) — returning FREE tier.")
            return self._free_status(hw_uuid)

        # Checksum tamper detection
        if not self._verify_checksum(data):
            log.warning("License file checksum mismatch — returning FREE tier.")
            return self._free_status(hw_uuid)

        # Machine binding
        if data.get("hw_uuid", "").upper() != hw_uuid.upper():
            log.debug("License file hw_uuid mismatch — returning FREE tier.")
            return self._free_status(hw_uuid)

        # Premium key path
        stored_key = data.get("license_key")
        if stored_key and self._verify_hmac(stored_key, hw_uuid):
            activated_at = self._parse_dt(data.get("activated_at"))
            return LicenseStatus(
                tier=Tier.PREMIUM,
                days_remaining=-1,
                trial_start=self._parse_dt(data.get("trial_start")),
                license_key=stored_key,
                hardware_uuid=hw_uuid,
                activated_at=activated_at,
            )

        # Trial path
        trial_start = self._parse_dt(data.get("trial_start"))
        if trial_start is None:
            log.warning("License file missing trial_start — returning FREE tier.")
            return self._free_status(hw_uuid)

        now = datetime.now(timezone.utc)
        elapsed_days = max(0, (now - trial_start).days)

        if elapsed_days < _TRIAL_DAYS:
            return LicenseStatus(
                tier=Tier.TRIAL,
                days_remaining=_TRIAL_DAYS - elapsed_days,
                trial_start=trial_start,
                license_key=None,
                hardware_uuid=hw_uuid,
                activated_at=None,
            )

        return self._free_status(hw_uuid, trial_start=trial_start)

    def _create_trial_file(self, hw_uuid: str) -> LicenseStatus:
        """Create a fresh license file on first launch and return TRIAL status."""
        now_str = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        data = {
            "schema_version": _SCHEMA_VERSION,
            "hw_uuid":        hw_uuid,
            "trial_start":    now_str,
            "tier":           Tier.TRIAL.value,
            "license_key":    None,
            "activated_at":   None,
        }
        data["checksum"] = self._compute_checksum(
            hw_uuid, now_str, Tier.TRIAL.value, None
        )
        self._write_file(data)
        log.info(f"First launch — trial started. {_TRIAL_DAYS} days remaining.")
        return LicenseStatus(
            tier=Tier.TRIAL,
            days_remaining=_TRIAL_DAYS,
            trial_start=datetime.now(timezone.utc),
            license_key=None,
            hardware_uuid=hw_uuid,
            activated_at=None,
        )

    def _read_raw_file(self) -> Optional[dict]:
        """Read and JSON-parse the license file. Returns None on any error."""
        try:
            return json.loads(_LICENSE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write_file(self, data: dict) -> None:
        """Write the license file, creating the directory if needed."""
        _LICENSE_DIR.mkdir(parents=True, exist_ok=True)
        _LICENSE_FILE.write_text(
            json.dumps(data, indent=2, default=str),
            encoding="utf-8",
        )

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    @staticmethod
    def _free_status(
        hw_uuid: str,
        trial_start: Optional[datetime] = None,
    ) -> LicenseStatus:
        return LicenseStatus(
            tier=Tier.FREE,
            days_remaining=0,
            trial_start=trial_start,
            license_key=None,
            hardware_uuid=hw_uuid,
            activated_at=None,
        )

    @staticmethod
    def _parse_dt(value: Optional[str]) -> Optional[datetime]:
        """Parse an ISO-8601 UTC string to a timezone-aware datetime."""
        if not value:
            return None
        try:
            # Handle both 'Z' suffix and '+00:00'
            normalized = value.replace("Z", "+00:00")
            return datetime.fromisoformat(normalized)
        except Exception:
            return None
