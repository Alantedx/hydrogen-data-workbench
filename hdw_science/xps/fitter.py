"""Physics-constrained XPS peak deconvolution with Jacobian uncertainties and BIC selection."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.integrate import trapezoid
from scipy.optimize import least_squares

from .background import compute_background
from .io import Spectrum
from .library import ModelPreset, RegionPreset, StatePrior, XPSLibrary
from .lineshapes import area_pseudo_voigt

BIC_STRONG_THRESHOLD = 6.0
MIN_PRIMARY_FRAC_PERCENT = 1.5


@dataclass
class SubpeakResult:
    key: str
    state_label: str
    subshell: str                   # e.g. "1s", "3d5/2", "3d3/2", "2p3/2", "2p1/2"
    center_eV: float                # charge-corrected BE
    raw_center_eV: float            # raw unshifted BE
    center_su_eV: float | None
    fwhm_eV: float
    fwhm_su_eV: float | None
    area: float
    area_su: float | None
    area_percent_of_region: float
    curve: np.ndarray               # net peak curve above baseline
    constraint_note: str = ""


@dataclass
class StateResult:
    label: str
    assignment: str
    is_satellite: bool
    main_center_eV: float
    raw_main_center_eV: float
    center_su_eV: float | None
    main_fwhm_eV: float
    fwhm_su_eV: float | None
    total_area: float
    area_su: float | None
    area_percent: float             # % of total region area
    area_percent_su: float | None
    primary_valence_percent: float | None  # % excluding shake-up satellites (or incl. linked sat.)
    below_2sigma: bool
    subpeaks: list[SubpeakResult] = field(default_factory=list)


@dataclass
class RegionFitResult:
    region_key: str
    scan_name: str
    selected_model: str
    background_mode: str
    charge_shift_eV: float
    be_corrected_eV: np.ndarray
    be_raw_eV: np.ndarray
    y_obs: np.ndarray
    background: np.ndarray
    y_calc: np.ndarray
    residual: np.ndarray
    rmse: float
    r2: float
    bic: float
    n_points: int
    n_params: int
    states: list[StateResult]
    subpeaks: list[SubpeakResult]
    model_comparison: list[dict]
    caveat: str = ""
    warnings: list[str] = field(default_factory=list)


def _partner_su(cov, primary, secondary, scale=1.0, factor=1.0):
    gradient = np.zeros(len(cov))
    gradient[primary] = scale
    if secondary is not None:
        gradient[secondary] = factor
    return math.sqrt(max(float(gradient @ cov @ gradient), 0.0))


def _fit_single_model(be_corr: np.ndarray, be_raw: np.ndarray, y: np.ndarray, bg0: np.ndarray,
                      preset: RegionPreset, model: ModelPreset, charge_shift: float) -> RegionFitResult:
    net_y0 = y - bg0
    span_y = max(float(np.ptp(y)), 1.0)
    be_mid = 0.5 * float(be_corr[0] + be_corr[-1])
    be_half = max(0.5 * float(be_corr[-1] - be_corr[0]), 1.0)
    total_pos_area = max(float(trapezoid(np.maximum(net_y0, 0.0), be_corr)), 0.05 * span_y)
    so = preset.spin_orbit

    # Allow 2 tightly-bounded linear baseline fine-tuning terms [b0, b1] on top of bg0
    # so endpoint noise on weak trace scans (e.g. catalyst in 90% Mg matrix) never skews R^2
    p0 = [0.0, 0.0]
    lo = [-0.25 * span_y, -0.20 * span_y / be_half]
    hi = [0.25 * span_y, 0.20 * span_y / be_half]

    layout = []
    n_states = len(model.states)

    for st in model.states:
        has_partner = False
        split0 = 0.0
        if so is not None:
            split0 = st.splitting_eV if st.splitting_eV is not None else so.splitting_eV
            has_partner = True

        w_lo, w_hi = st.fwhm_eV
        w0 = 0.5 * (w_lo + w_hi)
        c_lo, c_hi = st.window_eV
        c0 = min(max(st.center_eV, c_lo + 1e-3), c_hi - 1e-3)

        # Estimate initial area from local net intensity around c0
        local_mask = (be_corr >= c_lo - 0.6) & (be_corr <= c_hi + 0.6)
        a_guess = float(trapezoid(np.maximum(net_y0[local_mask], 0.0), be_corr[local_mask])) if np.sum(local_mask) >= 3 else 0.0
        if has_partner:
            a_guess *= (1.0 + so.area_ratio)
        a0 = max(a_guess, 0.08 * total_pos_area / max(n_states, 1))
        a_hi = max(5.0 * total_pos_area, a0 * 6.0, 200.0)

        idx_c = len(p0); p0.append(c0); lo.append(c_lo); hi.append(c_hi)
        idx_w = len(p0); p0.append(w0); lo.append(w_lo); hi.append(w_hi)
        idx_a = len(p0); p0.append(a0); lo.append(0.0); hi.append(a_hi)

        idx_de = idx_wr = None
        if has_partner and so is not None:
            if so.splitting_tol_eV > 1e-4:
                idx_de = len(p0)
                p0.append(split0)
                lo.append(split0 - so.splitting_tol_eV)
                hi.append(split0 + so.splitting_tol_eV)
            r_lo, r_hi = so.fwhm_ratio_bounds
            if r_hi - r_lo > 1e-3:
                idx_wr = len(p0)
                p0.append(min(max(1.02, r_lo), r_hi))
                lo.append(r_lo)
                hi.append(r_hi)

        layout.append({
            "state": st,
            "has_partner": has_partner,
            "split_fixed": split0,
            "idx_c": idx_c,
            "idx_w": idx_w,
            "idx_a": idx_a,
            "idx_de": idx_de,
            "idx_wr": idx_wr,
        })

    def eval_components(params: np.ndarray):
        subcurves = []
        for item in layout:
            st: StatePrior = item["state"]
            c = float(params[item["idx_c"]])
            w = float(params[item["idx_w"]])
            a_tot = float(params[item["idx_a"]])
            if item["has_partner"] and so is not None:
                r = so.area_ratio
                a_main = a_tot / (1.0 + r)
                a_part = a_tot * r / (1.0 + r)
                de = float(params[item["idx_de"]]) if item["idx_de"] is not None else item["split_fixed"]
                wr = float(params[item["idx_wr"]]) if item["idx_wr"] is not None else 1.0
                c_main = area_pseudo_voigt(be_corr, c, w, a_main, eta=st.eta, asym=st.asym)
                c_part = area_pseudo_voigt(be_corr, c + de, w * wr, a_part, eta=st.eta, asym=st.asym)
                subcurves.append((c_main, c_part, c, w, a_main, c + de, w * wr, a_part, de, wr))
            else:
                c_main = area_pseudo_voigt(be_corr, c, w, a_tot, eta=st.eta, asym=st.asym)
                subcurves.append((c_main, None, c, w, a_tot, None, None, 0.0, 0.0, 1.0))
        return subcurves

    def eval_bg(params: np.ndarray) -> np.ndarray:
        return bg0 + float(params[0]) + float(params[1]) * (be_corr - be_mid)

    def residual_fn(params: np.ndarray) -> np.ndarray:
        pred = eval_bg(params)
        for sc in eval_components(params):
            pred += sc[0]
            if sc[1] is not None:
                pred += sc[1]
        return pred - y

    res = least_squares(residual_fn, np.asarray(p0, float), bounds=(np.asarray(lo, float), np.asarray(hi, float)),
                        method="trf", x_scale="jac", max_nfev=30000)

    n_pts = len(y)
    n_par = len(res.x)
    bg = eval_bg(res.x)
    sub_eval = eval_components(res.x)
    net_calc = np.zeros_like(y)
    for sc in sub_eval:
        net_calc += sc[0]
        if sc[1] is not None:
            net_calc += sc[1]
    y_calc = bg + net_calc
    resid = y - y_calc
    sse = max(float(np.sum(resid * resid)), np.finfo(float).tiny)
    rmse = math.sqrt(sse / n_pts)
    ss_tot = max(float(np.sum((y - np.mean(y)) ** 2)), np.finfo(float).tiny)
    r2 = 1.0 - sse / ss_tot
    bic = n_pts * math.log(sse / n_pts) + n_par * math.log(n_pts)

    # Covariance matrix from Jacobian SVD pseudoinverse
    dof = max(n_pts - n_par, 1)
    s2 = sse / dof
    cov = np.linalg.pinv(res.jac.T @ res.jac) * s2
    p_su = np.sqrt(np.maximum(np.diag(cov), 0.0))

    # Propagate uncertainties on area fractions A_i / sum(A_j)
    area_indices = [item["idx_a"] for item in layout]
    areas = np.asarray([max(float(res.x[i]), 0.0) for i in area_indices], float)
    sum_area = max(float(np.sum(areas)), 1e-12)
    cov_a = cov[np.ix_(area_indices, area_indices)]
    frac_su = []
    for k in range(len(areas)):
        grad = np.full(len(areas), -areas[k] / (sum_area ** 2), dtype=float)
        grad[k] += 1.0 / sum_area
        var_f = float(grad @ cov_a @ grad)
        frac_su.append(100.0 * math.sqrt(max(var_f, 0.0)))

    # Group primary valence % (linking satellites to their parent oxidation state!)
    grouped_area: dict[str, float] = {}
    for item, a_val in zip(layout, areas):
        st: StatePrior = item["state"]
        parent = st.is_satellite_of or st.label
        grouped_area[parent] = grouped_area.get(parent, 0.0) + float(a_val)

    states_out: list[StateResult] = []
    subpeaks_out: list[SubpeakResult] = []

    for idx, (item, sc) in enumerate(zip(layout, sub_eval)):
        st: StatePrior = item["state"]
        c_main, c_part, c_val, w_val, a_main, c2_val, w2_val, a_part, de_val, wr_val = sc
        c_su = float(p_su[item["idx_c"]])
        w_su = float(p_su[item["idx_w"]])
        a_tot = float(areas[idx])
        a_su = float(p_su[item["idx_a"]])
        pct = 100.0 * a_tot / sum_area

        sub_list: list[SubpeakResult] = []
        clean_lbl = st.label.replace(" ", "_").replace("/", "_")
        if item["has_partner"] and so is not None and c_part is not None:
            r = so.area_ratio
            sp1 = SubpeakResult(
                key=f"{clean_lbl}_{so.main_subshell.replace('/', '_')}",
                state_label=st.label,
                subshell=so.main_subshell,
                center_eV=c_val,
                raw_center_eV=c_val - charge_shift,
                center_su_eV=c_su,
                fwhm_eV=w_val,
                fwhm_su_eV=w_su,
                area=a_main,
                area_su=a_su / (1.0 + r),
                area_percent_of_region=100.0 * a_main / sum_area,
                curve=c_main,
                constraint_note=f"主支峰 {so.main_subshell}",
            )
            sp2 = SubpeakResult(
                key=f"{clean_lbl}_{so.partner_subshell.replace('/', '_')}",
                state_label=st.label,
                subshell=so.partner_subshell,
                center_eV=float(c2_val),
                raw_center_eV=float(c2_val) - charge_shift,
                center_su_eV=_partner_su(cov, item["idx_c"], item["idx_de"]),
                fwhm_eV=float(w2_val),
                fwhm_su_eV=_partner_su(cov, item["idx_w"], item["idx_wr"], wr_val, w_val),
                area=a_part,
                area_su=a_su * r / (1.0 + r),
                area_percent_of_region=100.0 * a_part / sum_area,
                curve=c_part,
                constraint_note=f"面积比锁定 {so.partner_subshell}:{so.main_subshell}={r:.4f}，ΔE={de_val:.2f} eV",
            )
            sub_list.extend([sp1, sp2])
        else:
            orb = preset.key[len(preset.key.rstrip("0123456789spdf")):] or preset.orbital_type
            sp1 = SubpeakResult(
                key=clean_lbl,
                state_label=st.label,
                subshell=orb,
                center_eV=c_val,
                raw_center_eV=c_val - charge_shift,
                center_su_eV=c_su,
                fwhm_eV=w_val,
                fwhm_su_eV=w_su,
                area=a_tot,
                area_su=a_su,
                area_percent_of_region=pct,
                curve=c_main,
            )
            sub_list.append(sp1)

        subpeaks_out.extend(sub_list)
        val_pct = None if st.is_satellite_of else (100.0 * grouped_area[st.label] / sum_area)
        states_out.append(StateResult(
            label=st.label,
            assignment=st.assignment,
            is_satellite=bool(st.is_satellite_of),
            main_center_eV=c_val,
            raw_main_center_eV=c_val - charge_shift,
            center_su_eV=c_su,
            main_fwhm_eV=w_val,
            fwhm_su_eV=w_su,
            total_area=a_tot,
            area_su=a_su,
            area_percent=pct,
            area_percent_su=frac_su[idx],
            primary_valence_percent=val_pct,
            below_2sigma=bool(a_su > 0 and a_tot < 2.0 * a_su),
            subpeaks=sub_list,
        ))

    return RegionFitResult(
        region_key=preset.key,
        scan_name=preset.key,
        selected_model=model.name,
        background_mode=preset.background,
        charge_shift_eV=charge_shift,
        be_corrected_eV=be_corr,
        be_raw_eV=be_raw,
        y_obs=y,
        background=bg,
        y_calc=y_calc,
        residual=resid,
        rmse=rmse,
        r2=r2,
        bic=bic,
        n_points=n_pts,
        n_params=n_par,
        states=states_out,
        subpeaks=subpeaks_out,
        model_comparison=[],
        caveat=preset.caveat,
    )


def fit_region(spec: Spectrum, preset: RegionPreset, charge_shift_eV: float = 0.0,
               forced_model: str | None = None,
               bic_threshold: float = BIC_STRONG_THRESHOLD) -> RegionFitResult:
    """Crop spectrum to preset window, compute physical baseline, fit candidate models,
    and select the best parsimonious model via BIC + 2σ significance."""
    raw = np.asarray(spec.be_eV, dtype=float)
    intensity = np.asarray(spec.intensity, dtype=float)
    if raw.ndim != 1 or raw.shape != intensity.shape:
        raise ValueError(f"[{preset.key}] 结合能和强度必须为等长一维数组")
    charge_shift_eV = float(charge_shift_eV)
    if not np.isfinite(charge_shift_eV) or not np.isfinite(raw).all():
        raise ValueError(f"[{preset.key}] 结合能或荷电位移包含非有限值")
    be_corr_full = raw + charge_shift_eV
    lo_be, hi_be = preset.be_range_eV
    mask = (be_corr_full >= lo_be) & (be_corr_full <= hi_be)
    if int(np.sum(mask)) < 20:
        raise ValueError(f"[{preset.key}] 校正后 {lo_be}–{hi_be} eV 窗内不足 20 点")

    be_corr = be_corr_full[mask]
    be_raw = raw[mask]
    y = intensity[mask]
    if not np.isfinite(y).all() or np.ptp(y) == 0:
        raise ValueError(f"[{preset.key}] 窗内强度非有限或恒定")
    if np.all(np.diff(be_corr) < 0):
        be_corr, be_raw, y = be_corr[::-1], be_raw[::-1], y[::-1]
    elif not np.all(np.diff(be_corr) > 0):
        raise ValueError(f"[{preset.key}] 窗内结合能必须严格单调")
    bg = compute_background(be_corr, y, mode=preset.background)

    candidates = [m for m in preset.models if forced_model is None or m.name == forced_model]
    if not candidates:
        raise ValueError(f"[{preset.key}] 未找到指定模型 '{forced_model}'，可选: {[m.name for m in preset.models]}")

    fitted: list[RegionFitResult] = []
    comp_table: list[dict] = []
    for m in candidates:
        fr = _fit_single_model(be_corr, be_raw, y, bg, preset, m, charge_shift_eV)
        fr.scan_name = spec.name
        if preset.spin_orbit is not None and any(
            not be_corr[0] <= peak.center_eV <= be_corr[-1] for peak in fr.subpeaks
        ):
            continue
        prim_states = [s for s in fr.states if not s.is_satellite]
        prim_valid = all(
            (not s.below_2sigma and s.area_percent >= MIN_PRIMARY_FRAC_PERCENT)
            for s in prim_states
        )
        prim_non_trivial = all(
            (s.area_percent >= 3.0 and (s.area_su is None or s.total_area >= 1.2 * s.area_su))
            for s in prim_states
        )
        fitted.append(fr)
        comp_table.append({
            "model": m.name,
            "n_states": len(m.states),
            "n_params": fr.n_params,
            "rmse": round(fr.rmse, 4),
            "r2": round(fr.r2, 5),
            "bic": round(fr.bic, 2),
            "all_primary_states_significant": prim_valid,
            "non_trivial": prim_non_trivial,
        })

    if not fitted:
        raise ValueError(f"[{preset.key}] 双峰峰心超出实测谱窗，请扩大扫描范围")
    best = None
    if forced_model is not None:
        best = fitted[0]
    else:
        # Group by state count: prefer strictly 2σ-valid models, or overwhelmingly better BIC (ΔBIC < -25) with non-trivial states
        by_k: dict[int, tuple[RegionFitResult, dict]] = {}
        for cand, info in zip(fitted, comp_table):
            if not (info["all_primary_states_significant"] or info["non_trivial"]):
                continue
            k = info["n_states"]
            if k not in by_k or cand.bic < by_k[k][0].bic:
                by_k[k] = (cand, info)
        if not by_k:
            by_k = {comp_table[0]["n_states"]: (fitted[0], comp_table[0])}
        ks = sorted(by_k.keys())
        best, best_info, best_k = by_k[ks[0]][0], by_k[ks[0]][1], ks[0]
        for k in ks[1:]:
            cand, info = by_k[k]
            req = bic_threshold * max(k - best_k, 1)
            if not info["all_primary_states_significant"]:
                req = max(req, 25.0)
            if cand.bic <= best.bic - req:
                best, best_info, best_k = cand, info, k

    for row in comp_table:
        row["selected"] = (row["model"] == best.selected_model)
    best.model_comparison = comp_table
    net_peak_amp = float(np.max(best.y_calc - best.background))
    if preset.background == "smart_shirley":
        from scipy.ndimage import uniform_filter1d
        smooth = uniform_filter1d(y, size=max(3, min(7, len(y) // 25)))
        span_y = max(float(np.ptp(y)), 1.0)
        noise_tol = max(2.0 * best.rmse, 0.03 * max(net_peak_amp, 0.0), 1e-6 * span_y)
        max_drop = float(np.max(np.maximum.accumulate(best.background) - best.background))
        bg_excess = best.background - smooth
        non_monotonic = max_drop > max(1.5 * best.rmse, 0.02 * span_y, 1e-6 * span_y)
        exceeds_data = float(np.max(bg_excess)) > noise_tol and int(np.sum(bg_excess > 0.5 * noise_tol)) >= 3
        if non_monotonic or exceeds_data:
            best.warnings.append("基线回退或线性微调后非单调或高于平滑数据，请核查。")
    if best.rmse > 0 and net_peak_amp < 2.5 * best.rmse:
        best.warnings.append(f"谱区信噪比较低 (净峰高/RMSE = {net_peak_amp / best.rmse:.1f} < 2.5)，痕量信号分峰比例不确定度较大")
    for s in best.states:
        if s.below_2sigma:
            best.warnings.append(f"组分 '{s.label}' 面积 ({s.area_percent:.1f}%) < 2σ，接近噪声检出限")
    return best


def _shift_preset(preset: RegionPreset, delta_eV: float) -> RegionPreset:
    """Shift a region preset's BE window and state priors when using a custom C 1s reference."""
    if abs(delta_eV) <= 1e-9:
        return preset
    models = [
        ModelPreset(
            name=m.name,
            states=[
                StatePrior(
                    label=st.label,
                    assignment=st.assignment,
                    center_eV=st.center_eV + delta_eV,
                    window_eV=(st.window_eV[0] + delta_eV, st.window_eV[1] + delta_eV),
                    fwhm_eV=st.fwhm_eV,
                    eta=st.eta,
                    asym=st.asym,
                    splitting_eV=st.splitting_eV,
                    is_satellite_of=st.is_satellite_of,
                )
                for st in m.states
            ],
        )
        for m in preset.models
    ]
    return RegionPreset(
        key=preset.key,
        aliases=preset.aliases,
        be_range_eV=(preset.be_range_eV[0] + delta_eV, preset.be_range_eV[1] + delta_eV),
        background=preset.background,
        orbital_type=preset.orbital_type,
        rsf_al_ka=preset.rsf_al_ka,
        models=models,
        spin_orbit=preset.spin_orbit,
        caveat=preset.caveat,
    )


