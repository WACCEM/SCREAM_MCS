r"""Lower-tropospheric buoyancy B_L and its two components, B_L,cape and B_L,subsat, from temperature and humidity profiles.

Definition
----------
The empirical lower-tropospheric buoyancy measure of Ahmed & Neelin (2018, 2021), Ahmed, Adames & Neelin (2020) and Adames et al. (2021), in the
form of Tsai et al. (2026, Sect. 2.2, Eq. 1 and 2), is a function of equivalent potential temperatures averaged over two layers:

.. math::

    B_L = \frac{g}{K\,\theta_{e0}} \Big[ \underbrace{w_B \frac{\theta_{e,B} - \theta^*_{e,L}}{\theta^*_{e,L}}\,\theta_{e0}}_{B_{L,cape}}
          - \underbrace{w_L \frac{\theta^*_{e,L} - \theta_{e,L}}{\theta^*_{e,L}}\,\theta_{e0}}_{B_{L,subsat}} \Big],
    \qquad w_B = 1 - w_L

* :math:`\theta_e`, :math:`\theta^*_e`: equivalent potential temperature and saturation equivalent potential temperature (the latter is
  :math:`\theta_e` with the specific humidity replaced by its saturation value).
* :math:`\theta_{e,B}`: :math:`\theta_e` averaged (mass-weighted, i.e. linearly in pressure) over the **boundary layer (BL)**, approximated as the
  lowest ``pbl_depth`` (default 100 hPa) above the surface: from ``ps`` to ``ps - pbl_depth``.
* :math:`\theta_{e,L}`, :math:`\theta^*_{e,L}`: the same over the **lower free troposphere (LFT)**, from the top of the BL to ``lft_top``
  (default 500 hPa).
* :math:`\theta_{e0}` = 340 K is a reference value, :math:`K` = 3.0 a constant, :math:`g` = 9.81 m s-2.
* :math:`B_{L,cape}` is the undilute lower-tropospheric plume buoyancy (analogous to CAPE); :math:`B_{L,subsat}` is the buoyancy lost by
  entraining subsaturated LFT air (positive when the LFT is drier than saturation, zero when it is saturated).
* :math:`B_L = B_{L,cape} - B_{L,subsat}` (Eq. 2 of Tsai et al.).

**Units.** Absorbing the constant :math:`g/(K\theta_{e0})` into :math:`B_L` gives values in kelvin (``units="K"``, the default and the unit of the
figures of Tsai et al. and Paccini et al.):  ``BL_CAPE = w_B (theta_eB - theta*_eL) / theta*_eL * theta_e0``. With ``units="m s-2"`` every
component is multiplied by ``g / (K theta_e0)`` (= 9.81 / 1020 = 0.009618 m s-2 per K with the defaults), the unit of the pre-computed hackathon
files; converting those to K therefore means multiplying by ``K theta_e0 / g`` = 103.98.

Weights: the deep-inflow assumption
-----------------------------------
The weights are the fractions of air that a convecting plume entrains from each layer. For "deep inflow", the plume mass flux grows linearly with
pressure depth from the surface, i.e. equal mass is entrained per unit pressure in both layers. Averaging the BL share of the plume over the LFT
then gives (Ahmed et al. 2020; Adames et al. 2021; Tsai et al. 2026)

.. math::

    w_B = \frac{\Delta p_B}{\Delta p_L} \ln\!\Big(\frac{\Delta p_B + \Delta p_L}{\Delta p_B}\Big), \qquad w_L = 1 - w_B,

with :math:`\Delta p_B` = ``pbl_depth`` (100 hPa) and :math:`\Delta p_L` = ``ps - pbl_depth - lft_top`` (ps - 600 hPa with the defaults).
**The weights therefore depend on the surface pressure:** w_B = 0.40 at ps = 1000 hPa, 0.46 at 900 hPa, 0.55 at 800 hPa and 0.69 at 700 hPa, so
over high terrain the CAPE term weighs more. Tsai et al. note that other weights would only change the slope of B_L in plots that use the two
components as axes; ``w_b`` fixes the weight to a number when wanted.

Thermodynamic formulas (those of the reference code)
----------------------------------------------------
* :math:`\theta_e`: Bolton (1980), eq. 43, with the temperature at the lifting condensation level from eq. 21::

      r = q / (1 - q)                                   mixing ratio (kg/kg) from specific humidity q
      e = p r / (eps + r)                               vapour pressure (hPa, p in hPa), eps = Rd / Rv = 287.04 / 461.5
      T_L = 2840 / (3.5 ln T - ln e - 4.805) + 55       (K)
      theta_e = T (1000 hPa / p)^(0.2854 (1 - 0.28 r)) exp[(3.376 / T_L - 0.00254) 1000 r (1 + 0.81 r)]

* Saturation vapour pressure over **liquid water**: the 8th-order polynomial of Flatau, Walko & Cotton (1992) for T >= -80 C, the Bolton (1980)
  formula 6.112 exp(17.67 T_c / (T_c + 243.5)) hPa below -80 C (as in the reference code); saturation specific humidity
  ``q* = eps e_s / (p - (1 - eps) e_s)``.

The profile and the layer means
-------------------------------
Every column is a list of *nodes* (pressure, T, q): a **surface node** at the surface pressure with the **2-m air temperature and 2-m humidity**,
and the levels above the ground. T and q are interpolated linearly in pressure to the layer bounds (BL top, ``lft_top``), :math:`\theta_e` and
:math:`\theta^*_e` are computed at the nodes and at the bounds, and each layer mean is the trapezoidal integral in pressure divided by the layer
depth (a mass-weighted mean). This is exactly the merged-grid trapezoid of the reference code, written without loops: every segment between two
neighbouring valid nodes is clipped to the layer, T and q are interpolated at the clipped ends, and the trapezoids of all segments are summed.

Input modes (all handled by ``lower_tropospheric_buoyancy``)
------------------------------------------------------------
* **Native hybrid levels** (SCREAM, E3SM): ``p`` is the full 3-D pressure, for example ``hybrid_pressure(hyam, hybm, ps)``
  (``p = hyam * p0 + hybm * ps`` with p0 = 1e5 Pa).
* **Pressure levels** (ERA5, SCREAM output remapped to pressure levels): ``p`` is the 1-D level coordinate in Pa.
* **Named 2-D level fields** (E3SM ``T1000``, ``T950``, ...): stack them along a new level axis and pass the 1-D level pressures.

Any array shape with one vertical axis (``lev_axis``) works: one profile ``(nlev,)``, columns ``(ncol, nlev)``, maps ``(nlev, nlat, nlon)`` with
``lev_axis=0``, time series ``(ntime, ncol, nlev)``, ... Levels may be in any order. ``lower_tropospheric_buoyancy_xr`` wraps the function for
xarray inputs.

Missing values (NaN)
--------------------
* Levels that are NaN (fill values, for example below the ground in remapped output) or at/below the ground (``p >= ps``: values extrapolated
  below the surface) are dropped from the profile; neighbouring valid nodes are joined by linear interpolation.
* A column is NaN when the surface node is missing, when ``ps - pbl_depth <= lft_top`` (the BL top lies above the LFT top, for example over the
  Tibetan Plateau: ps < 600 hPa), or when its valid nodes do not reach ``lft_top``.

Differences from the reference code
-----------------------------------
The algorithm follows the reference source code provided by Wei-Ming Tsai (UCLA) (``buoyancy_calc_E3SMv2_writeout.py``: E3SMv2 output on five
pressure levels, 925, 850, 800, 700 and 500 hPa). Differences:

1. The nodes are sorted by pressure and levels below the ground are dropped. The reference starts the profile at the level *nearest* to the
   surface pressure, which can lie below the ground (ps in 887-925, 825-850, 750-800 or 600-700 hPa); its pressure array is then not
   monotonic and the interpolation to the BL top goes wrong. Over the ocean (ps >= 925 hPa) the two agree to round-off.
2. The surface node uses the **2-m air temperature**. The reference passed the E3SM surface (skin) temperature ``TS`` as ``T2m`` (line 309),
   which over land in daytime is much warmer than the air.
3. The surface node uses the **2-m humidity** of the model (or from the ERA5 2-m dewpoint). The reference extrapolated q linearly in pressure
   from 925 and 850 hPa to a fixed 1000 hPa.
4. Vectorised over all columns and levels (the reference loops in Python over every column).

References
----------
* Adames, A. F., S. W. Powell, F. Ahmed, V. C. Mayta, and J. D. Neelin, 2021: Tropical precipitation evolution in a buoyancy-budget framework.
  J. Atmos. Sci., 78, 509-528.
* Ahmed, F., and J. D. Neelin, 2018: Reverse engineering the tropical precipitation-buoyancy relationship. J. Atmos. Sci., 75, 1587-1608.
* Ahmed, F., A. F. Adames, and J. D. Neelin, 2020: Deep convective adjustment of temperature and moisture. J. Atmos. Sci., 77, 2163-2186.
* Ahmed, F., and J. D. Neelin, 2021: A process-oriented diagnostic to assess precipitation-thermodynamic relations and application to CMIP6
  models. Geophys. Res. Lett., 48, e2021GL094108.
* Bolton, D., 1980: The computation of equivalent potential temperature. Mon. Wea. Rev., 108, 1046-1053.
* Flatau, P. J., R. L. Walko, and W. R. Cotton, 1992: Polynomial fits to saturation vapor pressure. J. Appl. Meteor., 31, 1507-1513.
* Tsai, W.-M., et al., 2026: Geophys. Res. Lett., https://doi.org/10.1029/2025GL121408 (Sect. 2.2: definition of the lower-tropospheric
  buoyancy measure).
"""

