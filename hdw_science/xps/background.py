"""Physical XPS backgrounds: iterative Smart-Shirley (non-crossing) and linear."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter1d


def endpoint_levels(y: np.ndarray, pad: int = 5) -> tuple[float, float]:
    """Robust endpoint averages at low-BE (index 0) and high-BE (index -1)."""
    k = max(1, min(pad, len(y) // 8))
    return float(np.median(y[:k])), float(np.median(y[-k:]))


def linear_background(be: np.ndarray, y: np.ndarray, pad: int = 5) -> np.ndarray:
    y_lo, y_hi = endpoint_levels(y, pad=pad)
    t = (be - be[0]) / max(float(be[-1] - be[0]), 1e-12)
    return y_lo + (y_hi - y_lo) * t


def smart_shirley(be: np.ndarray, y: np.ndarray, max_iter: int = 60,
                  tol: float = 1e-6, pad: int = 5) -> np.ndarray:
    """Iterative Smart-Shirley inelastic background on ascending Binding Energy axis.

    At higher binding energy (lower kinetic energy), inelastic scattered electrons
    accumulate proportionally to the integrated net peak area at all *lower* binding
    energies (`be' < be`). If the raw high-BE endpoint is lower than the low-BE
    endpoint (or wherever raw Shirley would cross above smoothed data), Smart-Shirley
    clamps net intensity `max(y_smooth - B, 0)` so the background never crosses through
    real spectral valleys.
    """
    be = np.asarray(be, dtype=float)
    y = np.asarray(y, dtype=float)
    y_smooth = uniform_filter1d(y, size=max(3, min(7, len(y) // 25)))
    y_lo, y_hi = endpoint_levels(y_smooth, pad=pad)

    # If there is no positive inelastic step toward high BE, return endpoint linear baseline
    # (fine offset/slope relaxation is handled jointly during least-squares peak fitting)
    if y_hi <= y_lo:
        return linear_background(be, y_smooth, pad=pad)

    y_lo_min = float(np.min(y_smooth[:max(1, min(pad, len(y) // 8))]))
    bg = np.full_like(y, y_lo_min, dtype=float)
    step_height = max(y_hi - y_lo_min, 0.0)
    dx = np.diff(be)

    for _ in range(max_iter):
        net = np.maximum(y_smooth - bg, 0.0)
        cum = np.r_[0.0, np.cumsum(0.5 * (net[:-1] + net[1:]) * dx)]
        total = float(cum[-1])
        if total <= 1e-12:
            return linear_background(be, y_smooth, pad=pad)
        bg_new = y_lo_min + step_height * (cum / total)
        # Keep Shirley background smooth and monotonically non-decreasing without crossing smoothed valleys
        bg_new = np.minimum(bg_new, y_smooth)
        bg_new = np.minimum.accumulate(bg_new[::-1])[::-1]
        if float(np.max(np.abs(bg_new - bg))) <= tol * max(abs(y_hi), 1.0):
            bg = bg_new
            break
        bg = bg_new
    return bg


def compute_background(be: np.ndarray, y: np.ndarray, mode: str = "smart_shirley") -> np.ndarray:
    if mode == "linear":
        return linear_background(be, y)
    return smart_shirley(be, y)
