"""Configuration of the coarsening and histogram steps.

Two YAML files are merged: ``config/common.yaml`` (grids, weights, compression, land mask, bin sets, regions; shared by all datasets) and one
file per dataset (``config/OBS.yaml``, ``config/3km_CTL.yaml``, ...) with the input files, the period, the calendar, the output place and the
Slurm settings. A dataset file may also hold a ``hist:`` or ``coarsen:`` section whose keys replace the ones of ``common.yaml`` (for example a
different list of ``regions``).

The names of the histogram categories, surfaces and statistics are fixed (``CATEGORIES``, ``SURFACES``, ``STATS``): the order is the order of the
dimensions in the histogram files.
"""

from __future__ import annotations

import datetime as dt
import glob
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import yaml

from .ncotools import DEFAULT_NCO_BIN

# Names and order of the dimensions of the histogram files
CATEGORIES = ("total", "mcs_nn", "mcs_frac", "mcs_rain")
SURFACES = ("all", "ocean", "land", "coast")
STATS = ("count", "count_area", "rain", "rain_area")
CALENDARS = ("standard", "noleap")


class ConfigError(ValueError):
    """The configuration is inconsistent (the message names the file and the key)."""


@dataclass(frozen=True)
class GridSpec:
    """A regular lat-lon grid given by the edges of its outermost cells and the cell sizes (degrees).

    ``name`` short name used in file names; ``lat_min`` .. ``lon_max`` outer edges; ``dlat``, ``dlon`` cell sizes. Cell centres are at
    ``edge + (i + 0.5) * d``; latitude increases with the index (the order of the pixel files).
    """

    name: str
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    dlat: float
    dlon: float

    @property
    def nlat(self):
        """Number of latitude rows (the extent must be a whole number of cells)."""
        return _whole((self.lat_max - self.lat_min) / self.dlat, f"grid {self.name}: latitude extent / dlat")

    @property
    def nlon(self):
        """Number of longitude columns (the extent must be a whole number of cells)."""
        return _whole((self.lon_max - self.lon_min) / self.dlon, f"grid {self.name}: longitude extent / dlon")

    def lat(self):
        """Cell-centre latitudes (float64, ascending)."""
        return self.lat_min + (np.arange(self.nlat) + 0.5) * self.dlat

    def lon(self):
        """Cell-centre longitudes (float64, ascending)."""
        return self.lon_min + (np.arange(self.nlon) + 0.5) * self.dlon


def _whole(x, what):
    """``x`` as an int; raises ``ConfigError`` when it is not a whole number (to 1e-6)."""
    if abs(x - round(x)) > 1e-6 or round(x) < 1:
        raise ConfigError(f"{what} = {x} is not a positive whole number")
    return int(round(x))


@dataclass(frozen=True)
class BinSet:
    """One set of rain-rate bins (mm/h).

    ``kind`` is ``"log"`` (``per_decade`` bins per factor 10 between ``10**min_exp`` and ``10**max_exp``) or ``"linear"`` (width ``step`` from
    ``lo`` to ``hi``). The edges are computed from integers (``10**(k/per_decade)`` and ``k/inv_step``) so that decade edges such as 0.1, 1 and
    10 are exact doubles.
    """

    name: str
    kind: str
    per_decade: int = 0
    min_exp: int = 0
    max_exp: int = 0
    step: float = 0.0
    lo: float = 0.0
    hi: float = 0.0

    def edges(self):
        """Bin edges (float64, ascending, ``nbins + 1`` values)."""
        if self.kind == "log":
            k = np.arange(self.min_exp * self.per_decade, self.max_exp * self.per_decade + 1)
            return np.power(10.0, k / float(self.per_decade))
        # Linear bins: integer multiples divided by the inverse step, so 0.3 is the double nearest to 0.3
        inv = int(round(1.0 / self.step))
        n = int(round((self.hi - self.lo) * inv))
        return (np.arange(n + 1) + int(round(self.lo * inv))) / float(inv)

    @property
    def nbins(self):
        """Number of bins."""
        return self.edges().size - 1

    def centers(self):
        """Bin centres: geometric mean of the edges for ``log``, arithmetic mean for ``linear``."""
        e = self.edges()
        return np.sqrt(e[:-1] * e[1:]) if self.kind == "log" else 0.5 * (e[:-1] + e[1:])


