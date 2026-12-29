"""Standalone figures: no global pyplot backend or GUI in workers."""
from matplotlib.figure import Figure
from matplotlib import rc_context
import pandas as pd

FONTS = ["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "SimHei", "DejaVu Sans"]


def figure(result, key):
    with rc_context({"font.sans-serif": FONTS, "axes.unicode_minus": False}):
        fig = Figure(figsize=(8, 5), layout="constrained")
        frame = result.curves[key]
        is_xps = result.mode == "xps"
        x, y = frame.iloc[:, 0], frame.iloc[:, 1]
        raw = len(frame.columns) == 2
        if raw:
            ax = fig.subplots()
            ax.plot(x, y, color="#107d78", lw=1.2)
        else:
            ax, residual = fig.subplots(2, 1, sharex=True, height_ratios=[4, 1])
            ax.plot(x, y, "o", ms=2.5, mfc="none", mec="#354453", label="Observed")
            ax.plot(x, frame["total_fit" if is_xps else "ycalc"], color="#cf443c", lw=1.4, label="Fit")
            ax.plot(x, frame["baseline" if is_xps else "background"], "--", color="#6a7786", lw=1, label="Background")
            if is_xps:
                for col in frame:
                    if col.endswith("_net_peak"):
                        prefix = col[:-8]
                        ax.fill_between(x, frame[prefix+"lower_baseline"], frame[prefix+"upper_baseline_plus_peak"],
                                        alpha=.42, label=prefix.rstrip("_"))
            else:
                ticks = result.folder / f"{result.sample}_reflections.csv"
                if ticks.is_file():
                    for i, (phase, group) in enumerate(pd.read_csv(ticks).groupby("phase")):
                        ax.plot(group.two_theta_deg, [.035 + i*.04]*len(group), "|",
                                transform=ax.get_xaxis_transform(), label=phase)
            ax.legend(fontsize=8, ncol=2)
            residual.axhline(0, color="#808890", lw=.7)
            residual.plot(x, frame["residual" if is_xps else "obs_minus_calc"], lw=1, color="#007976")
            residual.set_ylabel("Residual")
        if is_xps:
            ax.set_xlim(x.max(), x.min())
        (ax if raw else residual).set_xlabel("Binding energy (eV)" if is_xps else "2θ (°)")
        ax.set_ylabel("Intensity (cps)" if is_xps else "Intensity")
        ax.set_title(key)
        return fig
