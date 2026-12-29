import json
import re
import pandas as pd
from export_guard import staged_excel


def write(result, path, expected=None):
    sheets = {}
    meta = result.meta
    if result.mode == "xps":
        sheets["分析汇总"] = pd.DataFrame([
            {"谱区": key, **{k: r.get(k) for k in ("selected_model", "background_mode", "r2", "rmse", "bic")},
             "RSF估算(%)": meta["surface_atomic_percent_rsf_estimate"]["values"].get(key),
             "警告": "；".join(r["warnings"]), "说明": r["caveat"]}
            for key, r in meta["regions"].items()])
        sheets["荷电校正"] = pd.DataFrame([meta["charge_calibration"]])
        sheets["分峰参数"] = pd.json_normalize([
            {"谱区": key, **{k:v for k,v in state.items() if k!="subpeaks"}, **{"peak."+k:v for k,v in peak.items()}}
            for key,r in meta["regions"].items() for state in r["states"] for peak in state["subpeaks"]])
        sheets["模型比较"] = pd.DataFrame([{"谱区": key, **m} for key,r in meta["regions"].items()
                                              for m in r["model_comparison"]])
    else:
        sheets["分析汇总"] = pd.DataFrame([meta["fit"]])
        sheets["精修阶段"] = pd.DataFrame(meta["stages"])
        sheets["条件与检查"] = pd.DataFrame([
            (k,json.dumps(v,ensure_ascii=False)) for k,v in meta.items()
            if k not in ("fit","phases","stages")],columns=["项目","内容"])
        sheets["物相参数"] = pd.DataFrame([
            {"物相": phase, "空间群": params["space_group"], "参数": k, **q, "低于2σ": params.get("below_2sigma")}
            for phase, params in meta["phases"].items() for k,q in params.items() if isinstance(q,dict)])
        ticks = result.folder / f"{result.sample}_reflections.csv"
        if ticks.is_file():
            sheets["Bragg"] = pd.read_csv(ticks)
    with staged_excel(path, expected) as tmp, pd.ExcelWriter(tmp,engine="openpyxl") as writer:
        for key, frame in [*sheets.items(), *result.curves.items()]:
            title = re.sub(r'[\\/*?:\[\]]', '_', key)[:31]
            if title.casefold() in {x.casefold() for x in writer.sheets}:
                raise ValueError("工作表名称冲突")
            frame.to_excel(writer, sheet_name=title, index=False, freeze_panes=(1,1))
            ws = writer.sheets[title]
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(48, max(15, len(str(col[0].value))+4))
                for cell in col:
                    if cell.data_type == "f":
                        cell.data_type = "s"
    return path