def make_bin_set(name, raw, where=""):
    """Validate the dictionary of one bin set of the YAML file and return a ``BinSet``.

    Args:
        name: key of the bin set (used in variable names of the histogram files, so letters, digits and underscore only).
        raw: dictionary ``{kind: log, per_decade, min_exp, max_exp}`` or ``{kind: linear, step, min, max}``.
        where: file name for the error messages.

    Returns:
        ``BinSet``.
    """
    if not name.replace("_", "").isalnum():
        raise ConfigError(f"{where}: bin set name '{name}' may only hold letters, digits and underscore")
    kind = raw.get("kind")
    if kind == "log":
        per, lo, hi = int(raw["per_decade"]), int(raw["min_exp"]), int(raw["max_exp"])
        if per < 1 or hi <= lo:
            raise ConfigError(f"{where}: bin set '{name}': per_decade >= 1 and max_exp > min_exp are required")
        return BinSet(name, "log", per_decade=per, min_exp=lo, max_exp=hi)
    if kind == "linear":
        step, lo, hi = float(raw["step"]), float(raw.get("min", 0.0)), float(raw["max"])
        inv = 1.0 / step
        if step <= 0 or abs(inv - round(inv)) > 1e-9 or hi <= lo:
            raise ConfigError(f"{where}: bin set '{name}': step must be 1/integer (0.1, 0.05, 0.01 ...) and max > min")
        return BinSet(name, "linear", step=step, lo=lo, hi=hi)
    raise ConfigError(f"{where}: bin set '{name}': kind must be 'log' or 'linear'")


@dataclass
class Config:
    """A validated configuration of one dataset (the merge of ``common.yaml`` and the dataset file).

    Fields are documented in the YAML templates; derived helpers are the methods below.
    """

    name: str
    label: str
    calendar: str
    start: dt.date
    end: dt.date
    input_glob: str
    out_from: str
    out_to: str
    work_root: Path
    maps_dir: Path
    tmp_dir: Optional[Path]
    nco_bin: str
    python: str
    src_grid: GridSpec
    dst_grid: GridSpec
    coarsen: dict
    landmask: dict
    hist: dict
    bin_sets: dict
    regions: dict
    slurm: dict
    path: str = ""
    extra: dict = field(default_factory=dict)
    exclude_years: frozenset = frozenset()

    # ---- paths --------------------------------------------------------------------------------------------------------------
    def coarse_path(self, native_path):
        """Path of the coarse file of a pixel file: the configured ``replace`` text (``out_from`` -> ``out_to``) applied to the path.

        Args:
            native_path: path of a native-grid pixel file (str or Path).

        Returns:
            Path. Raises ``ConfigError`` if ``out_from`` does not occur exactly once in the path.
        """
        text = str(native_path)
        if text.count(self.out_from) != 1:
            raise ConfigError(f"{self.path}: output.replace[0] = '{self.out_from}' must occur exactly once in {text}")
        return Path(text.replace(self.out_from, self.out_to))

    def months(self, start=None, end=None):
        """``(year, month)`` of the period (or of ``start`` .. ``end``, dates) without the ``exclude_years``."""
        from .files import months_of_period          # imported here: files.py imports this module

        return [m for m in months_of_period(start or self.start, end or self.end) if m[0] not in self.exclude_years]

    def hist_root(self):
        """Folder of the histogram files of this dataset: ``<work_root>/<name>``."""
        return self.work_root / self.name

    def map_path(self, kind):
        """Weight file of the source grid to the target grid for ``kind`` = ``"conserve"`` or ``"neareststod"``."""
        return self.maps_dir / f"map_{self.src_grid.name}_to_{self.dst_grid.name}_{kind}.nc"

    def scrip_path(self, grid):
        """SCRIP file written for a ``GridSpec`` in the maps folder."""
        return self.maps_dir / f"SCRIP_{grid.name}.nc"

    def landmask_coarse_path(self):
        """The land mask coarsened to the target grid."""
        return self.maps_dir / f"landmask_{self.dst_grid.name}.nc"

    def partial_path(self, year, month):
        """Histogram file of one month (written by the histogram step, combined later)."""
        return self.hist_root() / "partial" / f"rainhist_{self.name}_{year:04d}{month:02d}.nc"

    def combined_path(self):
        """Combined histogram file of the whole period."""
        s, e = self.start, self.end
        return self.hist_root() / f"rainrate_hist_{self.name}_{s:%Y%m}_{e:%Y%m}.nc"


