"""TXT file parser for hydrogen experiment data."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import pandas as pd

from config import (
    DATA_COLUMNS,
    DATA_ROW_PATTERN,
    ENCODING_CANDIDATES,
    METADATA_FIELDS,
    SEPARATOR_PATTERN,
)


@dataclass
class DataBlock:
    metadata: dict
    df: pd.DataFrame
    block_index: int
    raw_header: str
    warnings: list[str] = field(default_factory=list)
    is_auto_filtered: bool = False


def _detect_encoding(file_path: str | Path) -> str:
    """Detect file encoding by trying candidates and validating with data rows.

    Accepts the first encoding that successfully decodes the file AND
    finds at least one data row matching HH:MM:SS pattern.
    Does NOT require English "Time" keyword — pure Chinese headers and
    headerless files are both valid.
    """
    raw = Path(file_path).read_bytes()

    for enc in ENCODING_CANDIDATES:
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue

        if DATA_ROW_PATTERN.search(text) is not None:
            return enc

    raise ValueError(
        f"Cannot detect encoding for {file_path}. "
        f"Tried: {ENCODING_CANDIDATES}. Please specify encoding manually."
    )


def _split_blocks(text: str) -> list[str]:
    """Split text into raw blocks by **** separator lines."""
    lines = text.split("\n")
    blocks: list[str] = []
    current_block_lines: list[str] = []

    for line in lines:
        if SEPARATOR_PATTERN.match(line.strip()):
            if current_block_lines:
                blocks.append("\n".join(current_block_lines))
                current_block_lines = []
        else:
            current_block_lines.append(line)

    # Last block after final separator
    if current_block_lines:
        blocks.append("\n".join(current_block_lines))

    return blocks


def _parse_metadata(block_text: str) -> dict[str, str | None]:
    """Parse metadata from block header lines (before data rows)."""
    metadata: dict[str, str | None] = {key: None for key in METADATA_FIELDS}

    for line in block_text.split("\n"):
        # Stop at data row or table header
        if DATA_ROW_PATTERN.match(line.strip()):
            break

        # Try to split by ":"
        if ":" not in line:
            continue

        key_part, _, value_part = line.partition(":")
        key_part = key_part.strip()
        value_part = value_part.strip()

        if not key_part or not value_part:
            continue

        # Fuzzy match against known fields
        for field_key, keywords in METADATA_FIELDS.items():
            if any(kw in key_part for kw in keywords):
                metadata[field_key] = value_part
                break

    return metadata


def _parse_time(time_str: str) -> timedelta | None:
    """Parse HH:MM:SS time string to timedelta."""
    parts = time_str.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
        return timedelta(hours=h, minutes=m, seconds=s)
    except ValueError:
        return None


def elapsed_minutes_from_time_strings(time_strs: list[str] | pd.Series) -> list[float]:
    """Return elapsed minutes, carrying HH:MM:SS values across midnight."""
    parsed = [_parse_time(str(t)) for t in time_strs]
    first_valid = next((td for td in parsed if td is not None), None)
    if first_valid is None:
        return [float("nan")] * len(parsed)

    day_offset = timedelta(0)
    previous_raw: timedelta | None = None
    first_elapsed: timedelta | None = None
    elapsed_values: list[float] = []
    for raw_time in parsed:
        if raw_time is None:
            elapsed_values.append(float("nan"))
            continue
        if previous_raw is not None and raw_time < previous_raw:
            day_offset += timedelta(days=1)
        current_elapsed = raw_time + day_offset
        if first_elapsed is None:
            first_elapsed = current_elapsed
        elapsed_values.append((current_elapsed - first_elapsed).total_seconds() / 60)
        previous_raw = raw_time
    return elapsed_values


def _find_header_line(block_text: str) -> str:
    """Find the raw column header line (contains 'Time')."""
    for line in block_text.split("\n"):
        if "Time" in line and not DATA_ROW_PATTERN.match(line.strip()):
            return line.strip()
    return ""


def _parse_data_rows(
    block_text: str,
    column_map: dict[str, int] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Parse data rows from block text. Returns (DataFrame, warnings).

    ``column_map`` maps internal names to 0-based source-column positions.
    ``None`` uses the default positional layout (Time + 4 numeric columns:
    Temp_C, LP_bar, HP_bar, Reactor_C).
    """
    warnings: list[str] = []
    time_strs: list[str] = []
    data_rows: list[list[float]] = []
    raw_lines = block_text.split("\n")
    if column_map is None:
        numeric_columns = [
            ("Temp_C", 1),
            ("LP_bar", 2),
            ("HP_bar", 3),
            ("Reactor_C", 4),
        ]
    else:
        numeric_columns = [
            (name, column_map[name])
            for name in ("Temp_C", "LP_bar", "HP_bar", "Reactor_C")
        ]
    time_index = 0 if column_map is None else column_map["Time"]

    for line_no, line in enumerate(raw_lines, 1):
        stripped = line.strip()
        if not stripped:
            continue
        if not DATA_ROW_PATTERN.match(stripped):
            continue

        parts = stripped.split()
        if len(parts) != 5:
            warnings.append(
                f"Line {line_no}: expected 5 columns, got {len(parts)}. Skipped."
            )
            continue

        # Time column (HH:MM:SS), keep as string
        time_strs.append(parts[time_index])

        # Numeric columns in internal order
        row: list[float] = []
        for name, index in numeric_columns:
            try:
                val = parts[index]
            except IndexError:
                warnings.append(f"Line {line_no}: 缺少列 {name}. Set to NaN.")
                val = "nan"
            try:
                row.append(float(val))
            except ValueError:
                warnings.append(
                    f"Line {line_no}, col {name}: '{val}' is not a number. Set to NaN."
                )
                row.append(float("nan"))
        data_rows.append(row)

    if not data_rows:
        return pd.DataFrame(columns=DATA_COLUMNS), warnings

    df = pd.DataFrame(data_rows, columns=["Temp_C", "LP_bar", "HP_bar", "Reactor_C"])
    df.insert(0, "Time", time_strs)

    # Compute Time_min
    if _parse_time(time_strs[0]) is not None:
        df["Time_min"] = elapsed_minutes_from_time_strings(time_strs)
    else:
        warnings.append("Cannot parse first time value. Time_min set to NaN.")
        df["Time_min"] = float("nan")

    # Reorder columns to match DATA_COLUMNS
    df = df[["Time", "Time_min", "Temp_C", "LP_bar", "HP_bar", "Reactor_C"]]

    return df, warnings


