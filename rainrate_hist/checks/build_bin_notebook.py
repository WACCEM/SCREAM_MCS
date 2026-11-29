#!/usr/bin/env python
"""Write ``Notebooks/mcs_resolution/explore_rainrate_hist_bins.ipynb``: how smooth or noisy are different rain-rate bin widths at 1 degree and one year of data?

The notebook reads the combined histogram files of one year (OBS 2010 and E3SM 100 km 2010) that were made with extra bin sets
(``bintest/config/common.yaml``: log 100 per decade, linear 0.01, 0.1 and 1 mm/h), re-bins the fine log bins to 50 / 25 / 20 / 10 per decade, and
compares the PDFs, the Poisson noise, the usable range, and the contribution to the rain amount (exact rain sums against count x bin value).

Run:  python checks/build_bin_notebook.py  (writes the notebook next to the other notebooks; execute it with nbconvert, kernel pyflex26_3)
"""

from pathlib import Path

import nbformat as nbf

OUT = Path(__file__).resolve().parents[2] / "Notebooks" / "mcs_resolution" / "explore_rainrate_hist_bins.ipynb"

cells = []


def md(text):
    """Add a markdown cell."""
    cells.append(nbf.v4.new_markdown_cell(text.strip("\n")))


def code(text):
    """Add a code cell."""
    cells.append(nbf.v4.new_code_cell(text.strip("\n")))


md("""
# Rain-rate bin widths at 1 degree (hourly rain, one year)

**Question.** The old DYAMOND rain-rate PDFs used 1 mm/h bins from 1 to 300 mm/h. At 1 degree the weak rain matters and the E3SM rain rates are
weaker, so finer bins are wanted: how fine can they be before the PDF is noise? Equal-width linear bins of 0.01 mm/h would give 10,000 bins; bins of
equal width in log10(R) are the other option.

**Data.** `calc_rainrate_hist.py` was run on the 1 degree hourly files of 2010 (OBS = IMERG V7 MCSMIP tracking, and E3SM 100 km) with these bin
sets (see `bintest/config/common.yaml`): log-spaced 100 bins per decade from 0.001 to 1000 mm/h, and linear bins of 0.01, 0.1 and 1 mm/h. The
files hold, per month, region, surface (all / ocean / land / coast) and category (total, MCS by the nearest-neighbour mask, MCS by the cell fraction,
MCS rain), the number of cells and the sum of the rain rate in every fine bin. Neighbouring log bins can be added up here (`rainhist.analysis.rebin`),
so one stored histogram gives every coarser log width.

**What is compared** (regions: tropics 20S-20N and 30S-30N; ocean and land separately):
1. the PDF at several widths; 2. the Poisson noise of each bin and the rain rate where bins run out of samples; 3. the contribution of each bin to
the rain amount: the exact sum of the rain of its cells against count x left edge (the old notebook) and count x bin centre.
""")

code("""
# ---- Imports ------------------------------------------------------------------------------------------------------------------------
import sys
import numpy as np
import xarray as xr
import pandas as pd
import matplotlib as mpl
import matplotlib.pyplot as plt
from PIL import Image
from pathlib import Path

sys.path.insert(0, '/global/u1/f/feng045/program/scream/rainrate_hist')
from rainhist import analysis as A
%matplotlib inline
""")

