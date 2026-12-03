"""Tests of ``mcsenv.buoyancy`` (lower-tropospheric buoyancy B_L, Tsai et al. 2026, Sect. 2.2).

Three independent references:

* ``REF_*``: a verbatim copy of the computational functions of the reference code provided by Wei-Ming Tsai (UCLA),
  ``scream/scripts/buoyancy_calc_E3SMv2_writeout.py`` (the ``@jit`` decorators removed, nothing else changed). It is used where it is well
  defined: columns whose surface pressure is above every level (ocean). For lower surface pressures it starts the profile below the ground
  (documented by a test).
* ``slow_column``: a plain per-column loop of the paper definition (surface node + the levels above the ground, linear interpolation to the
  layer bounds with ``np.interp``, trapezoids on the merged grid), using the reference thermodynamic functions.
* Properties: a saturated LFT has no subsaturation term, the deep-inflow weight at 1000 hPa is 0.25 ln 5, ...

Run from the scream folder:  python -m pytest tests/test_mcs_env_buoyancy.py
"""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1] / "mcs_environment"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "monthly"))

from mcsenv import buoyancy as B  # noqa: E402


# ---------------------------------------------------------------------------------------------------------------------------------
# Verbatim copy of the reference functions (Wei-Ming Tsai, UCLA; scream/scripts/buoyancy_calc_E3SMv2_writeout.py, @jit removed)
# ---------------------------------------------------------------------------------------------------------------------------------
def REF_es_calc_bolton(temp):
    # in hPa

    tmelt  = 273.15
    tempc = temp - tmelt
    es = 6.112*np.exp(17.67*tempc/(243.5+tempc))

    return es


def REF_es_calc(temp):
    """
    temp [x,p]
    """
    tmelt  = 273.15

    c0=0.6105851e+03
    c1=0.4440316e+02
    c2=0.1430341e+01
    c3=0.2641412e-01
    c4=0.2995057e-03
    c5=0.2031998e-05
    c6=0.6936113e-08
    c7=0.2564861e-11
    c8=-.3704404e-13

    tempc = temp - tmelt
    tempcorig = tempc  # noqa: F841

    #if tempc < -80:
    es_ltn80c = REF_es_calc_bolton(temp)
    es_ltn80c = np.where(tempc < -80, es_ltn80c, 0)

    #else:
    es = c0+tempc*(c1+tempc*(c2+tempc*(c3+tempc*(c4+tempc*(c5+tempc*(c6+tempc*(c7+tempc*c8)))))))
    es_gtn80c = es/100
    es_gtn80c = np.where(tempc >= -80, es_gtn80c, 0)

    # complete es
    es = es_ltn80c + es_gtn80c

    return es


def REF_qs_calc(temp, p_level):

    tmelt  = 273.15
    RV=461.5
    RD=287.04

    EPS=RD/RV

    press = p_level * 100. # in Pa
    tempc = temp - tmelt  # noqa: F841

    es=REF_es_calc(temp) # [x,y,p]
    es=es * 100. #hPa

    qs = (EPS * es) / (press + ((EPS-1.)*es))

    return qs


def REF_theta_e_calc(temp, q, p_level):

    # following the definitions in Bolton (1980): the calculation of equivalent potential temperature

    pref = 100000.
    tmelt  = 273.15
    CPD=1005.7  # noqa: F841
    CPV=1870.0  # noqa: F841
    CPVMCL=2320.0  # noqa: F841
    RV=461.5
    RD=287.04
    EPS=RD/RV
    ALV0=2.501E6  # noqa: F841

    press = p_level * 100. # in Pa
    tempc = temp - tmelt # in C  # noqa: F841

    r = q / (1. - q)

    # get ev in hPa
    ev_hPa = p_level * r / (EPS + r) # hpa

    #get TL
    TL = (2840. / ((3.5*np.log(temp)) - (np.log(ev_hPa)) - 4.805)) + 55.

    #calc chi_e:
    chi_e = 0.2854 * (1. - (0.28 * r))

    theta_e = temp * np.power((pref / press),chi_e) * np.exp(((3.376/TL) - 0.00254) * r * 1000 * (1. + (0.81 * r)))

    return theta_e