def calibrate_c1s_shift(c1s_spec: Spectrum, lib: XPSLibrary,
                        forced_model: str | None = None) -> tuple[float, RegionFitResult]:
    """Determine charge shift ΔE = target_be - raw_C-C_be from raw C 1s spectrum."""
    delta_ref = float(lib.target_be_eV) - float(getattr(lib, "base_target_be_eV", 284.80))
    c_preset = _shift_preset(lib.regions[lib.charge_region], delta_ref)
    # Coarse peak-apex shift estimate so raw charging up to ±3.5 eV still lands inside window
    mask_coarse = (c1s_spec.be_eV >= 280.5) & (c1s_spec.be_eV <= 289.5)
    be_sub = c1s_spec.be_eV[mask_coarse] if np.any(mask_coarse) else c1s_spec.be_eV
    y_sub = c1s_spec.intensity[mask_coarse] if np.any(mask_coarse) else c1s_spec.intensity
    rough_cc = float(be_sub[int(np.argmax(y_sub))])
    shift0 = lib.target_be_eV - rough_cc

    fit0 = fit_region(c1s_spec, c_preset, charge_shift_eV=shift0, forced_model=forced_model)
    cc_state = next((s for s in fit0.states if s.label == lib.charge_component), fit0.states[0])
    exact_shift = lib.target_be_eV - cc_state.raw_main_center_eV
    final_c1s = fit_region(c1s_spec, c_preset, charge_shift_eV=exact_shift, forced_model=fit0.selected_model)
    return exact_shift, final_c1s


