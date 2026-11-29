"""Canonical normalization and tokenizer shared by ETL and search."""

import re
import unicodedata

import jieba

TOKEN = re.compile(r"[\w]+", re.UNICODE)


def clean(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


def tokens(value):
    normalized = clean(value).casefold()
    return sorted({
        part for segment in jieba.cut_for_search(normalized, HMM=False)
        for part in TOKEN.findall(segment)
        if any(char.isalnum() for char in part)
        and (len(part) > 1 or part.isascii())
    })