def REF_layer_average_trapz(var_1d, p_1d):

    var_sum = 0
    for z in range(1,len(var_1d)):
        dx = p_1d[z] - p_1d[z-1]
        var_sum += 1/2*(var_1d[z-1]+var_1d[z])*dx

    return var_sum/(p_1d[-1]-p_1d[0])


def REF_BL_measures_calc_plev(T, q, sp, T2m, q2m, p_level):
    len_y = T.shape[1]
    len_x = T.shape[2]

    thetae_bl_array = np.zeros((len_y, len_x))*np.nan
    thetae_lt_array = np.copy(thetae_bl_array)
    thetae_sat_lt_array = np.copy(thetae_bl_array)

    # loop for lat-lon grids
    for j in np.arange(len_y):
        for i in np.arange(len_x):

            sfc_p = sp[j,i] # surface pressure
            pbl_p = sfc_p - 100 # define pbl top: pressure level 100hPa above the surface

            if pbl_p >= 500: # low-troposphere upper bound greater than 500 hPa, OK..

                T_at_sf = T2m[j,i]
                q_at_sf = q2m[j,i]

                idp_sfc = np.argmin(np.abs(sfc_p - p_level))
                if (idp_sfc < len(p_level)-1) and (sfc_p >= 1000): # if surface pressure >= 1000 hPa
                    T_above_sf = T[:,j,i]
                    q_above_sf = q[:,j,i]
                    p_above_sf = p_level[:]

                    T_1d = np.hstack((np.array([T_at_sf]), T_above_sf))
                    q_1d = np.hstack((np.array([q_at_sf]), q_above_sf))
                    pressure_1d = np.hstack((np.array([sfc_p]), p_above_sf))

                elif (idp_sfc < len(p_level)-1) and (sfc_p < 1000): # surface pressure < 1000 hPa
                    T_above_sf = T[idp_sfc:,j,i] #[sfc -> top]
                    q_above_sf = q[idp_sfc:,j,i]
                    p_above_sf = p_level[idp_sfc:]

                    T_1d = np.hstack((np.array([T_at_sf]), T_above_sf))
                    q_1d = np.hstack((np.array([q_at_sf]), q_above_sf))
                    pressure_1d = np.hstack((np.array([sfc_p]), p_above_sf))

                else:
                    T_above_sf = T[idp_sfc+1:,j,i]
                    q_above_sf = q[idp_sfc+1:,j,i]
                    p_above_sf = p_level[idp_sfc+1:]

                    T_1d = np.hstack((np.array([T_at_sf]), T_above_sf))
                    q_1d = np.hstack((np.array([q_at_sf]), q_above_sf))
                    pressure_1d = np.hstack((np.array([sfc_p]), p_above_sf))

                if np.any(np.diff(pressure_1d) > 0):
                    T_1d = np.hstack((np.array([T_at_sf]), np.flip(T_above_sf[:len(p_level)])))
                    q_1d = np.hstack((np.array([q_at_sf]), np.flip(q_above_sf[:len(p_level)])))
                    pressure_1d = np.hstack((np.array([sfc_p]), np.flip(p_above_sf[:len(p_level)])))

                pressure_val = np.hstack((pressure_1d, np.array([pbl_p]), np.array([500])))
                pressure_val = np.unique(np.sort(pressure_val))[::-1]
                T_1d_interp = np.interp(pressure_val[::-1], pressure_1d[::-1], T_1d[::-1])[::-1]
                q_1d_interp = np.interp(pressure_val[::-1], pressure_1d[::-1], q_1d[::-1])[::-1]

                idp_pbl = np.where(pressure_val == pbl_p)[0][0]
                q_bl = q_1d_interp[:idp_pbl+1]
                T_bl = T_1d_interp[:idp_pbl+1]
                p_bl = pressure_val[:idp_pbl+1]

                idp_500 = np.where(pressure_val == 500.)[0][0]
                q_lt = q_1d_interp[idp_pbl:idp_500+1]
                T_lt = T_1d_interp[idp_pbl:idp_500+1]
                p_lt = pressure_val[idp_pbl:idp_500+1]

                thetae_bl = REF_theta_e_calc(T_bl, q_bl, p_bl)
                thetae_lt = REF_theta_e_calc(T_lt, q_lt, p_lt)
                qsat_lt = REF_qs_calc(T_lt, p_lt)
                thetae_sat_lt = REF_theta_e_calc(T_lt, qsat_lt, p_lt)

                if (len(thetae_bl) > 1) & (len(thetae_lt) > 1) :

                    thetae_bl_array[j,i] = REF_layer_average_trapz(thetae_bl, p_bl)
                    thetae_lt_array[j,i] = REF_layer_average_trapz(thetae_lt, p_lt)
                    thetae_sat_lt_array[j,i] = REF_layer_average_trapz(thetae_sat_lt, p_lt)

    return (thetae_bl_array, thetae_lt_array, thetae_sat_lt_array)


