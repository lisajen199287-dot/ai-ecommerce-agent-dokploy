"""Lossless word boundaries for literal e-commerce entity spans."""
import re
# Latin words, exact decimal spellings, single Han/other symbols. Whitespace is
# omitted as tokens but offsets always refer to the untouched original string.
TOKENS=re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[’'-][A-Za-zÀ-ÖØ-öø-ÿ]+)*|\d+(?:,\d{3})*(?:\.\d+)?|[\u3400-\u9fff]|\S")
def split_words(text,lower=False):
    for match in TOKENS.finditer(text):yield match.group().lower() if lower else match.group(),match.start(),match.end()