from __future__ import annotations

import numpy as np

# ------------------------------------------------------------------------------------------------------------------------------------
# Constants of the reference code
# ------------------------------------------------------------------------------------------------------------------------------------
T_MELT = 273.15                 # K, 0 degC
RD = 287.04                     # J kg-1 K-1, gas constant of dry air
RV = 461.5                      # J kg-1 K-1, gas constant of water vapour
EPS = RD / RV                   # ratio of the gas constants (0.622)
P_REF = 100000.0                # Pa, reference pressure of the potential temperature
EPS_IFS = 287.0597 / 461.5250   # Rd / Rv of the ECMWF model, used to turn the ERA5 2-m dewpoint into specific humidity
# Coefficients of the Flatau et al. (1992) polynomial for the saturation vapour pressure over liquid water (Pa, argument in degC)
_FLATAU_WATER = (0.6105851e03, 0.4440316e02, 0.1430341e01, 0.2641412e-01, 0.2995057e-03, 0.2031998e-05, 0.6936113e-08, 0.2564861e-11,
                 -0.3704404e-13)
COMPONENTS = ("BL_CAPE", "BL_SUBSAT", "BL_TOT")


# ------------------------------------------------------------------------------------------------------------------------------------
# Thermodynamic helpers
# ------------------------------------------------------------------------------------------------------------------------------------
def esat_liquid_flatau(t_k):
    """Saturation vapour pressure over liquid water, as in the reference code.

    The 8th-order polynomial of Flatau, Walko & Cotton (1992) is used for T >= -80 degC, the formula of Bolton (1980),
    ``6.112 exp(17.67 Tc / (Tc + 243.5))`` hPa, below -80 degC.

    Args:
        t_k: temperature in K (array or scalar; NaN allowed).

    Returns:
        saturation vapour pressure in Pa (float64, shape of ``t_k``).
    """
    tc = np.asarray(t_k, dtype=np.float64) - T_MELT
    # Polynomial in degC evaluated with Horner's rule (Pa)
    poly = np.zeros_like(tc)
    for coefficient in _FLATAU_WATER[::-1]:
        poly = poly * tc + coefficient
    # Bolton's formula for very cold air (hPa -> Pa)
    with np.errstate(all="ignore"):
        bolton = 611.2 * np.exp(17.67 * tc / (243.5 + tc))
    return np.where(tc < -80.0, bolton, poly)