# ---------------------------------------------------------------------------------------------------------------------------------
# Independent per-column implementation of the paper definition (no clipping arithmetic: merged grid + np.interp + trapezoids)
# ---------------------------------------------------------------------------------------------------------------------------------
def slow_column(p_lev_pa, t_lev, q_lev, ps_pa, t2, q2, pbl=10000.0, top=50000.0, theta_e0=340.0):
    """B_L components and layer means of one column; NaN where the definition gives none. Pressures in Pa, the thermodynamics of the reference."""
    nan = dict(BL_CAPE=np.nan, BL_SUBSAT=np.nan, thetae_bl=np.nan, thetae_lt=np.nan, thetae_sat_lt=np.nan)
    if not (np.isfinite(ps_pa) and np.isfinite(t2) and np.isfinite(q2)):
        return nan
    # Nodes: the surface and every finite level above the ground, sorted by decreasing pressure
    nodes = [(ps_pa, t2, q2)] + [(p, t, q) for p, t, q in zip(p_lev_pa, t_lev, q_lev) if np.isfinite(p) and np.isfinite(t) and np.isfinite(q) and p < ps_pa]
    nodes.sort(key=lambda n: -n[0])
    P, T, Q = (np.array([n[k] for n in nodes]) for k in range(3))
    if ps_pa - pbl <= top or P.min() > top:
        return nan

    def layer(bot, upper, saturated):
        """Trapezoidal mean of theta_e (or theta_e*) on the merged grid between bot and upper (Pa)."""
        pts = np.array(sorted({bot, upper} | {x for x in P if upper < x < bot}, reverse=True))
        ti = np.interp(pts[::-1], P[::-1], T[::-1])[::-1]
        qi = np.interp(pts[::-1], P[::-1], Q[::-1])[::-1]
        if saturated:
            qi = REF_qs_calc(ti, pts / 100.0)
        f = REF_theta_e_calc(ti, qi, pts / 100.0)
        return sum(0.5 * (f[k] + f[k + 1]) * (pts[k] - pts[k + 1]) for k in range(len(pts) - 1)) / (bot - upper)

    bl = layer(ps_pa, ps_pa - pbl, False)
    lt = layer(ps_pa - pbl, top, False)
    lts = layer(ps_pa - pbl, top, True)
    dpl = ps_pa - pbl - top
    wb = pbl / dpl * math.log((dpl + pbl) / pbl)
    return dict(BL_CAPE=wb * (bl - lts) / lts * theta_e0, BL_SUBSAT=(1 - wb) * (lts - lt) / lts * theta_e0, thetae_bl=bl, thetae_lt=lt, thetae_sat_lt=lts)


# ---------------------------------------------------------------------------------------------------------------------------------
# Synthetic profiles
# ---------------------------------------------------------------------------------------------------------------------------------
def tropical_profile(p_pa, ps_pa, rng, rh_low=0.85, rh_high=0.45):
    """Temperature (K) and specific humidity (kg/kg) of a plausible tropical column at the pressures p_pa (any shape), with random noise."""
    z_like = np.log(ps_pa / p_pa)                                     # ~ height in scale heights
    t = 300.0 - 40.0 * z_like + rng.normal(0, 0.8, np.shape(p_pa))
    rh = np.clip(rh_low + (rh_high - rh_low) * z_like / 0.7 + rng.normal(0, 0.05, np.shape(p_pa)), 0.05, 1.0)
    return t, rh * B.qsat_liquid(t, p_pa)


