"""Excel writer — one sheet per DataBlock with metadata header + data table."""

from __future__ import annotations

from collections.abc import Hashable
import re
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, Alignment

from config import DATA_COLUMNS, DISPLAY_COLUMNS, INVALID_SHEET_CHARS, MAX_SHEET_NAME_LEN, PLOT_CATEGORIES
from formula_engine import FormulaEngine
from parser import DataBlock


def _sanitize_sheet_name(name: str, max_len: int = MAX_SHEET_NAME_LEN) -> str:
    """Remove illegal Excel sheet name characters and truncate."""
    cleaned = re.sub(INVALID_SHEET_CHARS, "", name)
    if not cleaned:
        cleaned = "Sheet"
    return cleaned[:max_len]


def _make_unique_names(
    names: list[str], max_len: int = MAX_SHEET_NAME_LEN
) -> list[str]:
    """Ensure sheet names are unique by appending _2, _3, etc.

    Truncates base before appending suffix so result always <= max_len.
    """
    seen: dict[str, int] = {}
    result: list[str] = []
    for raw_name in names:
        base = _sanitize_sheet_name(raw_name, max_len=max_len)
        count = seen.get(base, 0) + 1
        seen[base] = count
        if count == 1:
            result.append(base)
        else:
            suffix = f"_{count}"
            result.append(f"{base[: max_len - len(suffix)]}{suffix}")
    return result


def _sheet_base_name(block: DataBlock) -> str:
    explicit_name = block.metadata.get("_sheet_name")
    if explicit_name:
        return str(explicit_name)

    source_stem = block.metadata.get("_source_stem")
    if source_stem:
        return str(source_stem)

    sample = block.metadata.get("sample_name") or "unnamed"
    return f"{sample}_B{block.block_index}"


def _sheet_names_for_blocks(blocks: list[DataBlock]) -> list[str]:
    return _make_unique_names([_sheet_base_name(block) for block in blocks])


def _fit_result_key(block: DataBlock) -> Hashable:
    return block.metadata.get("_fit_key") or block.block_index


def _params_for_block(params: dict[str, str] | None, block: DataBlock) -> dict[str, str]:
    block_params = dict(params or {})
    mass_value = block.metadata.get("_export_mass_mg")
    if mass_value not in (None, ""):
        block_params["MASS"] = str(mass_value)
    return block_params


# Metadata field labels (Chinese)
_METADATA_LABELS = {
    "sample_name": "样品名",
    "mass_mg": "质量(mg)",
    "grinding": "研磨信息",
    "reaction_level": "反应级数",
    "valve_status": "阀门状态",
    "experiment_date": "实验日期",
}


def write_to_excel(
    blocks: list[DataBlock],
    output_path: str | Path,
    category: str | None = None,
    formula_engine: FormulaEngine | None = None,
    display_columns: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
) -> None:
    """Write selected DataBlocks to an Excel file.

    Args:
        blocks: DataBlocks to write (caller-selected, no implicit filtering).
        output_path: Output .xlsx file path.
        category: Formula category name (applied via formula_engine if provided).
        formula_engine: FormulaEngine instance for computing derived columns.
        display_columns: ASCII->Chinese column name mapping. Defaults to DISPLAY_COLUMNS.
    """
    output_path = Path(output_path)
    if display_columns is None:
        display_columns = DISPLAY_COLUMNS

    wb = Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    # Prepare sheet names
    sheet_names = _sheet_names_for_blocks(blocks)

    for block, sheet_name in zip(blocks, sheet_names):
        ws = wb.create_sheet(title=sheet_name)
        block_params = _params_for_block(params, block)

        # Apply formulas if engine and category provided
        if formula_engine and category:
            result = formula_engine.apply(block.df, category, params=block_params)
            df = result.df
            block.warnings.extend(result.warnings)
        else:
            df = block.df

        # Filter columns based on category's "columns" field
        if category and category in PLOT_CATEGORIES:
            keep_cols = PLOT_CATEGORIES[category].get("columns")
            if keep_cols:
                df = df[[c for c in keep_cols if c in df.columns]]

        # Row 1: column headers (Chinese)
        bold_font = Font(bold=True)
        for col_idx, col_name in enumerate(df.columns, start=1):
            display_name = display_columns.get(col_name, col_name)
            cell = ws.cell(row=1, column=col_idx, value=display_name)
            cell.font = bold_font
            cell.alignment = Alignment(horizontal="center")

        # Row 2+: data
        for row_offset, (_, row) in enumerate(df.iterrows()):
            for col_idx, value in enumerate(row, start=1):
                cell = ws.cell(row=2 + row_offset, column=col_idx)
                if pd.isna(value):
                    cell.value = None
                else:
                    cell.value = value

        # Formula display columns (after data columns)
        if category and category in PLOT_CATEGORIES:
            formulas = PLOT_CATEGORIES[category].get("formulas", [])
            # Find E and F formulas (first two non-sum formulas)
            formula_list = [f for f in formulas if f["target_col"] != "H2_total_wt"]
            data_col_count = len(df.columns)
            for i, f in enumerate(formula_list[:2]):
                col_idx = data_col_count + 1 + i
                # Replace {MASS} placeholder for display
                expr = f["expression"]
                if block_params:
                    for key, val in block_params.items():
                        expr = expr.replace(f"{{{key}}}", str(val))
                ws.cell(row=1, column=col_idx, value=f["description"])
                ws.cell(row=1, column=col_idx).font = bold_font
                ws.cell(row=2, column=col_idx, value=expr)

    wb.save(str(output_path))