def qsat_liquid(t_k, p_pa):
    """Saturation specific humidity over liquid water, ``q* = eps e_s / (p - (1 - eps) e_s)`` (reference code ``qs_calc``).

    Args:
        t_k: temperature in K.
        p_pa: pressure in Pa (broadcast against ``t_k``).

    Returns:
        saturation specific humidity in kg/kg (float64).
    """
    es = esat_liquid_flatau(t_k)
    with np.errstate(all="ignore"):
        return EPS * es / (np.asarray(p_pa, dtype=np.float64) - (1.0 - EPS) * es)


def theta_e_bolton(t_k, q, p_pa):
    """Equivalent potential temperature of Bolton (1980), eq. 43, with the LCL temperature of eq. 21 (reference code ``theta_e_calc``).

    Args:
        t_k: temperature in K.
        q: specific humidity in kg/kg (kg of vapour per kg of moist air).
        p_pa: pressure in Pa (broadcast against ``t_k``).

    Returns:
        equivalent potential temperature in K (float64; NaN where an input is NaN or q <= 0).
    """
    t = np.asarray(t_k, dtype=np.float64)
    q = np.asarray(q, dtype=np.float64)
    p = np.asarray(p_pa, dtype=np.float64)
    with np.errstate(all="ignore"):
        # Mixing ratio and vapour pressure (hPa)
        r = q / (1.0 - q)
        e_hpa = (p / 100.0) * r / (EPS + r)
        # Temperature at the lifting condensation level (Bolton eq. 21)
        t_lcl = 2840.0 / (3.5 * np.log(t) - np.log(e_hpa) - 4.805) + 55.0
        # Exponent of the dry part and the moist factor (Bolton eq. 43; r in g/kg inside the exponential)
        chi = 0.2854 * (1.0 - 0.28 * r)
        return t * np.power(P_REF / p, chi) * np.exp((3.376 / t_lcl - 0.00254) * r * 1000.0 * (1.0 + 0.81 * r))


