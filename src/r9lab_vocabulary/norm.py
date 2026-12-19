"""The one label normaliser that reconciliation and the label checks share."""

from __future__ import annotations

import re
import unicodedata

# Japanese dakuten and handakuten: combining marks that make a different letter (ガラス is not カラス).
VOICING_MARKS = frozenset({"\u3099", "\u309a"})
# Katakana ァ..ヶ and the iteration marks ヽヾ sit 0x60 above their hiragana.
KATAKANA_TO_HIRAGANA = {cp: cp - 0x60 for cp in (*range(0x30A1, 0x30F7), 0x30FD, 0x30FE)}


def norm(text: str) -> str:
    """`text` in lower case without accents, katakana as hiragana, each run of spaces and punctuation one space.

    Compatibility forms fold to their plain letter (full-width, half-width, ligatures). Accents are
    dropped (`föhn` is `fohn`), but the Japanese voicing marks stay, so `ガラス` is not `カラス`.
    Plurals are not folded: a lookup does not know the language.
    """
    folded = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    kept = "".join(ch for ch in folded if ch in VOICING_MARKS or not unicodedata.combining(ch))
    plain = unicodedata.normalize("NFC", kept).translate(KATAKANA_TO_HIRAGANA)
    return re.sub(r"[\W_]+", " ", plain).strip()
