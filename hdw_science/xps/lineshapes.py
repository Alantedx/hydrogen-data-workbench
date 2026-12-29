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
    normalized so that BOTH `integral(profile, be) == area` and the curve's actual
    Full Width at Half Maximum equals `fwhm`.

    For `asym > 0` (metallic screening tail toward higher Binding Energy, `be > center`),
    the high-BE half-width is `1 + 2 * asym` times the low-BE half-width (`w_lo = fwhm / (1 + asym)`,
    `w_hi = w_lo * (1 + 2 * asym)`), so `0.5 * (w_lo + w_hi) == fwhm` exactly.
    """
    w_fwhm = max(float(fwhm), 1e-6)
    eta = min(max(float(eta), 0.0), 1.0)
    asym = max(float(asym), 0.0)

    if asym <= 1e-9:
        z = (be - center) / w_fwhm
        g = _SQRT_4LN2_OVER_PI / w_fwhm * np.exp(-4.0 * math.log(2.0) * z * z)
        l = _TWO_OVER_PI / w_fwhm / (1.0 + 4.0 * z * z)
        return float(area) * ((1.0 - eta) * g + eta * l)

    # Split-width asymmetric profile preserving exact FWHM == w_fwhm and exact integral == area:
    # half-integral on low-BE side is 0.5*w_lo, on high-BE side is 0.5*w_hi, sum = 0.5*(w_lo + w_hi) = w_fwhm.
    w_lo = w_fwhm / (1.0 + asym)
    w_hi = w_lo * (1.0 + 2.0 * asym)
    w_eff = np.where(be >= center, w_hi, w_lo)
    z = (be - center) / w_eff
    g_unit = _SQRT_4LN2_OVER_PI * np.exp(-4.0 * math.log(2.0) * z * z)
    l_unit = _TWO_OVER_PI / (1.0 + 4.0 * z * z)
    shape = (1.0 - eta) * g_unit + eta * l_unit
    return (float(area) / w_fwhm) * shape