code("""
# ---- Configuration -------------------------------------------------------------------------------------------------------------------
HIST_ROOT = '/pscratch/sd/f/feng045/mcs_rainhist/bintest'                    # combined histogram files of the test year
FIG_DIR = Path('/pscratch/sd/f/feng045/mcs_rainhist/bintest/figures')        # figures
SOURCES = {                                                                  # name -> label, file, colour (palette of the evaluation notebooks)
    'OBS': dict(label='OBS (IMERG)', file=f'{HIST_ROOT}/OBS/rainrate_hist_OBS_201001_201012.nc', color='k'),
    '100km': dict(label='100-km (E3SM ne30)', file=f'{HIST_ROOT}/100km/rainrate_hist_100km_201001_201012.nc', color='limegreen'),
}
REGION = 'tropics'                    # 20S-20N, the box of the tropical MCS subsets ('tropics30' = 30S-30N)
SURFACES = ['ocean', 'land']          # land and ocean are always separate
MIN_RAIN = 0.1                        # mm/h: lowest rain rate of the weak-rain PDFs (the analysis threshold of the earlier work is 1 mm/h)
MIN_RAIN_ANALYSIS = 1.0               # mm/h: the analysis threshold (IMERG is not reliable below it at 0.1 degree)
MIN_COUNT = 100                       # a bin is "usable" when it holds at least this many cells (relative Poisson error <= 10 %)

# Bin options: name -> (stored bin set, edges of the bins to use). Log options are sums of the stored 100 bins per decade.
OPTIONS = {
    'log 100/decade': ('log100', A.log_edges(100)),
    'log 50/decade': ('log100', A.log_edges(50)),
    'log 25/decade': ('log100', A.log_edges(25)),
    'log 20/decade': ('log100', A.log_edges(20)),
    'log 10/decade': ('log100', A.log_edges(10)),
    'linear 0.01 mm/h': ('lin0p01', A.linear_edges(0.01, 0.0, 100.0)),
    'linear 0.1 mm/h': ('lin0p1', A.linear_edges(0.1)),
    'linear 1 mm/h': ('lin1p0', A.linear_edges(1.0)),
}
LOG_OPTIONS = [k for k in OPTIONS if k.startswith('log')]
LIN_OPTIONS = [k for k in OPTIONS if k.startswith('linear')]
STORED_EDGES = {'log100': A.log_edges(100), 'lin0p01': A.linear_edges(0.01, 0.0, 100.0), 'lin0p1': A.linear_edges(0.1), 'lin1p0': A.linear_edges(1.0)}

mpl.rcParams.update({'font.family': 'STIXGeneral', 'mathtext.fontset': 'stix', 'font.size': 12, 'axes.grid': True, 'grid.linestyle': ':'})
FIG_DIR.mkdir(parents=True, exist_ok=True)


def save_fig(fig, name):
    \"\"\"Save a figure as a 24-bit PNG (no alpha channel) in FIG_DIR.

    Args:
        fig: matplotlib figure.
        name: file name without folder (default folder FIG_DIR).
    \"\"\"
    path = FIG_DIR / name
    fig.savefig(path, dpi=150, facecolor='white', bbox_inches='tight')
    Image.open(path).convert('RGB').save(path)
    print('saved', path)
""")

code("""
# ---- Read and sum the months of the year ---------------------------------------------------------------------------------------------------
DS = {n: xr.open_dataset(s['file']) for n, s in SOURCES.items()}                     # combined files (month dimension)
S = {n: A.sum_months(ds) for n, ds in DS.items()}                                   # one sum over the 12 months
for n, ds in DS.items():
    print(f"{n}: {int(ds['hours_found'].sum())} hours found of {int(ds['hours_expected'].sum())}, flagged months: {ds.attrs['flagged_months'] or 'none'}")
""")

code("""
# ---- Helpers -------------------------------------------------------------------------------------------------------------------------------------
def get_hist(source, option, region=REGION, surface='ocean', category='total', stat='count'):
    \"\"\"Re-binned histogram of one source for one bin option.

    Args:
        source: key of SOURCES.
        option: key of OPTIONS.
        region, surface, category: selection in the histogram file (defaults REGION, 'ocean', 'total').
        stat: 'count', 'count_area', 'rain' or 'rain_area' (default 'count').

    Returns:
        (values, edges, extra_above): the sums per bin of the option (numpy array), its edges, and the sum above the last stored edge.
    \"\"\"
    bin_set, edges = OPTIONS[option]
    sel = dict(region=region, surface=surface, category=category, stat=stat)
    fine = S[source][f'hist_{bin_set}'].sel(**sel).values
    above = float(S[source][f'above_{bin_set}'].sel(**sel).values)
    return A.rebin(fine, STORED_EDGES[bin_set], edges), edges, above


def pdf_of(source, option, min_rain=MIN_RAIN, **kw):
    \"\"\"df/dlog10(R) of one option for the cells with R >= min_rain.

    Args:
        source: key of SOURCES.
        option: key of OPTIONS, or 'adaptive' (the stored 100 bins per decade merged from the top until each bin holds MIN_COUNT cells).
        min_rain: lowest rain rate in mm/h (default MIN_RAIN); the density is normalized to the cells at or above it.
        **kw: region, surface, category for get_hist.

    Returns:
        (x, p, counts, edges): bin centres, density, counts per bin and the edges of the bins at or above min_rain.
    \"\"\"
    if option == 'adaptive':
        c100, e100, above = get_hist(source, 'log 100/decade', **kw)
        e = A.adaptive_edges(c100, e100, MIN_COUNT, min_rain=min_rain)
        c = A.rebin(c100, e100, e)
        x, p = A.pdf(c, e, kind='dlog10', extra_above=above)
        return x, p, c, e
    c, e, above = get_hist(source, option, **kw)
    first = int(np.searchsorted(e, min_rain * (1 - 1e-9)))
    x, p = A.pdf(c, e, kind='dlog10', min_rain=min_rain, extra_above=above)
    return x, p, c[first:], e[first:]
""")

