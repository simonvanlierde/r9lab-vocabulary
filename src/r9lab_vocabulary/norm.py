"""The one label normaliser that reconciliation and the label checks share."""

from __future__ import annotations

import unicodedata

# Spacing dakuten and handakuten: NFKC turns them into a space plus the combining mark, which splits
# the word, so they become the combining marks first and compose with their kana.
SPACING_VOICING = str.maketrans({"\u309b": "\u3099", "\u309c": "\u309a"})
# Katakana ァ..ヶ and the iteration marks ヽヾ sit 0x60 above their hiragana.
KATAKANA_TO_HIRAGANA = {cp: cp - 0x60 for cp in (*range(0x30A1, 0x30F7), 0x30FD, 0x30FE)}


def norm(text: str) -> str:
    """`text` in lower case, Latin letters without accents, katakana as hiragana, split into words.

    The contract:

    - Compatibility forms fold to their plain letter (full-width, half-width, ligatures such as ﬁ).
    - A combining mark is dropped only when its base letter is Latin, so `föhn` is `fohn` and `año`
      is `ano`. Every other script keeps its marks: Cyrillic `мой` is not `мои`, Greek `άλφα` keeps
      its tonos, Devanagari keeps virama and nukta, Thai keeps its tone marks, and the Japanese
      voicing marks stay, so `ガラス` is not `カラス`. A spacing ゛ or ゜ composes with its kana.
    - Latin letters with no decomposition (æ, œ, ø, ł, đ) stay: they are letters, not a letter
      plus an accent, so `coeur` does not find `cœur`.
    - Katakana is read as hiragana.
    - Each run of characters that are not letters, digits or marks is one space, none at either end.

    Plurals are not folded: a lookup does not know the language.
    """
    nfkc = unicodedata.normalize("NFKC", text.translate(SPACING_VOICING)).casefold()
    kept, latin_base = [], False
    for ch in unicodedata.normalize("NFKD", nfkc):
        if not unicodedata.combining(ch):
            latin_base = unicodedata.name(ch, "").startswith("LATIN ")
        elif latin_base:
            continue
        kept.append(ch)
    plain = unicodedata.normalize("NFC", "".join(kept)).translate(KATAKANA_TO_HIRAGANA)
    words = "".join(ch if ch.isalnum() or unicodedata.category(ch).startswith("M") else " " for ch in plain)
    return " ".join(words.split())
