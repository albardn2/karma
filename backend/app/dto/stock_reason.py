from enum import Enum


class StockReason(str, Enum):
    """Why stock was lost or found. Set on counts and write-offs only."""
    DAMAGED = "damaged"
    EXPIRED = "expired"
    SAMPLE_OR_GIFT = "sample_or_gift"
    FAILED_BATCH = "failed_batch"
    THEFT_OR_MISSING = "theft_or_missing"
    ENTRY_MISTAKE = "entry_mistake"
    UNKNOWN = "unknown"