E3SM_LEVELS_HPA = np.array([925.0, 850.0, 800.0, 700.0, 500.0])


def e3sm_like_maps(ps_hpa, seed=0):
    """Fields of the reference script (5 pressure levels, (plev, lat, lon)) for the surface pressures ps_hpa (2-D, hPa)."""
    rng = np.random.default_rng(seed)
    p3 = E3SM_LEVELS_HPA[:, None, None] * 100.0 * np.ones((1,) + ps_hpa.shape)
    t, q = tropical_profile(p3, ps_hpa[None] * 100.0, rng)
    t2 = 301.0 + rng.normal(0, 0.8, ps_hpa.shape)
    q2 = 0.9 * B.qsat_liquid(t2, ps_hpa * 100.0)
    return t, q, t2, q2


# ---------------------------------------------------------------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------------------------------------------------------------
def test_reference_code_agrees_where_surface_lies_below_all_levels():
    """Over the ocean (ps above 925 hPa) the vectorised function reproduces the reference code to round-off (layer means and the components)."""
    rng = np.random.default_rng(1)
    ps = rng.uniform(930.0, 1030.0, (6, 7))
    t, q, t2, q2 = e3sm_like_maps(ps)
    ref_bl, ref_lt, ref_sat = REF_BL_measures_calc_plev(t, q, ps, t2, q2, E3SM_LEVELS_HPA)
    got = B.lower_tropospheric_buoyancy(t, q, E3SM_LEVELS_HPA * 100.0, ps * 100.0, t2, q2, lev_axis=0, return_layers=True)
    np.testing.assert_allclose(got["thetae_bl"], ref_bl, rtol=1e-12)
    np.testing.assert_allclose(got["thetae_lt"], ref_lt, rtol=1e-12)
    np.testing.assert_allclose(got["thetae_sat_lt"], ref_sat, rtol=1e-12)
    # The components with the reference's (commented-out) formulas and weights, in K
    dpl = ps - 100 - 500
    wb = (100 / dpl) * np.log((dpl + 100) / 100)
    np.testing.assert_allclose(got["BL_CAPE"], wb * (ref_bl - ref_sat) / ref_sat * 340, rtol=1e-10, atol=1e-12)
    np.testing.assert_allclose(got["BL_SUBSAT"], (1 - wb) * (ref_sat - ref_lt) / ref_sat * 340, rtol=1e-10, atol=1e-12)


def test_reference_code_uses_a_level_below_the_ground_for_lower_surface_pressure():
    """At ps = 900 hPa the reference starts the profile at 925 hPa (below the ground) and differs; this module agrees with the paper definition."""
    ps = np.full((1, 1), 900.0)
    t, q, t2, q2 = e3sm_like_maps(ps, seed=3)
    ref_bl, _, _ = REF_BL_measures_calc_plev(t, q, ps, t2, q2, E3SM_LEVELS_HPA)
    got = B.lower_tropospheric_buoyancy(t, q, E3SM_LEVELS_HPA * 100.0, ps * 100.0, t2, q2, lev_axis=0, return_layers=True)
    slow = slow_column(E3SM_LEVELS_HPA * 100.0, t[:, 0, 0], q[:, 0, 0], 90000.0, t2[0, 0], q2[0, 0])
    assert got["thetae_bl"][0, 0] == pytest.approx(slow["thetae_bl"], rel=1e-12)
    assert abs(ref_bl[0, 0] - slow["thetae_bl"]) > 0.05          # the reference value is off


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_random_columns_equal_the_per_column_definition(seed):
    """Hybrid-like levels, random surface pressures (land and ocean), NaN levels, shuffled level order: equal to the slow loop."""
    rng = np.random.default_rng(seed)
    ncol, nlev = 60, 40
    ps = rng.uniform(55000.0, 103000.0, ncol)
    sigma = np.linspace(0.995, 0.25, nlev)
    p = sigma[None, :] * ps[:, None] + rng.uniform(-50, 50, (ncol, nlev))
    t, q = tropical_profile(p, ps[:, None], rng)
    t[rng.random((ncol, nlev)) < 0.08] = np.nan                       # fill values
    t2 = t[:, 0] + rng.normal(0.8, 0.5, ncol)
    t2 = np.where(np.isfinite(t2), t2, 299.0)
    q2 = 0.8 * B.qsat_liquid(t2, ps)
    perm = rng.permutation(nlev)                                      # any level order
    got = B.lower_tropospheric_buoyancy(t[:, perm], q[:, perm], p[:, perm], ps, t2, q2, return_layers=True)
    for i in range(ncol):
        slow = slow_column(p[i], t[i], q[i], ps[i], t2[i], q2[i])
        for key in ("BL_CAPE", "BL_SUBSAT", "thetae_bl", "thetae_lt", "thetae_sat_lt"):
            if np.isnan(slow[key]):
                assert np.isnan(got[key][i]), (i, key)
            else:
                assert got[key][i] == pytest.approx(slow[key], rel=1e-10, abs=1e-10), (i, key)
    assert np.isfinite(got["BL_CAPE"]).sum() > 30 and np.isnan(got["BL_CAPE"]).sum() > 3


