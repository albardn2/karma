"""Card codes as a USB RFID reader types them."""
from typing import Optional

RFID_CODE_MAX_LENGTH = 128


def normalize_rfid_code(raw: Optional[str]) -> Optional[str]:
    """The stored form of a card code, or None for "no card".

    Readers type the code followed by Enter, and a form can pick up the
    surrounding whitespace, so it is stripped. Anything else unprintable means
    the input did not come from a card.
    """
    if raw is None:
        return None
    code = raw.strip()
    if not code:
        return None
    if len(code) > RFID_CODE_MAX_LENGTH:
        raise ValueError(f"card code must be at most {RFID_CODE_MAX_LENGTH} characters")
    if not code.isprintable():
        raise ValueError("card code contains unprintable characters")
    return code
