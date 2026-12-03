"""The evidence ledger.

Every figure the agent reports is written here first, with the request that
produced it.  The memo renderer can only ask the ledger for a value, and the
ledger hands back the formatted value *with its citation*, so a number cannot
reach the memo without a source.  ``validate_grounding`` then re-checks the
finished text, which is what the test suite asserts on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

CITATION_RE = re.compile(r"\[E(\d+)\]")

# Time windows and similar non-figures that are allowed to appear without a citation.
_ALLOWED_PATTERNS = (
    r"\b\d+(?:\.\d+)?(?:h|d|m|s)\b",       # 24h, 7d
    r"\bA/B/C/D/F\b",                        # grade scale
    r"\bE\d+\b",                             # citation bodies
    r"https?://\S+",
    r"\bv\d+(?:\.\d+)*\b",
    r"\b1st\b",
    r"\b\d{4}-\d{2}-\d{2}T[\d:.]+Z\b",        # ISO-8601 timestamps
    r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b",       # base58 mint / pool addresses
)


def format_value(value: Any, unit: str) -> str:
    """Render a value for humans.  Units are fixed so tests can pin them."""
    if value is None:
        return "unavailable"
    if unit == "usd":
        return _format_usd_value(float(value))
    if unit == "usd_compact":
        return _format_usd_compact(float(value))
    if unit == "pct":
        return f"{float(value):+.2f}%"
    if unit == "pct_plain":
        return f"{float(value):.2f}%"
    if unit == "token_amount":
        return _format_token_amount(float(value))
    if unit == "hours":
        hours = float(value)
        if hours >= 48:
            return f"{hours / 24:.1f}d"
        return f"{hours:.1f}h"
    if unit == "int":
        return f"{int(value):,}"
    if unit == "score":
        return f"{float(value):.0f}/100"
    if unit == "authority":
        return "active" if value else "revoked"
    if unit == "bool":
        return "yes" if value else "no"
    if unit == "seconds":
        return f"{float(value):.0f}s"
    return str(value)


def _format_usd_value(amount: float) -> str:
    if amount == 0:
        return "$0.00"
    absolute = abs(amount)
    if absolute < 0.0001:
        return f"${amount:.10f}".rstrip("0").rstrip(".")
    if absolute < 0.01:
        return f"${amount:.8f}".rstrip("0").rstrip(".")
    if absolute < 1:
        return f"${amount:.4f}"
    return f"${amount:,.2f}"


def _format_usd_compact(amount: float) -> str:
    absolute = abs(amount)
    sign = "-" if amount < 0 else ""
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if absolute >= size:
            return f"{sign}${absolute / size:,.2f}{suffix}"
    return _format_usd_value(amount)


def _format_token_amount(amount: float) -> str:
    absolute = abs(amount)
    if absolute >= 1_000_000_000_000:
        return f"{amount / 1_000_000_000_000:,.2f}T"
    if absolute >= 1_000_000_000:
        return f"{amount / 1_000_000_000:,.2f}B"
    if absolute >= 1_000_000:
        return f"{amount / 1_000_000:,.2f}M"
    if absolute >= 1_000:
        return f"{amount:,.0f}"
    return f"{amount:,.2f}"


@dataclass
class Evidence:
    id: str
    key: str
    label: str
    value: Any
    unit: str
    source: str
    endpoint: str
    as_of: str
    url: str = ""
    missing_reason: str = ""

    @property
    def ok(self) -> bool:
        return self.value is not None

    def display(self) -> str:
        if not self.ok:
            reason = f" ({self.missing_reason})" if self.missing_reason else ""
            return f"unavailable{reason} [{self.id}]"
        return f"{format_value(self.value, self.unit)} [{self.id}]"


@dataclass
class EvidenceLedger:
    entries: list[Evidence] = field(default_factory=list)
    _by_key: dict[str, Evidence] = field(default_factory=dict)

    def add(
        self,
        key: str,
        label: str,
        value: Any,
        *,
        unit: str = "",
        source: str,
        endpoint: str,
        as_of: str,
        url: str = "",
        missing_reason: str = "",
        replace: bool = False,
    ) -> str:
        existing = self._by_key.get(key)
        if existing is not None and not replace:
            raise ValueError(f"evidence key already recorded: {key}")
        entry_id = f"E{len(self.entries) + 1}"
        if existing is not None:
            entry_id = existing.id
            existing.value = value
            existing.unit = unit
            existing.source = source
            existing.endpoint = endpoint
            existing.as_of = as_of
            existing.url = url
            existing.missing_reason = missing_reason
            return entry_id
        entry = Evidence(
            id=entry_id,
            key=key,
            label=label,
            value=value,
            unit=unit,
            source=source,
            endpoint=endpoint,
            as_of=as_of,
            url=url,
            missing_reason=missing_reason,
        )
        self.entries.append(entry)
        self._by_key[key] = entry
        return entry_id

    def mark_missing(self, key: str, label: str, *, source: str, endpoint: str, as_of: str, reason: str, url: str = "") -> str:
        return self.add(
            key,
            label,
            None,
            source=source,
            endpoint=endpoint,
            as_of=as_of,
            url=url,
            missing_reason=reason,
        )

    def get(self, key: str) -> Evidence | None:
        return self._by_key.get(key)

    def value_of(self, key: str) -> Any:
        entry = self._by_key.get(key)
        return None if entry is None else entry.value

    def cite(self, key: str) -> str:
        entry = self._by_key.get(key)
        if entry is None:
            raise KeyError(f"no evidence for key {key}")
        return f"[{entry.id}]"

    def display(self, key: str) -> str:
        entry = self._by_key.get(key)
        if entry is None:
            raise KeyError(f"no evidence for key {key}")
        return entry.display()

    def ids(self) -> set[str]:
        return {e.id for e in self.entries}

    def sources(self) -> list[tuple[str, str]]:
        """Distinct (source, url-or-endpoint) pairs, in first-seen order."""
        seen: list[tuple[str, str]] = []
        for entry in self.entries:
            pair = (entry.source, entry.url or entry.endpoint)
            if pair not in seen:
                seen.append(pair)
        return seen

    def render_sources(self) -> list[str]:
        lines = []
        for source, where in self.sources():
            lines.append(f"- **{source}** - `{where}`")
        return lines


def check_citations(text: str, ledger: EvidenceLedger) -> list[str]:
    """Every [En] in the text must exist in the ledger."""
    known = ledger.ids()
    problems = []
    for match in CITATION_RE.finditer(text):
        entry_id = f"E{match.group(1)}"
        if entry_id not in known:
            problems.append(f"citation {entry_id} has no ledger entry")
    return problems


def check_ungrounded_numbers(text: str, ledger: EvidenceLedger) -> list[str]:
    """Lines that show a figure without any citation on that line.

    Time windows ("24h"), the grade scale and URLs are allowed; anything else
    numeric has to carry at least one ``[En]`` marker on the same line.
    """
    problems = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("<!--"):
            continue
        if CITATION_RE.search(line):
            continue
        stripped = line
        for pattern in _ALLOWED_PATTERNS:
            stripped = re.sub(pattern, " ", stripped)
        stripped = re.sub(r"[|`*#>_\-]", " ", stripped)
        if re.search(r"\d", stripped):
            problems.append(f"uncited figure: {line}")
    return problems


def validate_grounding(text: str, ledger: EvidenceLedger) -> list[str]:
    return check_citations(text, ledger) + check_ungrounded_numbers(text, ledger)


def iter_values(ledger: EvidenceLedger) -> Iterable[tuple[str, Any]]:
    for entry in ledger.entries:
        yield entry.key, entry.value