def q_from_dewpoint(td_k, p_pa):
    """Specific humidity from the dewpoint and the pressure, with Tetens' formula over water as in the ECMWF model (ERA5 2-m dewpoint).

    ``e = 611.21 exp(17.502 (Td - 273.16) / (Td - 32.19))`` Pa, ``q = eps e / (p - (1 - eps) e)`` with the IFS eps; the same formula as
    ``monthly/envmonthly/vertical.py:q_from_dewpoint`` (ERA5 ``huss``).

    Args:
        td_k: dewpoint in K.
        p_pa: pressure in Pa (for the 2-m humidity: the surface pressure).

    Returns:
        specific humidity in kg/kg (float64).
    """
    td = np.asarray(td_k, dtype=np.float64)
    with np.errstate(all="ignore"):
        # Vapour pressure at the dewpoint (Pa) and specific humidity, with the IFS ratio of the gas constants
        e = 611.21 * np.exp(17.502 * (td - 273.16) / (td - 32.19))
        return EPS_IFS * e / (np.asarray(p_pa, dtype=np.float64) - (1.0 - EPS_IFS) * e)


def hybrid_pressure(hyam, hybm, ps, p0=100000.0):
    """Mid-level pressure of hybrid sigma-pressure coordinates, ``p = hyam * p0 + hybm * ps`` (E3SM / EAMxx convention).

    Checked on SCREAM output: with p0 = 1e5 Pa (the files have no ``P0``) this reproduces the model ``p_mid`` and ``VapWaterPath``.

    Args:
        hyam: hybrid A coefficients of the levels, shape (nlev,) (dimensionless).
        hybm: hybrid B coefficients of the levels, shape (nlev,).
        ps: surface pressure in Pa, any shape (horizontal).
        p0: reference pressure in Pa (default 100000.0; use the file's ``P0`` when it has one).

    Returns:
        pressure in Pa, shape ``ps.shape + (nlev,)`` (vertical axis last), float64.
    """
    ps = np.asarray(ps, dtype=np.float64)
    return np.asarray(hyam, dtype=np.float64) * float(p0) + np.asarray(hybm, dtype=np.float64) * ps[..., None]


def deep_inflow_weights(ps, pbl_depth=10000.0, lft_top=50000.0):
    """Weights of the boundary layer and the lower free troposphere under the deep-inflow assumption.

    ``w_B = (dp_B / dp_L) ln((dp_B + dp_L) / dp_B)``, ``w_L = 1 - w_B`` with dp_B = ``pbl_depth`` and dp_L = ``ps - pbl_depth - lft_top``: the
    plume mass flux grows linearly with pressure depth, so equal mass is entrained per unit pressure in both layers.

    Args:
        ps: surface pressure in Pa (any shape).
        pbl_depth: BL depth in Pa (default 10000.0 = 100 hPa).
        lft_top: pressure of the top of the LFT in Pa (default 50000.0 = 500 hPa).

    Returns:
        (w_b, w_l), float64 arrays of the shape of ``ps``; NaN where dp_L <= 0.
    """
    dp_b = float(pbl_depth)
    dp_l = np.asarray(ps, dtype=np.float64) - dp_b - float(lft_top)
    with np.errstate(all="ignore"):
        w_b = np.where(dp_l > 0, dp_b / dp_l * np.log((dp_l + dp_b) / dp_b), np.nan)
    return w_b, 1.0 - w_b