def _read_yaml(path):
    """Read a YAML file; the top level must be a mapping."""
    with open(path) as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: the top level must be a mapping")
    return raw


def _need(raw, key, where):
    """``raw[key]`` or a ``ConfigError`` naming the file."""
    if key not in raw:
        raise ConfigError(f"{where}: '{key}' is missing")
    return raw[key]


def _as_date(x, what):
    """A ``datetime.date`` from a date or a ``YYYY-MM-DD`` string."""
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x))
    except ValueError as exc:
        raise ConfigError(f"{what}: '{x}' is not a YYYY-MM-DD date") from exc


def _grid(raw, where):
    """``GridSpec`` from a dictionary with name, lat_min, lat_max, lon_min, lon_max, dlat, dlon."""
    g = GridSpec(str(_need(raw, "name", where)), float(_need(raw, "lat_min", where)), float(_need(raw, "lat_max", where)),
                 float(_need(raw, "lon_min", where)), float(_need(raw, "lon_max", where)), float(_need(raw, "dlat", where)),
                 float(_need(raw, "dlon", where)))
    if g.lat_max <= g.lat_min or g.lon_max <= g.lon_min:
        raise ConfigError(f"{where}: max must be larger than min")
    g.nlat, g.nlon  # noqa: B018 - validates that the extents are whole numbers of cells
    return g


