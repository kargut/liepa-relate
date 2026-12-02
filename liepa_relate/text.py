"""Text folding for search.

Standard library only.
"""

from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    """Lower-case a text and remove its diacritics: 'Ģipškartona' gives 'gipskartona'.

    The text is decomposed with Unicode normalization form NFD and the
    combining marks are dropped. Punctuation, digits and spaces stay as they
    are. Product.search_text is stored folded, and a text compared with it
    has to be folded the same way.
    """
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
