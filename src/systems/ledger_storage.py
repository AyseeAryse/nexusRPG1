"""Lossless, bounded-per-chunk packaging of historical postings in save files.

Logical journal version is unchanged. The engine still plays with an ordered
journal in memory; new saves store older pages compactly. Do not discard an
entry to achieve a smaller save. Decode legacy journal dictionaries as-is.
"""
import base64
import json
import zlib
from itertools import islice

from src.systems.economic_ledger import posted_row

PAGE = 256
MAX_PAGE_BYTES = 2_000_000
KEY = "packed_pages_zlib_v1"


def pack(journal):
    entries = journal.get("entries", {})
    if len(entries) <= PAGE:
        return journal
    pages = []
    it = iter(entries.items())
    for _ in range((len(entries) - 1) // PAGE):
        raw = json.dumps(list(islice(it, PAGE)), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_PAGE_BYTES:
            return journal  # Keep a legacy readable save rather than write an unreadable page.
        pages.append(base64.b64encode(zlib.compress(raw, level=3)).decode("ascii"))
    return {**journal, KEY: pages, "entries": dict(it)}


def unpack(journal):
    if KEY not in journal:
        if not journal.get("entries"):
            return journal
        return {**journal, "entries": {k: posted_row(v) for k, v in journal["entries"].items()}}
    entries = {}
    for page in journal[KEY]:
        compressed = base64.b64decode(page, validate=True)
        stream = zlib.decompressobj()
        raw = stream.decompress(compressed, MAX_PAGE_BYTES + 1)
        if len(raw) > MAX_PAGE_BYTES or not stream.eof or stream.unused_data:
            raise ValueError("Нарушен формат страницы экономического журнала")
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) != PAGE:
            raise ValueError("Неверный размер страницы экономического журнала")
        for key, entry in rows:
            if key != entry.get("id") or key in entries:
                raise ValueError("Повтор или неверный ID операции в экономическом журнале")
            entries[key] = posted_row(entry)
    for key, entry in journal["entries"].items():
        if key in entries:
            raise ValueError("Повтор операции в экономическом журнале")
        entries[key] = posted_row(entry)
    return {**{k: v for k, v in journal.items() if k != KEY}, "entries": entries}