def load_config(path, common_path=None):
    """Read and validate the configuration of one dataset.

    Args:
        path: dataset YAML file (``config/<dataset>.yaml``).
        common_path: ``common.yaml`` (default: the one in the folder of ``path``).

    Returns:
        ``Config``. Raises ``ConfigError`` with the file and key for a missing or inconsistent entry.
    """
    path = Path(path)
    common_path = Path(common_path) if common_path else path.with_name("common.yaml")
    com, ds = _read_yaml(common_path), _read_yaml(path)
    where = str(path)

    # ---- the dataset ----------------------------------------------------------------------------------------------------------
    name = str(_need(ds, "name", where))
    calendar = str(ds.get("calendar", "standard"))
    if calendar not in CALENDARS:
        raise ConfigError(f"{where}: calendar must be one of {CALENDARS}")
    period = _need(ds, "period", where)
    start, end = _as_date(_need(period, "start", where), f"{where}: period.start"), _as_date(_need(period, "end", where), f"{where}: period.end")
    if end < start:
        raise ConfigError(f"{where}: period.end is before period.start")
    inp = _need(ds, "input", where)
    rep = _need(_need(ds, "output", where), "replace", where)
    if not (isinstance(rep, list) and len(rep) == 2):
        raise ConfigError(f"{where}: output.replace must be a list [from, to]")

    # ---- shared settings, replaced key by key by the dataset's own sections ----------------------------------------------------
    coarsen = dict(com.get("coarsen", {}), **ds.get("coarsen", {}))
    hist = dict(com.get("hist", {}), **ds.get("hist", {}))
    for key in ("rnr_thr", "deflate", "chunk_hours", "conservative_vars", "nn_vars", "weight_options", "precip_var", "tb_var", "mcs_var",
                "conserve_alg"):
        _need(coarsen, key, f"{common_path} coarsen")
    if coarsen["conserve_alg"] not in ("ncoaave", "esmfaave", "traave"):
        raise ConfigError(f"{common_path}: coarsen.conserve_alg must be ncoaave, esmfaave or traave")
    if not 0.0 <= float(coarsen["rnr_thr"]) <= 1.0:
        raise ConfigError(f"{common_path}: coarsen.rnr_thr must be in [0, 1]")
    if int(coarsen["chunk_hours"]) < 1:
        raise ConfigError(f"{common_path}: coarsen.chunk_hours must be >= 1")
    bin_raw = _need(hist, "bin_sets", f"{common_path} hist")
    bin_sets = {str(k): make_bin_set(str(k), v, str(common_path)) for k, v in bin_raw.items()}
    if not bin_sets:
        raise ConfigError(f"{common_path}: hist.bin_sets is empty")
    regions = {}
    for rname, box in _need(hist, "regions", f"{common_path} hist").items():
        b = {k: float(_need(box, k, f"{common_path} region {rname}")) for k in ("lonmin", "lonmax", "latmin", "latmax")}
        if b["lonmax"] <= b["lonmin"] or b["latmax"] <= b["latmin"]:
            raise ConfigError(f"{common_path}: region '{rname}': max must be larger than min")
        regions[str(rname)] = b
    if not regions:
        raise ConfigError(f"{common_path}: hist.regions is empty")
    for key in ("ocean_min_water", "land_max_water", "mcs_frac_min", "min_hours_fraction"):
        _need(hist, key, f"{common_path} hist")
    if float(hist["land_max_water"]) >= float(hist["ocean_min_water"]):
        raise ConfigError(f"{common_path}: hist.land_max_water must be below hist.ocean_min_water")
    lm = _need(com, "landmask", str(common_path))
    for key in ("file", "variable"):
        _need(lm, key, f"{common_path} landmask")

    # Years left out of everything (a temporary key while the extraction of the pixel files of those years is incomplete): null / absent = none
    exclude = ds.get("exclude_years") or []
    if not (isinstance(exclude, list) and all(isinstance(y, int) and not isinstance(y, bool) for y in exclude)):
        raise ConfigError(f"{where}: exclude_years must be a list of years (integers) or null")
    outside = [y for y in exclude if not start.year <= y <= end.year]
    if outside:
        raise ConfigError(f"{where}: exclude_years {outside} lie outside the period {start} .. {end}")
    exclude = frozenset(exclude)

    tmp = ds.get("tmp_dir", com.get("tmp_dir"))
    return Config(
        name=name, label=str(ds.get("label", name)), calendar=calendar, start=start, end=end, input_glob=str(_need(inp, "glob", where)),
        out_from=str(rep[0]), out_to=str(rep[1]), work_root=Path(_need(com, "work_root", str(common_path))),
        maps_dir=Path(_need(com, "maps_dir", str(common_path))), tmp_dir=Path(tmp) if tmp else None,
        nco_bin=str(com.get("nco_bin") or DEFAULT_NCO_BIN), python=str(com.get("python", "python")),
        src_grid=_grid(_need(com, "source_grid", str(common_path)), f"{common_path} source_grid"),
        dst_grid=_grid(_need(com, "target_grid", str(common_path)), f"{common_path} target_grid"),
        coarsen=coarsen, landmask=dict(lm), hist=hist, bin_sets=bin_sets, regions=regions, slurm=dict(ds.get("slurm", {})), path=where,
        exclude_years=exclude)


def list_input_paths(cfg):
    """Sorted paths matching the dataset's input glob (an empty list when nothing matches)."""
    return sorted(glob.glob(cfg.input_glob))