md("""
## 1. PDFs at different bin widths (OBS, tropical ocean and land, all rain)

df/dlog10(R) of the hourly rain of the cells with R >= 0.1 mm/h; each curve is the same year summed in different bins. Bins with at least 100 cells are
joined by a line; bins with fewer cells are open circles (relative Poisson error above 10 %, no line: neighbouring bins with one cell each would
look like a flat segment). Top row: log bins, including `adaptive` (the stored 100 per decade merged from the top until every bin has 100 cells).
Bottom row: linear bins of 0.01 and 0.1 mm/h converted to a density per decade (a linear bin is very narrow in log R at high rain rates).
""")

code("""
# ---- Figure 1: PDFs of OBS at the bin options (weak rain: R >= 0.1 mm/h) ----------------------------------------------------------------------------------
styles = {'log 100/decade': ('tab:red', 1.0), 'log 50/decade': ('tab:orange', 1.2), 'log 25/decade': ('tab:green', 1.4), 'log 20/decade': ('tab:blue', 1.8),
          'log 10/decade': ('0.5', 2.0), 'adaptive': ('k', 2.5), 'linear 0.01 mm/h': ('tab:pink', 1.0), 'linear 0.1 mm/h': ('tab:cyan', 1.5)}


def draw_pdf(ax, source, opt, surface, min_rain):
    \"\"\"Draw one PDF: a line through the bins with at least MIN_COUNT cells, open circles for the others.

    Args:
        ax: matplotlib axes.
        source, opt, surface: selection (see pdf_of).
        min_rain: lowest rain rate (mm/h).
    \"\"\"
    x, p, c, _ = pdf_of(source, opt, min_rain=min_rain, surface=surface)
    col, lw = styles[opt]
    good, few = c >= MIN_COUNT, (c > 0) & (c < MIN_COUNT)
    # a line only through consecutive well-sampled bins, circles for the sparse ones
    ax.plot(np.where(good, x, np.nan), np.where(good, p, np.nan), color=col, lw=lw, label=opt)
    ax.plot(x[few], p[few], 'o', mfc='none', mec=col, ms=3.5)


fig, axes = plt.subplots(2, 2, figsize=(13, 9), sharex=True, sharey=True)
for j, surface in enumerate(SURFACES):
    for i, group in enumerate((LOG_OPTIONS + ['adaptive'], ['linear 0.01 mm/h', 'linear 0.1 mm/h', 'adaptive'])):
        ax = axes[i, j]
        for opt in group:
            draw_pdf(ax, 'OBS', opt, surface, MIN_RAIN)
        ax.set_xscale('log')
        ax.set_yscale('log')
        ax.set_xlim(MIN_RAIN, 150)
        ax.set_ylim(1e-7, 3)
        ax.legend(fontsize=9, loc='lower left')
        ax.set_title(f"OBS {REGION}, {surface}, {'log' if i == 0 else 'linear'} bins")
for ax in axes[1]:
    ax.set_xlabel('rain rate (mm/h)')
for ax in axes[:, 0]:
    ax.set_ylabel('df/dlog10(R)')
save_fig(fig, 'pdf_bin_widths_OBS.png')
""")

md("""
The same comparison for the rain of at least **1 mm/h** (the analysis threshold), where the linear 1 mm/h bins can be included: every curve is
normalized to the cells with R >= 1 mm/h.
""")

