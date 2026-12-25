"""gitviz — a small, stdlib-only git repository analyser."""

from .core import (
    Commit,
    NotARepositoryError,
    Report,
    analyse,
    bar_chart,
    render_graph,
    render_heatmap,
    render_report,
    report_to_dict,
)

__version__ = "0.1.0"

__all__ = [
    "Commit",
    "NotARepositoryError",
    "Report",
    "analyse",
    "bar_chart",
    "render_graph",
    "render_heatmap",
    "render_report",
    "report_to_dict",
    "__version__",
]
