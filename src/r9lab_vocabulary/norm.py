"""The one label normaliser that reconciliation and the label checks share."""

from __future__ import annotations

import re
import unicodedata


def norm(text: str) -> str:
    """`text` in Unicode NFKC, folded to lower case, with each run of spaces and punctuation as one space."""
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()
