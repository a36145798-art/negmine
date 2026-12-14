"""negmine: n-gram analysis and negative keyword mining for Google Ads search terms reports."""

__version__ = "0.1.0"

from .analysis import GroupAnalysis, Metrics, Phrase, analyze  # noqa: E402
from .negatives import Candidate, NegativeResult, NegativeSettings, find_negatives  # noqa: E402
from .report import Report, ReportError, SearchTermRow, load_report, load_reports  # noqa: E402
from .tokenize import Token, tokenize  # noqa: E402

__all__ = [
    "Candidate",
    "GroupAnalysis",
    "Metrics",
    "NegativeResult",
    "NegativeSettings",
    "Phrase",
    "Report",
    "ReportError",
    "SearchTermRow",
    "Token",
    "__version__",
    "analyze",
    "find_negatives",
    "load_report",
    "load_reports",
    "tokenize",
]