# ------------------------------------------------------------------------------------------------------------------------------------
# Layer means of a profile (vectorised trapezoid)
# ------------------------------------------------------------------------------------------------------------------------------------
def _interpolate_at(p, t, q, valid, x):
    """Temperature and specific humidity at the pressure ``x`` of every column, linear in pressure between the two valid nodes around it.

    Args:
        p, t, q: node pressure (Pa), temperature (K) and specific humidity (kg/kg), shape (ncol, nnode), sorted by decreasing pressure with the
            valid nodes first.
        valid: bool (ncol, nnode), the valid nodes.
        x: pressure in Pa, shape (ncol,), between the first (surface) node and the last valid node.

    Returns:
        (t_x, q_x), float64 arrays (ncol,).
    """
    rows = np.arange(p.shape[0])
    # Index k of the segment [node k, node k+1] with p[k] > x >= p[k+1] (k = 0 when x is the surface pressure itself)
    k = np.clip((valid & (p > x[:, None])).sum(axis=1) - 1, 0, p.shape[1] - 2)
    p0, p1 = p[rows, k], p[rows, k + 1]
    with np.errstate(all="ignore"):
        # Fraction of the way from node k to node k+1 (0 at node k, 1 at node k+1)
        a = (p0 - x) / (p0 - p1)
        return t[rows, k] + a * (t[rows, k + 1] - t[rows, k]), q[rows, k] + a * (q[rows, k + 1] - q[rows, k])


def _layer_mean(p, f_node, seg_ok, p_bot, p_top, f_bot, f_top):
    """Mass-weighted mean of theta_e (or theta_e*) between two pressures, by trapezoids on the merged grid (nodes inside the layer + its bounds).

    Every segment between neighbouring valid nodes is clipped to the layer; a clipped end takes the value at the layer bound (``f_bot`` or
    ``f_top``, computed from T and q interpolated there), an unclipped end the value at the node. This is the trapezoid of the reference code on
    the merged grid, for all columns at once.

    Args:
        p: node pressure in Pa, shape (ncol, nnode), sorted by decreasing pressure with the valid nodes first.
        f_node: theta_e (or theta_e*) at the nodes in K, shape (ncol, nnode).
        seg_ok: bool (ncol, nnode - 1), True where both ends of the segment between node k and k+1 are valid.
        p_bot, p_top: bottom and top pressure of the layer in Pa, shape (ncol, 1) (p_bot > p_top).
        f_bot, f_top: theta_e (or theta_e*) at the bottom and top bound in K, shape (ncol, 1).

    Returns:
        layer mean in K, shape (ncol,) (NaN where the layer has no segment).
    """
    with np.errstate(all="ignore"):
        # Segment ends: the higher pressure (lower node) and the lower pressure (upper node)
        p_hi, p_lo = p[:, :-1], p[:, 1:]
        # Clip every segment to the layer; segments outside it get zero width
        width = np.minimum(p_hi, p_bot) - np.maximum(p_lo, p_top)
        use = seg_ok & (width > 0)
        # Values at the clipped ends: the node value where the node lies inside the layer, the bound value where the segment was cut
        f_hi = np.where(p_hi <= p_bot, f_node[:, :-1], f_bot)
        f_lo = np.where(p_lo >= p_top, f_node[:, 1:], f_top)
        # Trapezoids of all segments inside the layer, divided by the layer depth
        integral = np.where(use, 0.5 * (f_hi + f_lo) * width, 0.0).sum(axis=1)
        return np.where(use.any(axis=1), integral / (p_bot[:, 0] - p_top[:, 0]), np.nan)