def test_saturated_lft_has_no_subsaturation_and_weights_follow_deep_inflow():
    """Saturated LFT with nodes exactly at the layer bounds: BL_SUBSAT = 0; w_B(1000 hPa) = 0.25 ln 5; BL_TOT = BL_CAPE - BL_SUBSAT."""
    p = np.array([900.0, 850.0, 800.0, 700.0, 600.0, 500.0, 400.0]) * 100.0
    t = np.array([295.0, 291.0, 288.0, 282.0, 275.0, 267.0, 255.0])
    q = B.qsat_liquid(t, p)
    out = B.lower_tropospheric_buoyancy(t, q, p, 100000.0, 299.0, 0.018, return_layers=True)
    assert out["BL_SUBSAT"] == pytest.approx(0.0, abs=1e-10)
    assert out["w_b"] == pytest.approx(0.25 * math.log(5.0), rel=1e-14)
    assert out["w_b"] + out["w_l"] == pytest.approx(1.0)
    assert out["BL_TOT"] == pytest.approx(out["BL_CAPE"] - out["BL_SUBSAT"])
    # The numbers quoted in the documentation
    wb, _ = B.deep_inflow_weights(np.array([90000.0, 80000.0, 70000.0]))
    np.testing.assert_allclose(wb, [0.462, 0.549, 0.693], atol=5e-4)


def test_units_fixed_weight_and_nan_rules():
    """m s-2 = K * g / (K theta_e0); w_b fixes the weight; NaN for ps <= 600 hPa, a missing surface node, or a profile below 500 hPa only."""
    rng = np.random.default_rng(7)
    p = np.array([975.0, 925.0, 850.0, 700.0, 600.0, 500.0, 400.0]) * 100.0
    ps = np.array([101000.0, 59000.0, 100000.0, 100000.0])
    t, q = tropical_profile(np.broadcast_to(p, (4, p.size)), ps[:, None], rng)
    t2, q2 = np.array([300.0, 290.0, np.nan, 300.0]), np.full(4, 0.017)
    t[3, 4:] = np.nan                                                  # column 3 ends at 700 hPa
    k = B.lower_tropospheric_buoyancy(t, q, p, ps, t2, q2, return_layers=True)
    m = B.lower_tropospheric_buoyancy(t, q, p, ps, t2, q2, units="m s-2")
    assert np.isfinite(k["BL_CAPE"][0]) and np.isnan(k["BL_CAPE"][1:]).all()
    assert m["BL_SUBSAT"][0] == pytest.approx(k["BL_SUBSAT"][0] * 9.81 / (3.0 * 340.0), rel=1e-14)
    # A fixed weight scales each component by w_fixed / w_deep_inflow (the layer means do not change)
    fixed = B.lower_tropospheric_buoyancy(t, q, p, ps, t2, q2, w_b=0.5, return_layers=True)
    assert fixed["w_b"][0] == 0.5 and fixed["w_l"][0] == 0.5
    assert fixed["BL_CAPE"][0] == pytest.approx(k["BL_CAPE"][0] * 0.5 / k["w_b"][0], rel=1e-12)
    assert fixed["BL_SUBSAT"][0] == pytest.approx(k["BL_SUBSAT"][0] * 0.5 / k["w_l"][0], rel=1e-12)
    with pytest.raises(ValueError):
        B.lower_tropospheric_buoyancy(t, q, p, ps, t2, q2, units="J")


