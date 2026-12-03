"""Grounded due diligence for long-tail Solana tokens.

Public surface: ``DueDiligenceAgent``, the evidence ledger, the risk rules and
the CLI entry point.
"""

from .agent import DueDiligenceAgent, Report, Step
from .config import Settings, Thresholds
from .evidence import Evidence, EvidenceLedger, validate_grounding
from .risk import Facts, assess, grade_for

__all__ = [
    "DueDiligenceAgent",
    "Report",
    "Step",
    "Settings",
    "Thresholds",
    "Evidence",
    "EvidenceLedger",
    "validate_grounding",
    "Facts",
    "assess",
    "grade_for",
]

__version__ = "1.0.0"