def append_fit_parameters_to_excel(
    blocks: list[DataBlock],
    output_path: str | Path,
    fit_tables: dict[Hashable, list[tuple[str, str]]],
    fitted_y_values: dict[Hashable, list[float]] | None = None,
    fitted_x_values: dict[Hashable, list[float]] | None = None,
    fitted_x_header: str = "\u62df\u5408\u65f6\u95f4(min)",
    fitted_y_header: str = "拟合后放氢量",
) -> None:
    """Append Origin fit results to each matching worksheet.

    The parameter table is written as two new columns, followed by one fitted
    dehydrogenation column when fitted y values are provided.
    """
    output_path = Path(output_path)
    fitted_y_values = fitted_y_values or {}
    fitted_x_values = fitted_x_values or {}
    if not output_path.exists() or (not fit_tables and not fitted_y_values and not fitted_x_values):
        return

    wb = load_workbook(str(output_path))
    sheet_names = _sheet_names_for_blocks(blocks)

    bold_font = Font(bold=True)
    center = Alignment(horizontal="center")
    for block, sheet_name in zip(blocks, sheet_names):
        result_key = _fit_result_key(block)
        table = fit_tables.get(result_key)
        fitted_x = fitted_x_values.get(result_key)
        fitted_y = fitted_y_values.get(result_key)
        if (not table and not fitted_y and not fitted_x) or sheet_name not in wb.sheetnames:
            continue

        ws = wb[sheet_name]
        start_col = ws.max_column + 1
        next_col = start_col
        if table:
            ws.cell(row=1, column=next_col, value="拟合参数")
            ws.cell(row=1, column=next_col + 1, value="拟合结果")
            ws.cell(row=1, column=next_col).font = bold_font
            ws.cell(row=1, column=next_col + 1).font = bold_font
            ws.cell(row=1, column=next_col).alignment = center
            ws.cell(row=1, column=next_col + 1).alignment = center

            for row_idx, (name, value) in enumerate(table, start=2):
                ws.cell(row=row_idx, column=next_col, value=name)
                ws.cell(row=row_idx, column=next_col + 1, value=value)
            next_col += 2

        if fitted_x:
            ws.cell(row=1, column=next_col, value=fitted_x_header)
            ws.cell(row=1, column=next_col).font = bold_font
            ws.cell(row=1, column=next_col).alignment = center
            for row_idx, value in enumerate(fitted_x, start=2):
                ws.cell(row=row_idx, column=next_col, value=value)
            next_col += 1

        if fitted_y:
            ws.cell(row=1, column=next_col, value=fitted_y_header)
            ws.cell(row=1, column=next_col).font = bold_font
            ws.cell(row=1, column=next_col).alignment = center
            for row_idx, value in enumerate(fitted_y, start=2):
                ws.cell(row=row_idx, column=next_col, value=value)

    wb.save(str(output_path))
    wb.close()
