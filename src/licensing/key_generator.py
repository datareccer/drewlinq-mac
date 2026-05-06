"""
License key generator — developer/vendor utility.
NOT shipped in the production app bundle.

Usage (from project root):
    python -m src.licensing.key_generator <hardware_uuid>

DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import sys

# Must match the secret in license_manager.py
_SECRET_KEY = b"DrewLinqMacBridge-DigitalDamage-2026-SecretKey-v1"

_KEY_PATTERN = re.compile(
    r"^DREW-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}$"
)


def generate_license_key(hardware_uuid: str, secret: bytes = _SECRET_KEY) -> str:
    """
    Generate a hardware-bound license key for the given UUID.

    Format: DREW-XXXX-XXXX-XXXX-XXXX  (base32-encoded HMAC-SHA256 fragment)

    Args:
        hardware_uuid: The macOS Hardware UUID (from ioreg).
        secret:        HMAC secret key bytes.

    Returns:
        License key string in DREW-XXXX-XXXX-XXXX-XXXX format.
    """
    digest = hmac.new(
        secret,
        hardware_uuid.encode("utf-8"),
        hashlib.sha256,
    ).digest()[:16]  # 16 bytes = 128 bits

    # Base32-encode, strip padding, uppercase
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=")

    # Split into four 4-char groups (16 base32 chars total from 10 bytes,
    # but we have 16 bytes → 26 base32 chars; take first 16)
    encoded = encoded[:16]
    groups = [encoded[i:i+4] for i in range(0, 16, 4)]
    return "DREW-" + "-".join(groups)


def validate_license_key(
    key: str,
    hardware_uuid: str,
    secret: bytes = _SECRET_KEY,
) -> bool:
    """
    Validate a license key against a Hardware UUID.

    Args:
        key:           License key string (DREW-XXXX-XXXX-XXXX-XXXX).
        hardware_uuid: The macOS Hardware UUID to validate against.
        secret:        HMAC secret key bytes.

    Returns:
        True if the key is valid for this UUID, False otherwise.
        Never raises.
    """
    try:
        normalized = key.strip().upper()
        raw = normalized.replace("DREW-", "").replace("-", "")

        # Pad to multiple of 8 for base32 decoding
        padding = (8 - len(raw) % 8) % 8
        key_bytes = base64.b32decode(raw + "=" * padding)

        expected = hmac.new(
            secret,
            hardware_uuid.encode("utf-8"),
            hashlib.sha256,
        ).digest()[:16]

        return hmac.compare_digest(key_bytes, expected)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# CLI entry point (developer use only)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.licensing.key_generator <hardware_uuid>")
        print()
        print("Example:")
        print("  python -m src.licensing.key_generator 'A1B2C3D4-E5F6-7890-ABCD-EF1234567890'")
        sys.exit(1)

    hw_uuid = sys.argv[1].strip().upper()
    key = generate_license_key(hw_uuid)
    print(f"\nHardware UUID : {hw_uuid}")
    print(f"License Key   : {key}")
    print(f"Valid         : {validate_license_key(key, hw_uuid)}")
    print()
