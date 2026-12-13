"""The xlsx files that people fill in: writing them, and reading them back with checks."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

_HEADER = PatternFill("solid", fgColor="1F3864")
_TO_FILL = PatternFill("solid", fgColor="FFF2CC")


@dataclass
class Column:
    name: str
    width: int = 14
    fill: bool = False  # the person fills this column
    choices: Sequence[Any] | None = None
    choices_by: tuple[str, dict[str, Sequence[Any]]] | None = None  # column that decides, its lists
    optional: bool = False  # may stay empty (comments)
    values: list[Any] = field(default_factory=list)


class AlreadyFilled(SystemExit):
    pass


def pdf_link(item: dict[str, Any]) -> str:
    page = f"#page={item['page']}" if item["page"] else ""
    return f"../data/raw/{item['doc_file'].replace(' ', '%20')}{page}"


def write_sheet(path: Path, columns: list[Column], notes: list[str], force: bool = False) -> None:
    """One sheet with the items and one with the instructions. Refuses to replace a file that
    somebody has already worked on."""
    if path.exists() and not force:
        raise AlreadyFilled(f"{path} exists and may hold somebody's work; use --force to write it again")
    book = Workbook()
    sheet = book.active
    sheet.title = "items"
    n = max(len(c.values) for c in columns)
    choices_sheet, place = None, 0
    for col, column in enumerate(columns, 1):
        letter = get_column_letter(col)
        head = sheet.cell(1, col, column.name)
        head.font, head.fill = Font(bold=True, color="FFFFFF"), _HEADER
        head.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.column_dimensions[letter].width = column.width
        for row, value in enumerate(column.values, 2):
            cell = sheet.cell(row, col)
            if isinstance(value, str) and value.startswith("formula:"):
                cell.value = value.removeprefix("formula:")
            elif isinstance(value, str) and value.startswith("../data/raw/"):
                cell.value, cell.hyperlink = "PDF", value
                cell.font = Font(color="0563C1", underline="single")
            elif isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32000]
                cell.data_type = "s"  # an exercise that starts with "=" is text, not a formula
            else:
                cell.value = value
        for row in range(2, n + 2):
            cell = sheet.cell(row, col)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if column.fill:
                cell.fill = _TO_FILL
        lists: dict[str | None, Sequence[Any]] = {None: column.choices} if column.choices else {}
        if column.choices_by:
            decides, lists = next(c.values for c in columns if c.name == column.choices_by[0]), column.choices_by[1]
        for key, choices in lists.items():
            if choices_sheet is None:
                choices_sheet = book.create_sheet("choices")
            place += 1
            for row, choice in enumerate(choices, 1):
                choices_sheet.cell(row, place, choice)
            ref = f"choices!${get_column_letter(place)}$1:${get_column_letter(place)}${len(choices)}"
            rule = DataValidation(type="list", formula1=ref, allow_blank=True, showErrorMessage=True)
            rule.error, rule.errorTitle = "Pick a value from the list", column.name
            sheet.add_data_validation(rule)
            if key is None:
                rule.add(f"{letter}2:{letter}{n + 1}")
            for row in range(2, n + 2):
                if key is not None and decides[row - 2] == key:
                    rule.add(f"{letter}{row}")
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{n + 1}"
    if choices_sheet is not None:
        choices_sheet.sheet_state = "hidden"
    info = book.create_sheet("instructions", 0)
    info.column_dimensions["A"].width = 110
    for row, note in enumerate(notes, 1):
        info.cell(row, 1, note).alignment = Alignment(wrap_text=True, vertical="top")
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)


def read_sheet(path: Path, columns: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a filled file. `columns` maps each column that must be filled to its allowed
    values (a dict of lists when they depend on the subject of the row); an empty or unknown value stops with the list of cells to correct."""
    if not path.exists():
        raise SystemExit(f"{path} does not exist")
    sheet = load_workbook(path, data_only=True)["items"]
    header = [c.value for c in sheet[1]]
    rows, problems = [], []
    for n, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
        row = dict(zip(header, values))
        if row.get("id") is None and row.get("pair") is None:
            continue
        for name, allowed in columns.items():
            value = row.get(name)
            if isinstance(value, str):
                value = value.strip()
                value = int(value) if value.isdigit() else value
            elif isinstance(value, float) and value.is_integer():
                value = int(value)
            row[name] = value
            if value is None or value == "":
                problems.append(f"row {n}: {name} is empty")
            elif allowed is not None and value not in (allowed[row["subject"]] if isinstance(allowed, dict) else allowed):
                problems.append(f"row {n}: {name} = {value!r} is not allowed")
        rows.append(row)
    if problems:
        shown = "\n  ".join(problems)
        raise SystemExit(f"{path.name}: {len(problems)} cells to correct\n  {shown}")
    return rows