code("""
# ---- Figure 1b: PDFs of OBS and E3SM 100 km for R >= 1 mm/h, all bin options -----------------------------------------------------------------------------
styles.update({'linear 1 mm/h': ('tab:purple', 2.0)})
fig, axes = plt.subplots(2, 2, figsize=(13, 9), sharex=True, sharey=True)
for i, source in enumerate(SOURCES):
    for j, surface in enumerate(SURFACES):
        ax = axes[i, j]
        for opt in ('log 100/decade', 'log 20/decade', 'adaptive', 'linear 0.1 mm/h', 'linear 1 mm/h'):
            draw_pdf(ax, source, opt, surface, MIN_RAIN_ANALYSIS)
        ax.set_xscale('log')
        ax.set_yscale('log')
        ax.set_xlim(MIN_RAIN_ANALYSIS, 100)
        ax.set_ylim(1e-6, 8)
        ax.set_title(f"{SOURCES[source]['label']} {REGION}, {surface}")
        ax.legend(fontsize=9, loc='lower left')
for ax in axes[1]:
    ax.set_xlabel('rain rate (mm/h)')
for ax in axes[:, 0]:
    ax.set_ylabel('df/dlog10(R)')
save_fig(fig, 'pdf_bin_widths_R_ge_1.png')
""")

md("""
## 2. Noise: relative Poisson error and the last usable rain rate

A bin with n cells has a relative error of about 1/sqrt(n). The table lists, for every bin option, the highest rain rate whose bin still holds
at least 100 cells and the number of empty bins below 50 mm/h (a PDF with empty bins has holes on a log axis). `total` is all cells of the
surface, `mcs` the cells whose nearest-neighbour MCS mask is set.
""")

code("""
# ---- Table: usable range of each bin option ----------------------------------------------------------------------------------------------------
rows = []
for source in SOURCES:
    for surface in SURFACES:
        for category in ('total', 'mcs_frac'):
            for opt in OPTIONS:
                c, e, above = get_hist(source, opt, surface=surface, category=category)
                lower, upper = e[:-1], e[1:]
                use = lower >= MIN_RAIN * (1 - 1e-9)
                ok = use & (c >= MIN_COUNT)
                # the highest rain rate whose bin is usable, and the number of empty bins between MIN_RAIN and 50 mm/h
                r_last = upper[ok].max() if ok.any() else np.nan
                rows.append(dict(source=source, surface=surface, category=category, option=opt, bins_ge_min=int(use.sum()),
                                 n_usable=int(ok.sum()), last_usable_mm_h=r_last, empty_below_50=int((use & (upper <= 50) & (c == 0)).sum()),
                                 median_rel_err_1_to_20=float(np.nanmedian(A.poisson_relative_error(c[use & (lower >= 1) & (upper <= 20)])))))
TABLE = pd.DataFrame(rows)
pd.set_option('display.width', 200, 'display.max_rows', 200)
TABLE.round(3)
""")

code("""
# ---- Figure 2: relative Poisson error of each bin vs rain rate (OBS and E3SM, ocean, all rain) ----------------------------------------------------------
fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), sharey=True)
for ax, source in zip(axes, SOURCES):
    for opt in ('log 100/decade', 'log 20/decade', 'log 10/decade', 'linear 0.01 mm/h', 'linear 0.1 mm/h', 'linear 1 mm/h'):
        c, e, _ = get_hist(source, opt, surface='ocean')
        x = np.sqrt(e[1:] * e[:-1]) if opt.startswith('log') else 0.5 * (e[1:] + e[:-1])
        err = A.poisson_relative_error(c)
        keep = (e[:-1] >= MIN_RAIN) & (c > 0)
        ax.plot(x[keep], err[keep], lw=1.5 if 'log' in opt else 1.0, ls='-' if 'log' in opt else '--', label=opt)
    ax.axhline(0.1, color='gray', lw=1)
    ax.set_xscale('log')
    ax.set_yscale('log')
    ax.set_xlim(MIN_RAIN, 150)
    ax.set_xlabel('rain rate (mm/h)')
    ax.set_title(f"{SOURCES[source]['label']}, {REGION} ocean")
axes[0].set_ylabel('relative error 1/sqrt(n) of a bin')
axes[0].legend(fontsize=9)
save_fig(fig, 'poisson_error_bins.png')
""")

md("""
## 3. Contribution to the rain amount: exact against count x bin value

The old notebook weighted each bin by its *left edge* (`bins_pcp[:-1]` was stored as the coordinate). The new files hold the sum of the rain rate
of the cells in each bin, so the share of a bin is exact. The figure compares, for OBS tropical ocean and 1 mm/h and 20-per-decade bins, the exact
share with count x left edge and count x bin centre.
""")