def parse_txt(
    file_path: str | Path,
    encoding: str = "auto",
    profile: dict | None = None,
) -> list[DataBlock]:
    """Parse a hydrogen experiment TXT file into DataBlock list.

    Args:
        file_path: Path to the TXT file.
        encoding: "auto", "gbk", "utf-8", or "utf-8-sig".
        profile: Optional import profile dict (see import_profiles.py);
            when given, its ``columns`` mapping reorders the five source
            columns.  ``None`` keeps the default positional layout.

    Returns:
        List of DataBlock objects.
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    # Detect or use specified encoding
    if encoding == "auto":
        enc = _detect_encoding(file_path)
    else:
        enc = encoding

    text = file_path.read_text(encoding=enc)

    # Split into blocks
    raw_blocks = _split_blocks(text)

    blocks: list[DataBlock] = []
    for idx, raw_block in enumerate(raw_blocks):
        # Skip empty blocks
        if not raw_block.strip():
            continue

        metadata = _parse_metadata(raw_block)
        raw_header = _find_header_line(raw_block)
        column_map = None
        if profile is not None:
            from import_profiles import profile_to_column_map

            column_map = profile_to_column_map(profile)
        df, block_warnings = _parse_data_rows(raw_block, column_map)

        # Skip blocks with no data rows at all
        if df.empty:
            continue

        blocks.append(
            DataBlock(
                metadata=metadata,
                df=df,
                block_index=idx,
                raw_header=raw_header,
                warnings=block_warnings,
            )
        )

    # Re-index blocks sequentially
    for i, block in enumerate(blocks):
        block.block_index = i

    return blocks
