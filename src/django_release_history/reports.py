"""Helpers for the diff report."""

from __future__ import annotations

import ast
import sqlite3

import typer
from rich.markup import escape


def _items(source: str) -> list[str] | None:
    """Element sources of a list, tuple, set or dict literal, else None."""
    try:
        node = ast.parse(source, mode="eval").body
    except SyntaxError:
        return None
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [ast.unparse(element) for element in node.elts]
    if isinstance(node, ast.Dict):
        return [
            f"{ast.unparse(k) if k else '**'}: {ast.unparse(v)}"
            for k, v in zip(node.keys, node.values, strict=True)
        ]
    return None


def describe_change(before: str, after: str, short: int = 60) -> str:
    """``a → b`` for short values; only the added/removed items for long ones."""
    if len(before) <= short and len(after) <= short:
        return escape(f"{before} → {after}")
    old_items, new_items = _items(before), _items(after)
    if old_items is None or new_items is None:
        return escape(f"{before[:short]}… → {after[:short]}…")
    lines = [f"[green]+ {escape(i)}[/]" for i in new_items if i not in old_items]
    lines += [f"[red]- {escape(i)}[/]" for i in old_items if i not in new_items]
    return "\n".join(lines) or "reordered"


def resolve_version(db: sqlite3.Connection, value: str) -> str:
    """Accept 5.2 (meaning 5.2.0), 5.2.18 or dev."""
    candidates = [value, f"{value}.0"]
    for candidate in candidates:
        if db.execute(
            "SELECT 1 FROM versions WHERE version = ?", (candidate,)
        ).fetchone():
            return candidate
    raise typer.BadParameter(f"{value} hasn't been scanned")


def values(db: sqlite3.Connection, table: str, version: str) -> dict[str, object]:
    """Name -> default value (global_settings) or None, for one version."""
    column = "default_value" if table == "global_settings" else "NULL"
    return dict(
        db.execute(f"SELECT name, {column} FROM {table} WHERE version = ?", (version,))
    )


def spans(db: sqlite3.Connection, data_table: str, name: str) -> list[tuple[int, int]]:
    """(first, last) sort_keys of each unbroken stretch of releases with NAME.

    Stored ranges also end where a default changes, so neighbouring ranges are
    merged when nothing was scanned between them.
    """
    keys = [key for (key,) in db.execute("SELECT sort_key FROM versions ORDER BY 1")]
    position = {key: index for index, key in enumerate(keys)}
    merged: list[list[int]] = []
    for lo, hi in db.execute(
        f"SELECT lo, hi FROM {data_table} "
        "WHERE name_id = (SELECT id FROM names WHERE name = ?) ORDER BY lo",
        (name,),
    ):
        if merged and position[lo] == position[merged[-1][1]] + 1:
            merged[-1][1] = hi
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]