code("""
# ---- Figure 3: contribution to the rain amount, three ways -------------------------------------------------------------------------------------------
fig, axes = plt.subplots(1, 2, figsize=(13, 4.6))
for ax, opt in zip(axes, ('linear 1 mm/h', 'log 20/decade')):
    cnt, e, _ = get_hist('OBS', opt, surface='ocean', stat='count')
    rain, _, _ = get_hist('OBS', opt, surface='ocean', stat='rain')
    first = int(np.searchsorted(e, 1.0 * (1 - 1e-9)))                       # the user's analysis threshold of 1 mm/h
    lo, hi = e[first:-1], e[first + 1:]
    cnt, rain = cnt[first:], rain[first:]
    centre = np.sqrt(lo * hi) if opt.startswith('log') else 0.5 * (lo + hi)
    exact = rain / rain.sum()
    left = cnt * lo / (cnt * lo).sum()
    mid = cnt * centre / (cnt * centre).sum()
    # for log bins the share per bin depends on the bin width: show the share per decade of rain rate (divide by the width in log10)
    w = np.log10(hi / lo) if opt.startswith('log') else np.ones_like(lo)
    ax.plot(centre, exact / w, 'k', lw=2.5, label='exact (sum of the rain of the cells)')
    ax.plot(centre, left / w, 'tab:red', lw=1.5, label='count x left edge (old)')
    ax.plot(centre, mid / w, 'tab:blue', lw=1.5, ls='--', label='count x bin centre')
    ax.set_xscale('log')
    ax.set_xlim(1, 150)
    ax.set_xlabel('rain rate (mm/h)')
    ax.set_ylabel('share of the rain amount ' + ('per decade' if opt.startswith('log') else 'per bin'))
    ax.set_title(f'OBS {REGION} ocean, {opt}, R >= 1 mm/h')
    ax.legend(fontsize=9)
    well = cnt >= MIN_COUNT
    print(opt, 'largest relative error of the share (bins with >= 100 cells): left edge', round(float(np.nanmax((np.abs(left - exact) / exact)[well])), 3),
          ' centre', round(float(np.nanmax((np.abs(mid - exact) / exact)[well])), 3))
save_fig(fig, 'contribution_exact_vs_count_times_value.png')
""")

md("""
## 4. The result at the recommended bins: OBS and E3SM 100 km, total and MCS, ocean and land

Stored: 100 bins per decade. Shown: 20 per decade (a bin is 12 % wide). PDFs per decade of R for cells with R >= 1 mm/h (the threshold used in the
earlier analysis) and the share of the rain amount per decade. MCS = cells whose cell fraction under MCS cloud shields is at least 0.5.
""")

code("""
# ---- Figure 4: PDFs and rain-amount contributions at the recommended bins -----------------------------------------------------------------------------
RECOMMENDED, MIN_R = 'log 20/decade', 1.0
fig, axes = plt.subplots(2, 2, figsize=(13, 9), sharex=True)
for j, surface in enumerate(SURFACES):
    for source, s in SOURCES.items():
        for category, ls in (('total', '-'), ('mcs_frac', '--')):
            cnt, e, above = get_hist(source, RECOMMENDED, surface=surface, category=category, stat='count')
            rain, _, ra = get_hist(source, RECOMMENDED, surface=surface, category=category, stat='rain')
            x, p = A.pdf(cnt, e, kind='dlog10', min_rain=MIN_R, extra_above=above)
            first = int(np.searchsorted(e, MIN_R * (1 - 1e-9)))
            share = A.contribution(rain, e, min_rain=MIN_R, extra_above=ra) / np.log10(e[1:] / e[:-1])[first:]       # share per decade of rain rate
            ok = cnt[first:] >= MIN_COUNT
            axes[0, j].plot(x[ok], p[ok], color=s['color'], ls=ls, lw=2, label=f"{s['label']} {category}")
            axes[1, j].plot(x[ok], share[ok], color=s['color'], ls=ls, lw=2, label=f"{s['label']} {category}")
    axes[0, j].set_yscale('log')
    axes[0, j].set_title(f'{REGION} {surface}: PDF of R >= 1 mm/h')
    axes[1, j].set_title(f'{REGION} {surface}: share of the rain amount (R >= 1 mm/h)')
    axes[1, j].set_xlabel('rain rate (mm/h)')
for ax in axes.ravel():
    ax.set_xscale('log')
    ax.set_xlim(1, 100)
axes[0, 0].set_ylabel('df/dlog10(R)')
axes[1, 0].set_ylabel('share per decade')
axes[0, 0].legend(fontsize=9)
save_fig(fig, 'recommended_bins_OBS_vs_E3SM.png')
""")

