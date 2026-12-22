"""Read verified ITH SQL catalogue as text (never execute its DDL)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class TableSchema:
    columns: tuple[str, ...]
    primary_key: tuple[str, ...]


def parse_schema(path: Path) -> dict[str, TableSchema]:
    text = path.read_text(encoding="utf-8-sig")
    tables: dict[str, TableSchema] = {}
    for name, block in re.findall(r"CREATE\s+TABLE\s+`?(\w+)`?\s*\((.*?)\n\);", text, flags=re.I | re.S):
        columns = tuple(re.findall(r"^\s*`([^`]+)`\s+", block, flags=re.M))
        pk = re.search(r"PRIMARY\s+KEY\s*\(([^)]+)\)", block, flags=re.I)
        primary = tuple(re.findall(r"`([^`]+)`", pk.group(1))) if pk else ()
        if not columns or not primary or not set(primary) <= set(columns):
            raise ValueError(f"Missing or invalid schema for {name}")
        tables[name.casefold()] = TableSchema(columns, primary)
    renamed = {}
    for original, published in re.findall(r"RENAME\s+TABLE\s+`?(\w+)`?\s+TO\s+`?(\w+)`?\s*;", text, flags=re.I):
        if original.casefold() not in tables:
            raise ValueError(f"Unknown catalogue table {original}")
        renamed[published.upper()] = tables[original.casefold()]
    if not renamed:
        raise ValueError("No published-table mappings found in the ITH SQL catalogue")
    return renamed


def detect_delimiter(path: Path, expected: tuple[str, ...]) -> str:
    """Only accept a dialect whose parsed header matches the trusted schema."""
    canonical = {x.strip().casefold() for x in expected}
    matches = []
    counts = {}
    # A header fits in one physical line; limiting read prevents accidentally
    # slurping a multi-GB CSV if its newline convention is wrong.
    with path.open("rb") as f:
        line = f.readline(256 * 1024)
    try:
        header = line.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: header is not valid UTF-8; need encoding inspection") from exc
    for delimiter in (";", ",", "\t", "|"):
        try:
            columns = next(csv.reader([header], delimiter=delimiter, strict=True))
        except (csv.Error, StopIteration):
            counts[repr(delimiter)] = "parse error"
            continue
        normalized = [x.strip().casefold() for x in columns]
        counts[repr(delimiter)] = len(normalized)
        if len(normalized) == len(expected) and set(normalized) == canonical:
            matches.append(delimiter)
    if len(matches) != 1:
        raise ValueError(
            f"{path.name}: could not uniquely match CSV header to schema "
            f"({len(expected)} columns); candidate widths {counts}. "
            "Inspect only the CSV header; do not bypass validation."
        )
    return matches[0]
