"""
FeatureGate — declarative feature access control for the freemium/premium tiers.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.licensing.license_manager import LicenseManager

from src.licensing.license_manager import Tier

# ---------------------------------------------------------------------------
# Feature → required tier mapping
# ---------------------------------------------------------------------------

FEATURE_TIERS: dict[str, str] = {
    # FREE tier — always available
    "dtc_read":          "free",    # DM1/DM2 read
    "live_data_basic":   "free",    # RPM, coolant temp, speed, battery voltage
    "oem_profiles_view": "free",    # view OEM profile list

    # PREMIUM tier — trial or paid license required
    "dtc_clear":         "premium", # DM11/DM3 clear active/prev DTCs
    "live_data_full":    "premium", # all 20+ live parameters
    "ecm_flash":         "premium", # ECM firmware flashing
    "dpf_regen":         "premium", # DPF/regen reset commands
    "cylinder_cutout":   "premium", # cylinder cutout bi-directional test
    "bidir_tests":       "premium", # all other bi-directional test parameters
    "j1708_access":      "premium", # J1708 protocol access
    "export_logs":       "premium", # session log export
}


# ---------------------------------------------------------------------------
# Exception
# ---------------------------------------------------------------------------

class FeatureNotAvailableError(Exception):
    """Raised when a premium feature is accessed on the FREE tier."""

    def __init__(self, feature: str) -> None:
        self.feature = feature
        super().__init__(
            f"Feature '{feature}' requires a premium license. "
            "Activate a license key to unlock full access."
        )


# ---------------------------------------------------------------------------
# FeatureGate
# ---------------------------------------------------------------------------

class FeatureGate:
    """
    Enforces feature access based on the current license tier.

    Usage in a Flask route:
        try:
            self._feature_gate.require("dtc_clear")
        except FeatureNotAvailableError as e:
            return jsonify({"error": "premium_required", "feature": e.feature}), 403
    """

    def __init__(self, license_manager: "LicenseManager") -> None:
        self._lm = license_manager

    def check(self, feature: str) -> bool:
        """
        Return True if the current tier allows access to the feature.

        Args:
            feature: Feature name key from FEATURE_TIERS.

        Returns:
            True if allowed, False if blocked.
        """
        required = FEATURE_TIERS.get(feature, "premium")
        if required == "free":
            return True
        # premium feature — allowed on TRIAL or PREMIUM, blocked on FREE
        return self._lm.get_current_tier() != Tier.FREE

    def require(self, feature: str) -> None:
        """
        Assert that the current tier allows access to the feature.

        Args:
            feature: Feature name key from FEATURE_TIERS.

        Raises:
            FeatureNotAvailableError: If the feature requires premium and tier is FREE.
        """
        if not self.check(feature):
            raise FeatureNotAvailableError(feature)

    def get_feature_map(self) -> dict[str, str]:
        """Return a copy of the FEATURE_TIERS mapping."""
        return dict(FEATURE_TIERS)
