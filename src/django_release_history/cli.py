"""The django-release-history command line."""

from __future__ import annotations

import sqlite3
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table

from django_release_history.config import DATABASE, console
from django_release_history.db import SCHEMA_VERSION, TABLES, check_integrity, connect
from django_release_history.releases import checkout, releases
from django_release_history.reports import (
    describe_change,
    spans,
    values,
)
from django_release_history.scanning import scan
from django_release_history.versioning import resolve_version

app = typer.Typer(
    help="Scan every Django release with django-probe and report what changed.",
    no_args_is_help=True,
    add_completion=False,
)


TableName = typer.Argument(help="global_settings, settings_used, probes or usage")


@app.command("check-db")
def check_db_command() -> None:
    """Check SQLite and the stored history ranges for corruption."""
    if not DATABASE.is_file():
        console.print("[red]Database not found; run `just build` first.[/]")
        raise typer.Exit(1)
    db = sqlite3.connect(f"{DATABASE.as_uri()}?mode=ro", uri=True)
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            console.print(f"[red]Expected schema {SCHEMA_VERSION}, found {version}.[/]")
            raise typer.Exit(1)
        errors = check_integrity(db)
    finally:
        db.close()
    if errors:
        for error in errors:
            console.print(f"[red]{escape(error)}[/]")
        raise typer.Exit(1)
    console.print("Database integrity checks passed.")


def check_table(table: str) -> str:
    if table not in TABLES:
        raise typer.BadParameter(f"choose from {', '.join(TABLES)}")
    return table


@app.command("checkout")
def checkout_command(
    series: Annotated[
        list[str] | None, typer.Argument(help="limit to these, e.g. 5.2 dev")
    ] = None,
) -> None:
    """Create or update ./repos/<major.minor>."""
    checkout(series or [])


@app.command("scan")
def scan_command(
    versions: Annotated[
        list[str] | None, typer.Argument(help="limit to these, e.g. 5.2 or 5.2.18")
    ] = None,
    force: Annotated[bool, typer.Option(help="rescan unchanged commits")] = False,
) -> None:
    """Scan releases into the database."""
    scan(versions or [], force)


@app.command("versions")
def versions_command() -> None:
    """List each feature release and its patch tags."""
    table = Table("series", "releases", "first", "newest")
    for series, items in releases().items():
        table.add_row(series, str(len(items)), items[0].tag, items[-1].tag)
    console.print(table)


@app.command("introduced")
def introduced_command(
    table: Annotated[str, TableName] = "global_settings",
) -> None:
    """First version each name appears in."""
    check_table(table)
    rows = connect().execute(
        f"""
        SELECT i.name, i.first_version, i.first_feature_release, i.removed_in
        FROM {table}_introduced i
        JOIN versions f ON f.version = i.first_version
        ORDER BY f.sort_key, i.name
        """
    )
    out = Table("first", "feature release", "name", "removed in", title=table)
    for name, first, feature, removed_in in rows:
        out.add_row(
            first,
            feature or "-",
            escape(name),
            f"[red]{removed_in}[/]" if removed_in else "",
        )
    console.print(out)


@app.command("find")
def find_command(
    name: str,
    version: Annotated[
        str | None, typer.Option(help="also say whether it's in this version")
    ] = None,
) -> None:
    """When NAME was added and removed, in every table that has it."""
    db = connect()
    label = dict(db.execute("SELECT sort_key, version FROM versions"))
    keys = sorted(label)
    version_key = None
    out = Table("table", "added in", "removed in", "present", title=escape(name))
    if version:
        try:
            version = resolve_version(db, version)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        version_key = next(key for key, value in label.items() if value == version)
        out.add_column(version)
    for table, data_table in TABLES.items():
        stretches = spans(db, data_table, name)
        for index, (lo, hi) in enumerate(stretches):
            removed_in = next((label[key] for key in keys if key > hi), "")
            row = [
                table if index == 0 else "",
                label[lo],
                f"[red]{removed_in}[/]" if removed_in else "",
                f"{label[lo]} … {label[hi]}" if lo != hi else label[lo],
            ]
            if version_key is not None:
                row.append("[green]yes[/]" if lo <= version_key <= hi else "")
            out.add_row(*row)
        if stretches:
            out.add_section()
    if not out.row_count:
        console.print(f"[yellow]{escape(name)} isn't in any scanned version.[/]")
        raise typer.Exit(1)
    console.print(out)


@app.command("history")
def history_command(name: str) -> None:
    """First patch in each feature release that has NAME."""
    db = connect()
    out = Table("table", "series", "from", title=escape(name))
    for table in TABLES:
        rows = db.execute(
            f"SELECT series, first_version FROM {table}_by_series "
            "WHERE name = ? ORDER BY sort_key",
            (name,),
        ).fetchall()
        for index, (series, first) in enumerate(rows):
            out.add_row(table if index == 0 else "", series, first)
        if rows:
            out.add_section()
    if not out.row_count:
        console.print(f"[yellow]{escape(name)} isn't in any scanned version.[/]")
        raise typer.Exit(1)
    console.print(out)


@app.command("diff")
def diff_command(
    old: Annotated[str, typer.Argument(help="e.g. 5.2, 5.2.18")],
    new: Annotated[str, typer.Argument(help="e.g. 6.0 or dev")],
    only: Annotated[
        list[str] | None, typer.Option("--table", help="limit to these tables")
    ] = None,
) -> None:
    """What was added, removed or changed between two versions."""
    db = connect()
    try:
        old, new = resolve_version(db, old), resolve_version(db, new)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    console.rule(f"[bold]Django {old} → {new}")

    for table in only or TABLES:
        check_table(table)
        before, after = values(db, table, old), values(db, table, new)
        added = sorted(after.keys() - before.keys())
        removed = sorted(before.keys() - after.keys())

        out = Table("", "name", "detail", title=table)
        for name in added:
            detail = str(after[name]) if table == "global_settings" else ""
            out.add_row("[green]+[/]", escape(name), escape(detail))
        for name in removed:
            out.add_row("[red]-[/]", escape(name), "")
        if table == "global_settings":
            for name in sorted(before.keys() & after.keys()):
                if before[name] != after[name]:
                    out.add_row(
                        "[yellow]~[/]",
                        escape(name),
                        describe_change(before[name], after[name]),
                    )
        if out.row_count:
            console.print(out)
        else:
            console.print(f"[dim]{table}: no changes[/]")
