"""Area-normalized XPS line shapes (Pseudo-Voigt GL and asymmetric metallic tail).

Parameterizing every subpeak by its *integrated area* A (eV * CPS) rather than peak
height guarantees exact quantum-mechanical spin-orbit branching ratios (e.g. 2p1/2 : 2p3/2
= 1 : 2, 3d3/2 : 3d5/2 = 2 : 3) even when the higher-BE partner has Coster-Kronig broadening.
"""
from __future__ import annotations

import math
import numpy as np

_SQRT_4LN2_OVER_PI = math.sqrt(4.0 * math.log(2.0) / math.pi)
_TWO_OVER_PI = 2.0 / math.pi


def area_pseudo_voigt(be: np.ndarray, center: float, fwhm: float, area: float,
                      eta: float = 0.30, asym: float = 0.0) -> np.ndarray:
    """Return a Pseudo-Voigt profile (with optional high-BE metallic tail `asym >= 0`)
    normalized so that `integral(profile, be) == area`.

    For `asym > 0` (metallic screening tail toward higher Binding Energy, `be > center`),
    the high-BE half-width is stretched by `(1 + 2 * asym)` while preserving exact total
    analytical area `A`.
    """
    w = max(float(fwhm), 1e-6)
    eta = min(max(float(eta), 0.0), 1.0)
    asym = max(float(asym), 0.0)

    if asym <= 1e-9:
        z = (be - center) / w
        g = _SQRT_4LN2_OVER_PI / w * np.exp(-4.0 * math.log(2.0) * z * z)
        l = _TWO_OVER_PI / w / (1.0 + 4.0 * z * z)
        return float(area) * ((1.0 - eta) * g + eta * l)

    # Split-width asymmetric profile: low-BE half-width w_lo = w, high-BE half-width w_hi = w*(1 + 2*asym)
    # Analytical integral of unnormalized profile is 0.5*(w_lo + w_hi) / norm_factor = w*(1 + asym) / norm_factor
    s_hi = 1.0 + 2.0 * asym
    w_eff = np.where(be >= center, w * s_hi, w)
    z = (be - center) / w_eff
    g_unit = _SQRT_4LN2_OVER_PI * np.exp(-4.0 * math.log(2.0) * z * z)
    l_unit = _TWO_OVER_PI / (1.0 + 4.0 * z * z)
    shape = (1.0 - eta) * g_unit + eta * l_unit
    denom = w * (1.0 + asym)
    return (float(area) / denom) * shape
