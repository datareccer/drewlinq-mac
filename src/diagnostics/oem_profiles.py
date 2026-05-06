"""
OEM engine platform configurations for diesel diagnostic targeting.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

from typing import Optional

# ---------------------------------------------------------------------------
# OEM Profiles
# ---------------------------------------------------------------------------

OEM_PROFILES: dict = {

    "CAT": {
        "name": "Caterpillar",
        "manufacturer": "Caterpillar Inc.",
        "engine_models": [
            "C7", "C9", "C10", "C12", "C13", "C15", "C18",
            "3406", "3406E", "3406C", "3412", "3456",
            "3512", "3516", "C27", "C32",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939", "J1708"],
        "dtc_format": "J1939",
        "component_id_keywords": ["CAT", "CATERPILLAR", "3406", "C-15", "C15", "C13"],
        "notes": (
            "CAT ECMs typically broadcast on SA=0x00. "
            "Pre-ACERT engines (3406E, 3406C) use J1708 primarily. "
            "ACERT and later engines use J1939. "
            "CAT ET service tool required for full bi-directional."
        ),
    },

    "CUMMINS": {
        "name": "Cummins",
        "manufacturer": "Cummins Inc.",
        "engine_models": [
            "ISB", "ISC", "ISL", "ISM", "ISX", "ISX15",
            "QSB", "QSC", "QSL", "QSM", "QSX",
            "X15", "X12", "B6.7", "L9",
            "N14", "M11", "L10",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939", "J1708"],
        "dtc_format": "J1939",
        "component_id_keywords": ["CUMMINS", "ISX", "ISB", "ISC", "ISL", "ISM", "QSK", "X15"],
        "notes": (
            "Cummins INSITE required for full access. "
            "ISX/X15 GHG17+ may run at 500 kbps with some chassis. "
            "Older N14/M11 engines use J1708 exclusively."
        ),
    },

    "DETROIT": {
        "name": "Detroit Diesel",
        "manufacturer": "Detroit Diesel Corporation (Mercedes-Benz)",
        "engine_models": [
            "DD13", "DD15", "DD16",
            "Series 60", "Series 50",
            "MBE4000", "MBE900",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939", "J1708"],
        "dtc_format": "J1939",
        "component_id_keywords": [
            "DETROIT", "DDC", "DD13", "DD15", "DD16",
            "SERIES60", "SERIES 60", "MBE",
        ],
        "notes": (
            "GHG17+ Detroit DD engines (2017+) may operate at 500 kbps on some chassis networks. "
            "Series 60 with DDEC IV/V uses J1708/J1587. "
            "Detroit Diesel Diagnostic Link (DDDL) required for bi-directional tests. "
            "OBD port baud rate auto-detection recommended."
        ),
        "ghg17_bitrate": 500000,
    },

    "PACCAR": {
        "name": "PACCAR",
        "manufacturer": "PACCAR Inc.",
        "engine_models": [
            "MX-11", "MX-13",
            "PX-6", "PX-7", "PX-8", "PX-9",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939"],
        "dtc_format": "J1939",
        "component_id_keywords": ["PACCAR", "MX-13", "MX-11", "MX13", "MX11", "KENWORTH", "PETERBILT"],
        "notes": (
            "PACCAR MX engines are used in Kenworth and Peterbilt trucks. "
            "DAVIE4 service tool required for advanced functions. "
            "MX-11/MX-13 GHG17+ use standard 250 kbps J1939."
        ),
    },

    "VOLVO": {
        "name": "Volvo Trucks",
        "manufacturer": "Volvo Group",
        "engine_models": [
            "D11", "D13", "D13K", "D16",
            "D7", "D11K", "D16K",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939", "ISO15765"],
        "dtc_format": "J1939",
        "component_id_keywords": ["VOLVO", "D13", "D11", "D16"],
        "notes": (
            "Volvo VCADS/VCADS Pro / PTT required for full diagnostics. "
            "GHG17+ Volvo D13K may run 500 kbps on some data buses. "
            "Volvo and Mack share the same engine architecture (post-2011 joint development)."
        ),
        "ghg17_bitrate": 500000,
    },

    "MACK": {
        "name": "Mack Trucks",
        "manufacturer": "Mack Trucks Inc. (Volvo Group)",
        "engine_models": [
            "MP7", "MP8", "MP10",
            "E7", "E6",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939", "J1708"],
        "dtc_format": "J1939",
        "component_id_keywords": ["MACK", "MP7", "MP8", "MP10", "E-TECH"],
        "notes": (
            "Modern Mack MP7/MP8/MP10 share Volvo D11/D13/D16 architecture. "
            "PTT (Premium Tech Tool) or JPRO required for bi-directional. "
            "Older E7/E6 use J1708."
        ),
    },

    "INTERNATIONAL": {
        "name": "International (Navistar)",
        "manufacturer": "International Truck and Engine Corporation (Navistar)",
        "engine_models": [
            "A26", "N13",
            "MaxxForce DT", "MaxxForce 7", "MaxxForce 9",
            "MaxxForce 10", "MaxxForce 11", "MaxxForce 13",
            "DT466", "HT530", "VT365",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939", "J1708"],
        "dtc_format": "J1939",
        "component_id_keywords": [
            "NAVISTAR", "INTERNATIONAL", "MAXXFORCE", "A26", "N13",
            "DT466", "HT530",
        ],
        "notes": (
            "International EST (Electronic Service Tool) required for full access. "
            "MaxxForce engines (2008-2014) have known EGR/emissions issues. "
            "A26/N13 are Cummins-sourced for 2017+ trucks."
        ),
    },

    "JOHN_DEERE": {
        "name": "John Deere",
        "manufacturer": "Deere & Company",
        "engine_models": [
            "PowerTech Plus",
            "PowerTech PSS",
            "PowerTech PSX",
            "4045", "6068", "6090",
            "FT4 4.5L", "FT4 6.8L",
            "Stage V 4.5L", "Stage V 6.8L",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01, 0x21],
        "supported_protocols": ["J1939"],
        "dtc_format": "J1939",
        "component_id_keywords": [
            "JOHN DEERE", "JOHNDEERE", "DEERE", "JD", "POWERTECH",
        ],
        "notes": (
            "John Deere Service Advisor required for full diagnostics. "
            "Agricultural and construction equipment typically runs 250 kbps J1939. "
            "SA=0x21 used on some generator/industrial applications."
        ),
    },

    "AGCO": {
        "name": "AGCO",
        "manufacturer": "AGCO Corporation",
        "engine_models": [
            "Challenger MT700", "Challenger MT800",
            "Fendt 700", "Fendt 800", "Fendt 900", "Fendt 1000",
            "Massey Ferguson 7700", "Massey Ferguson 8700",
            "Valtra N", "Valtra S", "Valtra T",
            "AGCO Power 4.4", "AGCO Power 6.6", "AGCO Power 8.4",
        ],
        "can_bitrate": 250000,
        "source_addresses": [0x00, 0x01],
        "supported_protocols": ["J1939"],
        "dtc_format": "J1939",
        "component_id_keywords": [
            "AGCO", "CHALLENGER", "FENDT", "MASSEY", "VALTRA", "AGCO POWER",
        ],
        "notes": (
            "AGCO brands (Challenger, Fendt, Massey Ferguson, Valtra) share AGCO Power engine platforms. "
            "AGCO ET or brand-specific tools required for full bi-directional. "
            "Fendt tractors are particularly ISOBUS/J1939 compliant."
        ),
    },
}


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def get_profile(engine_family: str) -> dict:
    """
    Retrieve an OEM profile by engine family key.

    Args:
        engine_family: Key string (e.g., "CAT", "CUMMINS", "DETROIT").

    Returns:
        Profile dict, or empty dict if not found.
    """
    return OEM_PROFILES.get(engine_family.upper(), {})


def list_profiles() -> list:
    """
    Return a list of all available OEM profile keys.

    Returns:
        List of strings like ["CAT", "CUMMINS", "DETROIT", ...].
    """
    return sorted(OEM_PROFILES.keys())


def detect_engine_family(sa: int, component_id: str) -> Optional[str]:
    """
    Attempt to guess the engine family from the source address and component ID string.

    The Component ID PGN (65259 / 0xFEEB) broadcasts a text string identifying
    the engine make/model/serial. We scan known keywords to match a profile.

    Args:
        sa:           J1939 source address (not heavily used here, reserved for future).
        component_id: Component ID string from PGN 65259.

    Returns:
        Engine family key string (e.g., "CUMMINS"), or None if not detected.
    """
    if not component_id:
        return None

    upper = component_id.upper()

    for family, profile in OEM_PROFILES.items():
        keywords = profile.get("component_id_keywords", [])
        for kw in keywords:
            if kw.upper() in upper:
                return family

    return None


def get_recommended_bitrate(engine_family: str, model_year: Optional[int] = None) -> int:
    """
    Return the recommended CAN bitrate for a given engine family and model year.

    Some GHG17+ (2017+) engines may communicate at 500 kbps on proprietary
    networks, though the J1939 OBD port is typically still 250 kbps.

    Args:
        engine_family: OEM profile key.
        model_year:    Optional model year integer.

    Returns:
        Bitrate integer (250000 or 500000).
    """
    profile = get_profile(engine_family)
    if not profile:
        return 250000

    if model_year is not None and model_year >= 2017:
        ghg17_rate = profile.get("ghg17_bitrate")
        if ghg17_rate:
            return ghg17_rate

    return profile.get("can_bitrate", 250000)