def test_input_layouts_give_the_same_numbers():
    """One profile, columns, (nlev, ny, nx) maps with lev_axis=0, 1-D or full pressure, and the xarray wrapper all agree."""
    import xarray as xr

    rng = np.random.default_rng(11)
    p1 = np.array([1000.0, 975.0, 950.0, 925.0, 900.0, 850.0, 800.0, 700.0, 600.0, 500.0, 400.0]) * 100.0
    ps = rng.uniform(95000.0, 102000.0, (3, 4))
    t, q = tropical_profile(np.broadcast_to(p1, (3, 4, p1.size)), ps[..., None], rng)
    t2, q2 = t[..., 0] + 0.5, q[..., 0] * 1.02
    cols = B.lower_tropospheric_buoyancy(t, q, p1, ps, t2, q2)
    maps = B.lower_tropospheric_buoyancy(np.moveaxis(t, -1, 0), np.moveaxis(q, -1, 0), p1, ps, t2, q2, lev_axis=0)
    full = B.lower_tropospheric_buoyancy(t, q, np.broadcast_to(p1, t.shape), ps, t2, q2)
    one = B.lower_tropospheric_buoyancy(t[1, 2], q[1, 2], p1, ps[1, 2], t2[1, 2], q2[1, 2])
    dims = ("y", "x", "plev")
    ds = B.lower_tropospheric_buoyancy_xr(xr.DataArray(t, dims=dims), xr.DataArray(q, dims=dims), xr.DataArray(p1, dims=("plev",)),
                                          xr.DataArray(ps, dims=dims[:2]), xr.DataArray(t2, dims=dims[:2]), xr.DataArray(q2, dims=dims[:2]), lev_dim="plev")
    for key in B.COMPONENTS:
        np.testing.assert_allclose(maps[key], cols[key], rtol=1e-14)
        np.testing.assert_allclose(full[key], cols[key], rtol=1e-14)
        np.testing.assert_allclose(ds[key].values, cols[key], rtol=1e-14)
        assert one[key] == pytest.approx(cols[key][1, 2], rel=1e-14)
    assert ds["BL_CAPE"].attrs["units"] == "K"


def test_helpers_match_the_reference_and_the_monthly_code():
    """Saturation and theta_e equal the reference functions; q from the dewpoint equals the ERA5 huss formula of the monthly product; hybrid p."""
    from envmonthly.vertical import q_from_dewpoint as monthly_q

    t = np.linspace(180.0, 310.0, 50)
    p = np.linspace(20000.0, 101000.0, 50)
    np.testing.assert_allclose(B.esat_liquid_flatau(t), REF_es_calc(t) * 100.0, rtol=1e-14)
    np.testing.assert_allclose(B.qsat_liquid(t, p), REF_qs_calc(t, p / 100.0), rtol=1e-14)
    q = 0.5 * B.qsat_liquid(t, p)
    np.testing.assert_allclose(B.theta_e_bolton(t, q, p), REF_theta_e_calc(t, q, p / 100.0), rtol=1e-14)
    td = np.linspace(260.0, 300.0, 9)
    np.testing.assert_allclose(B.q_from_dewpoint(td, 100000.0), monthly_q(td, 100000.0), rtol=1e-12)
    pm = B.hybrid_pressure(np.array([0.1, 0.0]), np.array([0.0, 0.99]), np.array([100000.0, 90000.0]))
    np.testing.assert_allclose(pm, [[10000.0, 99000.0], [10000.0, 89100.0]])
