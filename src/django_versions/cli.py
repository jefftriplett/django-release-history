"""The django-versions command line."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table

from django_versions.config import console
from django_versions.db import TABLES, connect
from django_versions.releases import checkout, releases
from django_versions.reports import describe_change, resolve_version, values
from django_versions.scanning import scan

app = typer.Typer(
    help="Scan every Django release with django-probe and report what changed.",
    no_args_is_help=True,
    add_completion=False,
)


TableName = typer.Argument(
    help="global_settings, setting_counts, probe_counts or usage_counts"
)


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
        SELECT i.name, i.first_version, i.first_feature_release, i.last_version, i.removed
        FROM {table}_introduced i
        JOIN versions f ON f.version = i.first_version
        ORDER BY f.sort_key, i.name
        """
    )
    out = Table("first", "feature release", "name", "removed after", title=table)
    for name, first, feature, last, removed in rows:
        out.add_row(
            first, feature or "-", escape(name), f"[red]{last}[/]" if removed else ""
        )
    console.print(out)


@app.command("history")
def history_command(name: str) -> None:
    """First patch in each feature release that has NAME."""
    db = connect()
    out = Table("table", "series", "from", title=escape(name))
    for table, data_table in TABLES.items():
        # Straight off the (name_id, lo) key: each range starts at a release.
        rows = db.execute(
            f"""
            SELECT v.series, v.version
            FROM {data_table} d JOIN versions v ON v.sort_key = d.lo
            WHERE d.name_id = (SELECT id FROM names WHERE name = ?)
            ORDER BY d.lo
            """,
            (name,),
        ).fetchall()
        firsts: dict[str, str] = {}
        for series, version in rows:
            firsts.setdefault(series, version)
        rows = list(firsts.items())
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
    old, new = resolve_version(db, old), resolve_version(db, new)
    console.rule(f"[bold]Django {old} → {new}")

    for table in only or TABLES:
        check_table(table)
        before, after = values(db, table, old), values(db, table, new)
        added = sorted(after.keys() - before.keys())
        removed = sorted(before.keys() - after.keys())

        if table == "probe_counts":
            out = Table("probe", old, new, "change", title=table)
            for name in sorted(before.keys() | after.keys()):
                a, b = before.get(name, 0), after.get(name, 0)
                if a != b:
                    style = "green" if b > a else "red"
                    out.add_row(escape(name), str(a), str(b), f"[{style}]{b - a:+}[/]")
            if out.row_count:
                console.print(out)
            continue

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
