"""Protect input files and publish completed Excel workbooks only."""
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory


def target_path(folder: Path, name: str, sources: list[str]) -> Path:
    name = name.strip()
    if (not name.strip(". ") or name.endswith(".") or PureWindowsPath(name).is_reserved()
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)):
        raise ValueError("请输入有效文件名，不要包含路径。")
    if not folder.is_dir():
        raise ValueError("输出目录不存在。")
    target = folder / (name if name.lower().endswith(".xlsx") else name + ".xlsx")
    for source in sources:
        path = Path(source)
        if target.resolve() == path.resolve() or (target.exists() and target.samefile(path)):
            raise ValueError("禁止覆盖源文件，请更换输出文件名。")
    if target.is_symlink():
        raise ValueError("请勿将链接作为输出文件。")
    return target


def revision(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


@contextmanager
def staged_excel(target, expected):
    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        yield staged
        if not staged.is_file() or not staged.stat().st_size:
            raise ValueError("未生成 Excel 文件。")
        if revision(target) != expected:
            raise FileExistsError("导出期间目标文件已更改，请重新确认。")
        if expected is None:
            # Windows rename fails if another program created the destination.
            staged.rename(target)
        else:
            staged.replace(target)
