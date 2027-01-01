"""SQLite scalar helpers shared by database connections and search indexes.

This module is a leaf with standard-library dependencies only.  Keeping the CJK
bigram function here lets :mod:`media_library.database` register it on every
connection without importing :mod:`media_library.search_index`, which itself
depends on the database layer.
"""

from __future__ import annotations

import sqlite3

BIGRAM_SQL_FUNCTION = "ml_search_bigrams"


def is_cjk_char(char: str) -> bool:
    code = ord(char)
    return (
        0x3005 <= code <= 0x3007  # 々 〆 〇
        or 0x3040 <= code <= 0x30FF  # hiragana + katakana
        or 0x3400 <= code <= 0x4DBF  # CJK extension A
        or 0x4E00 <= code <= 0x9FFF  # CJK unified ideographs
        or 0xF900 <= code <= 0xFAFF  # CJK compatibility ideographs
    )


def is_cjk_bigram(token: str) -> bool:
    return len(token) == 2 and all(is_cjk_char(char) for char in token)


def bigram_tokens(text: str) -> str:
    """Return space separated overlapping bigrams of CJK runs in *text*."""
    if not text:
        return ""
    tokens: list[str] = []
    run: list[str] = []
    for char in text.casefold():
        if is_cjk_char(char):
            run.append(char)
            continue
        if len(run) >= 2:
            tokens.extend(run[index] + run[index + 1] for index in range(len(run) - 1))
        run.clear()
    if len(run) >= 2:
        tokens.extend(run[index] + run[index + 1] for index in range(len(run) - 1))
    return " ".join(tokens)


def register_sql_functions(connection: sqlite3.Connection) -> None:
    """Register the bigram SQL helper once per :class:`Database` connection."""
    connection.create_function(BIGRAM_SQL_FUNCTION, 1, bigram_tokens, deterministic=True)
