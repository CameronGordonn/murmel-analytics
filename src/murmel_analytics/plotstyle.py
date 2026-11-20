"""Chart styling for the notebooks: palette roles from the reference data-viz palette (light mode),
thin marks, recessive grid and axes. Text always uses ink tokens, never a series colour."""

from __future__ import annotations

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"

SERIES = ["#2a78d6", "#eb6834", "#1baf7a"]  # categorical slots 1-3 (validated all-pairs)
BLUE = {100: "#cde2fb", 200: "#9ec5f4", 300: "#6da7ec", 450: "#2a78d6", 600: "#184f95", 700: "#0d366b"}


def apply() -> None:
    import matplotlib as mpl

    mpl.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "savefig.facecolor": SURFACE,
            "figure.dpi": 110,
            "font.size": 10,
            "text.color": INK,
            "axes.labelcolor": INK_2,
            "axes.titlecolor": INK,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "axes.edgecolor": BASELINE,
            "axes.linewidth": 0.8,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.axisbelow": True,
            "grid.color": GRID,
            "grid.linewidth": 0.6,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "xtick.labelcolor": INK_2,
            "ytick.labelcolor": INK_2,
            "lines.linewidth": 2,
            "legend.frameon": False,
            "legend.labelcolor": INK_2,
            "axes.prop_cycle": mpl.cycler(color=SERIES),
        }
    )


def bar_gap() -> dict:
    """A 2px surface-coloured edge between adjacent fills."""
    return {"edgecolor": SURFACE, "linewidth": 1.5}