# ------------------------------------------------------------------------------------------------------------------------------------
# Main function
# ------------------------------------------------------------------------------------------------------------------------------------
def lower_tropospheric_buoyancy(t, q, p, ps, t_2m, q_2m, lev_axis=-1, pbl_depth=10000.0, lft_top=50000.0, theta_e0=340.0, kappa=3.0, g=9.81,
                                w_b=None, units="K", return_layers=False):
    """Lower-tropospheric buoyancy B_L = B_L,cape - B_L,subsat of every column (see the module docstring for the definition and references).

    Args:
        t: air temperature on the levels in K; any shape with one vertical axis ``lev_axis`` (for example (nlev,), (ncol, nlev),
            (nlev, nlat, nlon), (ntime, ncol, nlev)).
        q: specific humidity on the levels in kg/kg (kg of vapour per kg of moist air), same shape as ``t``.
        p: pressure of the levels in Pa: either 1-D (nlev,) (pressure-level data) or the full shape of ``t`` (native hybrid levels, for
            example ``hybrid_pressure(hyam, hybm, ps)`` moved to ``lev_axis``).
        ps: surface pressure in Pa, shape of ``t`` without the vertical axis (or broadcastable to it).
        t_2m: 2-m air temperature in K (not the skin temperature), horizontal shape as ``ps``.
        q_2m: 2-m specific humidity in kg/kg, horizontal shape as ``ps`` (from a dewpoint: ``q_from_dewpoint(td_2m, ps)``).
        lev_axis: index of the vertical axis of ``t``, ``q`` (and of a full ``p``) (default -1).
        pbl_depth: depth of the boundary layer in Pa (default 10000.0 = 100 hPa): the BL is ``ps .. ps - pbl_depth``.
        lft_top: top of the lower free troposphere in Pa (default 50000.0 = 500 hPa): the LFT is ``ps - pbl_depth .. lft_top``.
        theta_e0: reference equivalent potential temperature in K (default 340.0).
        kappa: the constant K of the definition (default 3.0; only used for ``units="m s-2"``).
        g: gravitational acceleration in m s-2 (default 9.81; only used for ``units="m s-2"``).
        w_b: weight of the BL; None (default) = deep-inflow weights from ``ps`` (``deep_inflow_weights``), a number = fixed weight (w_L = 1 - w_b).
        units: ``"K"`` (default; the constant g / (K theta_e0) absorbed) or ``"m s-2"``.
        return_layers: also return the layer means and the weights (default False).

    Returns:
        dict of float64 arrays of the horizontal shape (``t`` without the vertical axis):
            ``BL_CAPE``, ``BL_SUBSAT``, ``BL_TOT`` (= BL_CAPE - BL_SUBSAT) in ``units``;
            with ``return_layers``: ``thetae_bl`` (theta_e of the BL), ``thetae_lt`` (theta_e of the LFT), ``thetae_sat_lt`` (theta_e* of the LFT),
            all in K, and ``w_b``, ``w_l`` (dimensionless).
        NaN where the surface node is missing, where ``ps - pbl_depth <= lft_top``, or where the valid levels do not reach ``lft_top``.

    Raises:
        ValueError: shapes that do not fit, or an unknown ``units``.
    """
    if units not in ("K", "m s-2"):
        raise ValueError(f"units must be 'K' or 'm s-2', not {units!r}")

    # ---- Inputs: vertical axis last, horizontal dimensions flattened to columns ----------------------------------------------------
    t = np.moveaxis(np.asarray(t, dtype=np.float64), lev_axis, -1)
    q = np.moveaxis(np.asarray(q, dtype=np.float64), lev_axis, -1)
    if q.shape != t.shape:
        raise ValueError(f"t and q must have the same shape, not {t.shape} and {q.shape}")
    hshape, nlev = t.shape[:-1], t.shape[-1]
    p = np.asarray(p, dtype=np.float64)
    if p.ndim == 1:
        # Pressure-level data: one pressure per level, the same in every column
        if p.size != nlev:
            raise ValueError(f"1-D p has {p.size} levels, t has {nlev}")
        p = np.broadcast_to(p, t.shape)
    else:
        # Native levels: a pressure for every column and level
        p = np.broadcast_to(np.moveaxis(p, lev_axis, -1), t.shape)
    # Surface pressure, 2-m temperature and humidity of every column
    ps = np.broadcast_to(np.asarray(ps, dtype=np.float64), hshape)
    t_2m = np.broadcast_to(np.asarray(t_2m, dtype=np.float64), hshape)
    q_2m = np.broadcast_to(np.asarray(q_2m, dtype=np.float64), hshape)
    ncol = int(np.prod(hshape, dtype=np.int64))
    ps_c = ps.reshape(ncol)

    # ---- Nodes: the surface node (ps, T_2m, q_2m) followed by the levels -------------------------------------------------------------
    node_p = np.concatenate([ps_c[:, None], p.reshape(ncol, nlev)], axis=1)
    node_t = np.concatenate([t_2m.reshape(ncol, 1), t.reshape(ncol, nlev)], axis=1)
    node_q = np.concatenate([q_2m.reshape(ncol, 1), q.reshape(ncol, nlev)], axis=1)
    # Valid nodes: finite values and positive pressure; levels must lie above the ground (p < ps; values at or below it are extrapolated).
    # After the sort below a level under the ground would lie outside both layers anyway (they start at ps, where the surface node is),
    # so this only keeps such levels out of the node count; the sort by pressure is what avoids the reference code's below-ground profile.
    valid = np.isfinite(node_p) & np.isfinite(node_t) & np.isfinite(node_q) & (node_p > 0)
    valid[:, 1:] &= node_p[:, 1:] < ps_c[:, None]
    surface_ok = valid[:, 0]

    # ---- Sort the nodes by decreasing pressure with the valid nodes first (one argsort, no loop) -------------------------------------
    key = np.where(valid, -node_p, np.inf)
    order = np.argsort(key, axis=1, kind="stable")
    node_p = np.take_along_axis(node_p, order, axis=1)
    node_t = np.take_along_axis(node_t, order, axis=1)
    node_q = np.take_along_axis(node_q, order, axis=1)
    valid = np.take_along_axis(valid, order, axis=1)
    # A column must reach the top of the LFT with a valid node (otherwise the LFT mean would be extrapolated)
    reaches_top = (valid & (node_p <= float(lft_top))).any(axis=1)
    # Keep only the nodes up to the first one at or above lft_top in the deepest column (levels higher up never enter the layers)
    n_below_top = (valid & (node_p > float(lft_top))).sum(axis=1)
    keep = int(min(node_p.shape[1], (n_below_top.max() if ncol else 0) + 1))
    keep = max(keep, 2)
    node_p, node_t, node_q, valid = node_p[:, :keep], node_t[:, :keep], node_q[:, :keep], valid[:, :keep]
    # Segments between neighbouring valid nodes (valid nodes form a prefix, so both ends valid = segment inside that prefix)
    seg_ok = valid[:, :-1] & valid[:, 1:]

    # ---- Layer bounds: BL from ps to ps - pbl_depth, LFT from the BL top to lft_top ----------------------------------------------------
    p_bl_bot = ps_c[:, None]
    p_bl_top = ps_c[:, None] - float(pbl_depth)
    p_lt_top = np.full((ncol, 1), float(lft_top))
    # The BL top must lie below the LFT top (ps > pbl_depth + lft_top, i.e. ps > 600 hPa with the defaults)
    column_ok = surface_ok & reaches_top & (p_bl_top[:, 0] > float(lft_top))

    # ---- theta_e and theta_e* at the nodes (computed once, shared by all segments) ---------------------------------------------------------
    thetae_node = theta_e_bolton(node_t, node_q, node_p)
    thetae_sat_node = theta_e_bolton(node_t, qsat_liquid(node_t, node_p), node_p)
    # ---- theta_e and theta_e* at the layer bounds, from T and q interpolated linearly in pressure ----------------------------------------
    bounds = {}
    # Loop over the three bounds (BL bottom = ps, BL top, LFT top), each vectorised over all columns
    for name, x in (("bl_bot", p_bl_bot[:, 0]), ("bl_top", p_bl_top[:, 0]), ("lt_top", p_lt_top[:, 0])):
        t_x, q_x = _interpolate_at(node_p, node_t, node_q, valid, x)
        bounds[name] = (theta_e_bolton(t_x, q_x, x)[:, None], theta_e_bolton(t_x, qsat_liquid(t_x, x), x)[:, None])

    # ---- Layer means: theta_e of the BL, theta_e and theta_e* of the LFT ---------------------------------------------------------------
    thetae_bl = _layer_mean(node_p, thetae_node, seg_ok, p_bl_bot, p_bl_top, bounds["bl_bot"][0], bounds["bl_top"][0])
    thetae_lt = _layer_mean(node_p, thetae_node, seg_ok, p_bl_top, p_lt_top, bounds["bl_top"][0], bounds["lt_top"][0])
    thetae_sat_lt = _layer_mean(node_p, thetae_sat_node, seg_ok, p_bl_top, p_lt_top, bounds["bl_top"][1], bounds["lt_top"][1])
    thetae_bl, thetae_lt, thetae_sat_lt = (np.where(column_ok, x, np.nan) for x in (thetae_bl, thetae_lt, thetae_sat_lt))

    # ---- Weights: deep inflow (w_B from the BL and LFT thicknesses; equal mass entrained per unit pressure), or a fixed w_B ---------------
    if w_b is None:
        weight_b, weight_l = deep_inflow_weights(ps_c, pbl_depth, lft_top)
    else:
        weight_b = np.full(ncol, float(w_b))
        weight_l = 1.0 - weight_b
    weight_b, weight_l = np.where(column_ok, weight_b, np.nan), np.where(column_ok, weight_l, np.nan)

    # ---- The components in K: BL_CAPE = w_B (theta_eB - theta*_eL) / theta*_eL theta_e0, BL_SUBSAT = w_L (theta*_eL - theta_eL) / theta*_eL theta_e0
    with np.errstate(all="ignore"):
        cape = weight_b * (thetae_bl - thetae_sat_lt) / thetae_sat_lt * float(theta_e0)
        subsat = weight_l * (thetae_sat_lt - thetae_lt) / thetae_sat_lt * float(theta_e0)
    # In m s-2 the constant g / (K theta_e0) is applied to both components
    if units == "m s-2":
        factor = float(g) / (float(kappa) * float(theta_e0))
        cape, subsat = cape * factor, subsat * factor

    # ---- Output arrays of the horizontal shape ------------------------------------------------------------------------------------
    out = {"BL_CAPE": cape.reshape(hshape), "BL_SUBSAT": subsat.reshape(hshape), "BL_TOT": (cape - subsat).reshape(hshape)}
    if return_layers:
        out.update(thetae_bl=thetae_bl.reshape(hshape), thetae_lt=thetae_lt.reshape(hshape), thetae_sat_lt=thetae_sat_lt.reshape(hshape),
                   w_b=weight_b.reshape(hshape), w_l=weight_l.reshape(hshape))
    return out


