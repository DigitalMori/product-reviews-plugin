"""Plugin configuration read from the store ``extra_settings`` (SRP: parsing only, no I/O)."""

from dataclasses import dataclass
from typing import Any, Mapping

AUTO_PUBLISH_KEY = "product_reviews_auto_publish"
REQUIRE_PURCHASE_KEY = "product_reviews_require_purchase"
REQUEST_DELAY_KEY = "product_reviews_request_delay_days"
REQUEST_CONSENT_KEY = "product_reviews_request_requires_consent"


def _as_bool(value: Any, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high)


@dataclass(frozen=True)
class ReviewConfig:
    auto_publish: bool = False      # False: every review waits in the moderation queue
    require_purchase: bool = True   # True: only customers who bought the product can review it
    request_delay_days: int = 7     # days after shipping before the review request email; 0 turns the emails off
    request_requires_consent: bool = True  # True: only customers who agreed to marketing email are written to

    @classmethod
    def from_settings(cls, extra: Mapping[str, Any]) -> "ReviewConfig":
        return cls(
            auto_publish=_as_bool(extra.get(AUTO_PUBLISH_KEY), False),
            require_purchase=_as_bool(extra.get(REQUIRE_PURCHASE_KEY), True),
            request_delay_days=_bounded_int(extra.get(REQUEST_DELAY_KEY), 7, 0, 60),
            request_requires_consent=_as_bool(extra.get(REQUEST_CONSENT_KEY), True),
        )
