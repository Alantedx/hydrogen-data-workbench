"""Opt-in offline smoke test against synthetic data only, including frozen builds."""
from pathlib import Path
from hdw_science.resources import temporary
import traceback


def check(window, destination, backend_python=None):
    from . import XPS, XRD
    output = Path(destination)
    with output.open("x",encoding="utf8") as log:
        try:
            import numpy as np
            from hdw_science.xps.lineshapes import area_pseudo_voigt
            from science_export.excel import write
            from science_export.pipeline import read_result
            from controllers.xrd_controller import builtins
            with temporary() as tmp:
                p = Path(tmp)
                x = np.linspace(45,56,233)
                y = 100+area_pseudo_voigt(x,50.8,1.4,4000)
                path = p/"Mg2p.xy"
                np.savetxt(path,np.c_[x,y])
                for cat in (XPS,XRD):
                    window.category_combo.setCurrentText(cat)
                    view = window.science
                    view.scanned(view.panel.scan([str(path)]))
                    if cat == XPS:
                        result = view.panel.task(p,"check")()
                        view.show_result(read_result(result.folder/"check_xps_result.json"),reopened=True)
                        write(result,p/"check.xlsx")
                    elif len(builtins())!=11:
                        raise ValueError("Missing CIFs")
                    view.canvas.draw()
                    print(cat,"OK",file=log,flush=True)
                window.category_combo.setCurrentText("吸氢")
                if backend_python:
                    from hdw_science.xrd.backend_runner import run
                    run({"action":"probe"}, python=backend_python, timeout=60)
                    print("GSAS-II external probe OK", file=log)
            return 0
        except Exception:
            traceback.print_exc(file=log)
            return 1