code("""
# ---- Percentiles from the stored fine bins (error < 1.2 %), OBS and E3SM, ocean and land, total -----------------------------------------------------------
q = [50, 90, 99, 99.9, 99.99]
out = []
for source in SOURCES:
    for surface in SURFACES:
        c, e, above = get_hist(source, 'log 100/decade', surface=surface)
        out.append(dict(source=source, surface=surface, **{f'p{v}': float(A.percentile(c, e, [v], min_rain=1.0, extra_above=above)[0]) for v in q}))
print('percentiles (mm/h) of the cells with R >= 1 mm/h')
pd.DataFrame(out).round(2)
""")

code("""
# ---- Summary of the usable range (all cells of the surface), from the table of section 2 ---------------------------------------------------------------
order = list(OPTIONS)
last = TABLE[TABLE.category == 'total'].pivot_table(index=['source', 'surface'], columns='option', values='last_usable_mm_h')[order]
err = TABLE[TABLE.category == 'total'].pivot_table(index=['source', 'surface'], columns='option', values='median_rel_err_1_to_20')[order]
empty = TABLE[TABLE.category == 'total'].pivot_table(index=['source', 'surface'], columns='option', values='empty_below_50')[order]
print('highest rain rate (mm/h) whose bin still has >= 100 cells:')
display(last.round(1))
print('median relative Poisson error of the bins between 1 and 20 mm/h:')
display((100 * err).round(2).astype(str) + ' %')
print('number of empty bins between 0.1 and 50 mm/h:')
display(empty.astype(int))
""")

md("""
## Recommendation (from this year of data: OBS and E3SM 100 km, 2010, tropics 20S-20N, 1 degree)

1. **Store the histograms in log-spaced bins, 100 per decade (a bin is 2.3 % wide), from 0.001 to 1000 mm/h** (600 bins), with the number of cells and the
   *sum of the rain* in each bin, for every region, surface and category, per month. Zero rain, rain below the first edge and above the last edge are counted
   separately, so every cell is accounted for. The files are about 1 MB per month and region; one stored histogram gives every coarser log width.
   The linear 0.1 mm/h set (3,000 bins to 300 mm/h) is stored too, for linear-axis plots and comparison with older analyses.
2. **Plot and analyse at 20 bins per decade (a bin is 12 % wide)**, or with the `adaptive` bins (the stored bins merged from the top until each bin has at
   least 100 cells; `rainhist.analysis.adaptive_edges`), and draw the bins with fewer than 100 cells as markers rather than a line. At 20 per decade the median relative
   sampling error between 1 and 20 mm/h is about 0.3 % (OBS tropical ocean) and 1 % (E3SM 100 km); a bin stays above 100 cells up to about 40 mm/h in OBS ocean,
   20 mm/h in OBS land and 16 mm/h in E3SM 100 km ocean for this one year. A decade of data has about 10 times more cells per bin.
3. **Linear 0.01 mm/h bins are not recommended.** They give 10,000 bins but are already 10 % noisy above about 13 mm/h (OBS tropical ocean; 5 mm/h in E3SM 100 km),
   the PDF is a cloud of points above 10 mm/h (figure 1) and thousands of bins below 50 mm/h are empty. Their only advantage, a fine resolution at weak rain, is
   given by the log bins: at 0.1 mm/h a 100-per-decade bin is 0.0023 mm/h wide and a 20-per-decade bin 0.012 mm/h.
4. **Linear 0.1 mm/h bins** are usable to about 21 mm/h (OBS ocean) but noisy above, and need 3,000 bins; log bins give the same information with 80 bins at 20 per decade.
5. **The contribution to the rain amount** should use the stored rain sums: weighting the count with the left edge of a 1 mm/h bin (as the old notebook did)
   is 17 % too low in the first bin [1, 2) mm/h; the bin centre is 4 % too high there. For narrow log bins the difference is below 1 %, the sums make it exact.
6. **Normalization**: the PDF of the cells with R >= `min_rain` (a choice made when plotting, e.g. 1 mm/h as in the earlier analysis, or 0.1 mm/h for weak rain), df/dlog10(R)
   per decade of rain rate or df/dR per mm/h; `rainhist.analysis.pdf` does both, and the share of the rain below the threshold is `share_below`.
""")

nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"display_name": "pyflex26_3", "language": "python", "name": "pyflex26_3"}})
OUT.parent.mkdir(parents=True, exist_ok=True)
nbf.write(nb, OUT)
print("written", OUT)