def fit_dataset(spectra: dict[str, Spectrum], lib: XPSLibrary,
                auto_charge_correct: bool = True,
                manual_shift_eV: float | None = None,
                forced_models: dict[str, str] | None = None) -> dict:
    """Fit all recognized high-resolution XPS regions in a sample dataset."""
    forced_models = forced_models or {}
    shift_eV = 0.0
    delta_ref = 0.0
    charge_info = {"mode": "none", "shift_eV": 0.0, "target_be_eV": lib.target_be_eV}
    region_fits: dict[str, RegionFitResult] = {}

    if manual_shift_eV is not None:
        shift_eV = float(manual_shift_eV)
        charge_info = {"mode": "manual", "shift_eV": shift_eV, "target_be_eV": lib.target_be_eV}
    elif auto_charge_correct and lib.charge_region in spectra:
        c_spec = spectra[lib.charge_region]
        delta_ref = float(lib.target_be_eV) - float(getattr(lib, "base_target_be_eV", 284.80))
        shift_eV, c_fit = calibrate_c1s_shift(
            c_spec, lib, forced_model=forced_models.get(lib.charge_region)
        )
        region_fits[lib.charge_region] = c_fit
        cc_st = next((s for s in c_fit.states if s.label == lib.charge_component), c_fit.states[0])
        charge_info = {
            "mode": "auto_C1s",
            "reference_region": lib.charge_region,
            "reference_component": cc_st.label,
            "raw_be_eV": round(cc_st.raw_main_center_eV, 4),
            "raw_be_su_eV": None if cc_st.center_su_eV is None else round(cc_st.center_su_eV, 4),
            "target_be_eV": lib.target_be_eV,
            "shift_eV": shift_eV,
            "note": "外源污染碳荷电校正存在约 ±0.1–0.2 eV 固有方法学不确定度，对比不同样品时已同时保留未校正原始结合能",
        }

    for rkey, spec in spectra.items():
        if rkey == "Survey" or rkey in region_fits:
            continue
        preset = lib.regions.get(rkey)
        if preset is None:
            continue
        preset_eff = _shift_preset(preset, delta_ref)
        region_fits[rkey] = fit_region(spec, preset_eff, charge_shift_eV=shift_eV,
                                       forced_model=forced_models.get(rkey))

    # Semi-quantitative RSF-normalized surface atomic % across fitted narrow scans
    rsf_norm = {}
    for rkey, rf in region_fits.items():
        rsf = lib.regions[rkey].rsf_al_ka
        tot_a = sum(s.total_area for s in rf.states)
        if rsf > 0 and tot_a > 0:
            rsf_norm[rkey] = tot_a / rsf
    denom = sum(rsf_norm.values())
    surface_at_pct = {
        rkey: round(100.0 * val / denom, 2) for rkey, val in rsf_norm.items()
    } if denom > 0 else {}

    return {
        "charge_calibration": charge_info,
        "regions": region_fits,
        "survey": spectra.get("Survey"),
        "surface_atomic_percent_rsf_estimate": {
            "values": surface_at_pct,
            "kind": "derived",
            "note": "基于 Al Kα Scofield RSF 的窄扫积分面积近似估算（未含仪器传输函数校正，精确表面原子比请结合仪器灵敏度因子核对）",
        },
    }
