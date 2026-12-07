"""
Two-track category tree — single source of truth for:
  1. Django model choices (CATEGORY_CHOICES, SUBCATEGORY_CHOICES)
  2. AI triage prompt generation (structured data with urgency ranges)
  3. Form rendering (grouped by track)
  4. Scope validation (General IT requires client contract)

Track 1: Product Support — universal, available to ALL users.
Track 2: General IT — contract-dependent, only for CLIENT-tier orgs
         whose client_profile includes general IT support.
"""

from tickets.constants.urgency import Urgency

# ─────────────────────────────────────────────────────────────────────
# CATEGORY_TREE: the master data structure
# ─────────────────────────────────────────────────────────────────────

CATEGORY_TREE: dict[str, dict] = {
    # ── Track 1: Product Support (universal) ─────────────────────

    "product_bug": {
        "label": "Bug / Error Report",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "ui_frontend": {
                "label": "UI / Frontend",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "backend_api": {
                "label": "Backend / API",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "data_corruption": {
                "label": "Data Corruption",
                "urgency_range": (Urgency.HIGH, Urgency.CRITICAL),
            },
            "crash_freeze": {
                "label": "Crash / Freeze",
                "urgency_range": (Urgency.HIGH, Urgency.CRITICAL),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "product_feature_request": {
        "label": "Feature Request",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "new_feature": {
                "label": "New Feature",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "enhancement": {
                "label": "Enhancement / Improvement",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "integration": {
                "label": "Integration Request",
                "urgency_range": (Urgency.LOW, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "product_howto": {
        "label": "How-To / Usage Question",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "getting_started": {
                "label": "Getting Started",
                "urgency_range": (Urgency.LOW, Urgency.LOW),
            },
            "configuration": {
                "label": "Configuration & Settings",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "workflow": {
                "label": "Workflow / Best Practices",
                "urgency_range": (Urgency.LOW, Urgency.LOW),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "product_account_access": {
        "label": "Account & Access",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "login_issues": {
                "label": "Login / Authentication Issues",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "permissions": {
                "label": "Permissions / Roles",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "account_setup": {
                "label": "Account Setup / Onboarding",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "product_data_reporting": {
        "label": "Data & Reporting",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "incorrect_data": {
                "label": "Incorrect / Missing Data",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "report_generation": {
                "label": "Report Generation Issues",
                "urgency_range": (Urgency.LOW, Urgency.HIGH),
            },
            "export_import": {
                "label": "Export / Import",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "product_performance": {
        "label": "Performance & Speed",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "slow_loading": {
                "label": "Slow Loading / Timeouts",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "outage": {
                "label": "Service Outage",
                "urgency_range": (Urgency.HIGH, Urgency.CRITICAL),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "product_integration": {
        "label": "Integrations & API",
        "track": "product",
        "scope_required": False,
        "subcategories": {
            "api_issues": {
                "label": "API Errors / Connectivity",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "third_party_sync": {
                "label": "Third-Party Sync Issues",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "webhook_issues": {
                "label": "Webhook / Notification Failures",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },

    # ── Track 2: General IT (contract-dependent) ─────────────────────

    "hardware": {
        "label": "Hardware",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "workstation_devices": {
                "label": "Workstation Devices",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "printing_scanning": {
                "label": "Printing & Scanning",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "peripherals": {
                "label": "Peripherals (Monitor, Keyboard, etc.)",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "mobile_devices": {
                "label": "Mobile Devices",
                "urgency_range": (Urgency.LOW, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "network": {
        "label": "Network & Connectivity",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "internet_connectivity": {
                "label": "Internet Connectivity",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "vpn_remote": {
                "label": "VPN / Remote Access",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "wifi_lan": {
                "label": "Wi-Fi / LAN",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "dns_routing": {
                "label": "DNS / Routing Issues",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "software_3p": {
        "label": "Third-Party Software",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "installation": {
                "label": "Installation / Updates",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "licensing": {
                "label": "Licensing / Activation",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "compatibility": {
                "label": "Compatibility Issues",
                "urgency_range": (Urgency.LOW, Urgency.HIGH),
            },
            "crashes": {
                "label": "Crashes / Errors",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "email_comms": {
        "label": "Email & Communications",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "email_delivery": {
                "label": "Email Delivery / Sending Issues",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "calendar_scheduling": {
                "label": "Calendar & Scheduling",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "teams_slack": {
                "label": "Teams / Slack / Chat",
                "urgency_range": (Urgency.LOW, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "security": {
        "label": "Security",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "malware_virus": {
                "label": "Malware / Virus",
                "urgency_range": (Urgency.HIGH, Urgency.CRITICAL),
            },
            "phishing": {
                "label": "Phishing / Social Engineering",
                "urgency_range": (Urgency.HIGH, Urgency.CRITICAL),
            },
            "data_breach": {
                "label": "Suspected Data Breach",
                "urgency_range": (Urgency.CRITICAL, Urgency.CRITICAL),
            },
            "access_control": {
                "label": "Access Control / Permissions",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "account_access_general": {
        "label": "Account & Access (General IT)",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "password_reset": {
                "label": "Password Reset",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "account_lockout": {
                "label": "Account Lockout",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "new_user_setup": {
                "label": "New User Setup",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "offboarding": {
                "label": "User Offboarding / Deactivation",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "domain_mgmt": {
        "label": "Domain & Hosting",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "dns_records": {
                "label": "DNS Records Management",
                "urgency_range": (Urgency.MEDIUM, Urgency.HIGH),
            },
            "ssl_certificates": {
                "label": "SSL Certificates",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "hosting_server": {
                "label": "Hosting / Server Issues",
                "urgency_range": (Urgency.MEDIUM, Urgency.CRITICAL),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
    "other": {
        "label": "Other / General Inquiry",
        "track": "general_it",
        "scope_required": True,
        "subcategories": {
            "general": {
                "label": "General Question",
                "urgency_range": (Urgency.LOW, Urgency.LOW),
            },
            "procurement": {
                "label": "Procurement / Purchasing",
                "urgency_range": (Urgency.LOW, Urgency.MEDIUM),
            },
            "other": {
                "label": "Other",
                "urgency_range": (Urgency.MEDIUM, Urgency.MEDIUM),
            },
        },
    },
}


# ─────────────────────────────────────────────────────────────────────
# Derived Django choices (auto-generated from the tree)
# ─────────────────────────────────────────────────────────────────────

CATEGORY_CHOICES: list[tuple[str, str]] = [
    (key, cat["label"]) for key, cat in CATEGORY_TREE.items()
]

SUBCATEGORY_CHOICES: list[tuple[str, str]] = [
    (sub_key, sub["label"])
    for cat in CATEGORY_TREE.values()
    for sub_key, sub in cat["subcategories"].items()
]


# ─────────────────────────────────────────────────────────────────────
# Helper functions
# ─────────────────────────────────────────────────────────────────────

def get_subcategories_for_category(category_key: str) -> dict[str, dict]:
    """Return the subcategories dict for a given category key."""
    cat = CATEGORY_TREE.get(category_key)
    if cat is None:
        return {}
    return cat["subcategories"]


def get_subcategory_choices_for_category(
    category_key: str,
) -> list[tuple[str, str]]:
    """Return Django-style choices for subcategories of a given category."""
    subs = get_subcategories_for_category(category_key)
    return [(k, v["label"]) for k, v in subs.items()]


def get_urgency_bounds(
    category_key: str, subcategory_key: str
) -> tuple[Urgency, Urgency] | None:
    """
    Return (min_urgency, max_urgency) for a category+subcategory pair.
    Returns None if the keys are invalid.
    """
    cat = CATEGORY_TREE.get(category_key)
    if cat is None:
        return None
    sub = cat["subcategories"].get(subcategory_key)
    if sub is None:
        return None
    return sub["urgency_range"]


def is_scope_required(category_key: str) -> bool:
    """Return True if this category requires a client contract (General IT)."""
    cat = CATEGORY_TREE.get(category_key)
    if cat is None:
        return False
    return cat.get("scope_required", False)


def get_categories_by_track(track: str) -> dict[str, dict]:
    """Return all categories belonging to a given track."""
    return {
        key: cat
        for key, cat in CATEGORY_TREE.items()
        if cat["track"] == track
    }