def lower_tropospheric_buoyancy_xr(t, q, p, ps, t_2m, q_2m, lev_dim="lev", return_layers=False, **kwargs):
    """xarray wrapper of ``lower_tropospheric_buoyancy``: DataArrays in, a Dataset out (works lazily with dask chunks along non-vertical dims).

    Args:
        t, q: DataArrays with the vertical dimension ``lev_dim`` (K, kg/kg).
        p: DataArray of the pressure in Pa, either 1-D along ``lev_dim`` or with the dimensions of ``t``.
        ps, t_2m, q_2m: DataArrays without ``lev_dim`` (Pa, K, kg/kg).
        lev_dim: name of the vertical dimension (default ``"lev"``).
        return_layers: also return the layer means and weights (default False).
        **kwargs: the parameters of ``lower_tropospheric_buoyancy`` (pbl_depth, lft_top, theta_e0, kappa, g, w_b, units).

    Returns:
        ``xarray.Dataset`` with ``BL_CAPE``, ``BL_SUBSAT``, ``BL_TOT`` (and the layer variables), with units and long names.
    """
    import xarray as xr

    names = list(COMPONENTS) + (["thetae_bl", "thetae_lt", "thetae_sat_lt", "w_b", "w_l"] if return_layers else [])

    def _core(t_, q_, p_, ps_, t2_, q2_):
        """apply_ufunc kernel: the vertical dimension is last (moved there by xarray); returns a tuple in the order of ``names``."""
        result = lower_tropospheric_buoyancy(t_, q_, p_, ps_, t2_, q2_, lev_axis=-1, return_layers=return_layers, **kwargs)
        return tuple(result[n] for n in names)

    # p is 1-D along the vertical (pressure levels) or full (hybrid levels): in both cases its only core dimension is lev_dim
    outputs = xr.apply_ufunc(_core, t, q, p, ps, t_2m, q_2m,
                             input_core_dims=[[lev_dim], [lev_dim], [lev_dim], [], [], []], output_core_dims=[[] for _ in names],
                             dask="parallelized", output_dtypes=[np.float64] * len(names))
    units = kwargs.get("units", "K")
    attrs = {"BL_CAPE": ("Lower-tropospheric buoyancy, CAPE-like component (w_B (theta_eB - theta*_eL) / theta*_eL theta_e0)", units),
             "BL_SUBSAT": ("Lower-tropospheric buoyancy, subsaturation component (w_L (theta*_eL - theta_eL) / theta*_eL theta_e0)", units),
             "BL_TOT": ("Lower-tropospheric buoyancy B_L = BL_CAPE - BL_SUBSAT", units),
             "thetae_bl": ("Equivalent potential temperature averaged over the boundary layer", "K"),
             "thetae_lt": ("Equivalent potential temperature averaged over the lower free troposphere", "K"),
             "thetae_sat_lt": ("Saturation equivalent potential temperature averaged over the lower free troposphere", "K"),
             "w_b": ("Weight of the boundary layer (deep inflow)", "1"), "w_l": ("Weight of the lower free troposphere", "1")}
    ds = xr.Dataset({n: o for n, o in zip(names, outputs)})
    for n in names:
        ds[n].attrs = {"long_name": attrs[n][0], "units": attrs[n][1]}
    return ds
