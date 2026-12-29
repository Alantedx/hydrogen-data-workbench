"""GSAS-II is loaded only by refinement/calibration workers."""
from importlib import import_module
from pathlib import Path
import os
import sys


class BackendUnavailable(RuntimeError):
    backend_missing = True


def load(verbose=False, configured=""):
    cached = sys.modules.get("GSASII.GSASIIscriptable")
    if cached is not None and hasattr(cached, "G2Project"):
        cached.SetPrintLevel("all" if verbose else "none")
        return cached
    errors = []
    candidates = [os.getenv("GSASII_PATH", ""), None, configured]
    # Auto-detect sibling GSAS-II folder created by setup_gsas.py (<dest>/env/... alongside <dest>/GSAS-II)
    try:
        sibling = Path(sys.executable).resolve().parents[2] / "GSAS-II"
        if (sibling / "GSASII" / "GSASIIscriptable.py").is_file():
            candidates.append(str(sibling))
    except IndexError:
        pass
    for path in candidates:
        if path == "":
            continue
        original = sys.path[:]
        before = set(sys.modules)
        try:
            if path:
                root = Path(path).expanduser().resolve()
                if (root / "GSASIIscriptable.py").is_file():
                    root = root.parent
                if not (root / "GSASII" / "GSASIIscriptable.py").is_file():
                    raise ImportError("缺少 GSASII/GSASIIscriptable.py")
                sys.path.insert(0, str(root))
            module = import_module("GSASII.GSASIIscriptable")
            if not hasattr(module, "G2Project"):
                raise ImportError("缺少 G2Project")
            module.SetPrintLevel("all" if verbose else "none")
            return module
        except (Exception, SystemExit) as exc:
            errors.append(f"{path or 'Python'}: {exc}")
            sys.path[:] = original
            for key in set(sys.modules) - before:
                if key.startswith("GSASII"):
                    sys.modules.pop(key, None)
    raise BackendUnavailable("GSAS-II 不可用，请配置独立 Python 环境或安装后端。\n" + "\n".join(errors))


def write_instprm(path, hist):
    from GSASII import GSASIIfiles
    inst, inst1 = hist.data["Instrument Parameters"]
    with open(path, "w", encoding="utf-8") as fp:
        GSASIIfiles.WriteInstprm(fp, inst, inst1, hist.data["Sample Parameters"])
