"""
Parser Service

Converts raw OCR text into structured invoice data using:
  1. Regex patterns for dates, totals, invoice numbers
  2. spaCy NER for vendor names
  3. Heuristic line-item table detection
  4. Per-field confidence scoring
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Optional

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class ParsedLineItem:
    description: str
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    total_price: Optional[float] = None
    confidence: float = 0.0


@dataclass
class ParsedInvoice:
    vendor_name: str = ""
    vendor_address: str = ""
    invoice_number: str = ""
    invoice_date: Optional[str] = None   # ISO format: YYYY-MM-DD
    due_date: Optional[str] = None
    subtotal: Optional[float] = None
    tax_amount: Optional[float] = None
    total_amount: Optional[float] = None
    currency: str = "USD"
    language: str = "en"
    line_items: list[ParsedLineItem] = field(default_factory=list)
    overall_confidence: float = 0.0
    field_confidence: dict = field(default_factory=dict)


# ──────────────────────────────────────────────────────────────────────────────
# Regex Patterns
# ──────────────────────────────────────────────────────────────────────────────

# Dates: handles DD/MM/YYYY, MM/DD/YYYY, YYYY-MM-DD, "Jan 15, 2024", etc.
_DATE_PATTERNS = [
    r"\b(\d{4}[-/]\d{1,2}[-/]\d{1,2})\b",                         # 2024-01-15
    r"\b(\d{1,2}[-/]\d{1,2}[-/]\d{4})\b",                         # 15/01/2024
    r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4})\b",  # 15 Jan 2024
    r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",  # Jan 15, 2024
    # Arabic-locale: ١٥/٠١/٢٠٢٤ (Arabic-Indic numerals)
    r"\b([\u0660-\u0669]{1,2}[\/\-][\u0660-\u0669]{1,2}[\/\-][\u0660-\u0669]{4})\b",
]

# Currency amounts
_AMOUNT_PATTERN = re.compile(
    r"(?:USD|EUR|GBP|SAR|AED|EGP|JOD|\$|€|£|﷼)?\s*"
    r"([\d,،]+(?:\.\d{1,2})?)"
    r"\s*(?:USD|EUR|GBP|SAR|AED|EGP|JOD|\$|€|£|﷼)?",
    re.IGNORECASE,
)

_CURRENCY_SYMBOLS = {
    "$": "USD", "€": "EUR", "£": "GBP",
    "﷼": "SAR", "SAR": "SAR", "AED": "AED",
    "EGP": "EGP", "JOD": "JOD",
}

_TOTAL_KEYWORDS = re.compile(
    r"\b(total|grand\s+total|amount\s+due|balance\s+due|net\s+amount|"
    r"المجموع|الإجمالي|المبلغ\s+الإجمالي)\b",
    re.IGNORECASE,
)

_SUBTOTAL_KEYWORDS = re.compile(
    r"\b(subtotal|sub\s*total|المجموع\s+الفرعي)\b",
    re.IGNORECASE,
)

_TAX_KEYWORDS = re.compile(
    r"\b(tax|vat|gst|hsn|ضريبة|ضريبة\s+القيمة\s+المضافة)\b",
    re.IGNORECASE,
)

_INVOICE_NUM_PATTERN = re.compile(
    r"(?:invoice\s*(?:no|num|number|#)?|inv\.?\s*#?|رقم\s+الفاتورة)\s*[:\-]?\s*([A-Z0-9\-\/]+)",
    re.IGNORECASE,
)

_LINE_ITEM_PATTERN = re.compile(
    r"^(.+?)\s{2,}(\d+(?:\.\d+)?)\s{2,}([\d,.]+)\s{2,}([\d,.]+)\s*$"
)


# ──────────────────────────────────────────────────────────────────────────────
# Parser Service
# ──────────────────────────────────────────────────────────────────────────────

class ParserService:
    """
    Converts raw OCR text into a ParsedInvoice.

    Multi-pass strategy:
      Pass 1: Regex for amounts, dates, invoice number
      Pass 2: spaCy NER for vendor name (falls back to heuristic)
      Pass 3: Line-item table detection
    """

    def __init__(self):
        self._nlp = None  # Lazy-load spaCy

    # ──────────────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────────────

    def parse(self, raw_text: str, language: str = "en") -> ParsedInvoice:
        """
        Parse raw OCR text and return structured invoice data.

        Args:
            raw_text: Raw OCR output string.
            language: Detected language code (en / ara+eng / ara).

        Returns:
            ParsedInvoice dataclass.
        """
        if not raw_text.strip():
            return ParsedInvoice(overall_confidence=0.0)

        lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
        result = ParsedInvoice(language=self._normalise_lang(language))

        # Extraction passes
        self._extract_amounts(lines, result)
        self._extract_dates(lines, result)
        self._extract_invoice_number(lines, result)
        self._extract_vendor(lines, result)
        self._extract_line_items(lines, result)
        self._detect_currency(raw_text, result)

        # Compute overall confidence
        result.overall_confidence, result.field_confidence = self._score(result)

        logger.info(
            "parser.completed",
            extra={
                "vendor": result.vendor_name,
                "total": result.total_amount,
                "line_items": len(result.line_items),
                "confidence": result.overall_confidence,
            },
        )
        return result

    # ──────────────────────────────────────────────────────────────────────────
    # Extraction Passes
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_amounts(self, lines: list[str], result: ParsedInvoice):
        """Find total, subtotal, and tax amounts."""
        for line in lines:
            amounts = self._find_amounts(line)
            if not amounts:
                continue

            if _TOTAL_KEYWORDS.search(line):
                result.total_amount = amounts[-1]  # Last amount on the line
            elif _SUBTOTAL_KEYWORDS.search(line):
                result.subtotal = amounts[-1]
            elif _TAX_KEYWORDS.search(line):
                result.tax_amount = amounts[-1]

        # Fallback: if we have subtotal + tax but no total
        if result.total_amount is None and result.subtotal and result.tax_amount:
            result.total_amount = round(result.subtotal + result.tax_amount, 2)

    def _extract_dates(self, lines: list[str], result: ParsedInvoice):
        """Extract invoice date and due date using regex patterns."""
        date_label_re = re.compile(
            r"\b(invoice\s*date|date|issued|تاريخ\s+الفاتورة|التاريخ)\b",
            re.IGNORECASE,
        )
        due_label_re = re.compile(
            r"\b(due\s*date|payment\s*due|due|تاريخ\s+الاستحقاق)\b",
            re.IGNORECASE,
        )

        for line in lines:
            dates_found = self._find_dates(line)
            if not dates_found:
                continue

            if due_label_re.search(line) and result.due_date is None:
                result.due_date = dates_found[0]
            elif date_label_re.search(line) and result.invoice_date is None:
                result.invoice_date = dates_found[0]
            elif result.invoice_date is None:
                # Grab first date found anywhere as fallback
                result.invoice_date = dates_found[0]

    def _extract_invoice_number(self, lines: list[str], result: ParsedInvoice):
        for line in lines:
            m = _INVOICE_NUM_PATTERN.search(line)
            if m:
                candidate = m.group(1).strip()
                if candidate and len(candidate) < 50:
                    result.invoice_number = candidate
                    break

    def _extract_vendor(self, lines: list[str], result: ParsedInvoice):
        """
        Try spaCy ORG entity first, then fall back to:
        - The first non-date, non-number line (typical for invoices where
          the vendor's name appears at the top).
        """
        # spaCy attempt
        nlp = self._get_nlp()
        if nlp:
            try:
                doc = nlp("\n".join(lines[:30]))  # Only scan top of document
                org_ents = [e.text for e in doc.ents if e.label_ == "ORG"]
                if org_ents:
                    result.vendor_name = org_ents[0]
                    return
            except Exception as exc:
                logger.warning("parser.spacy_failed", extra={"error": str(exc)})

        # Heuristic fallback: first substantial alphabetic line
        for line in lines[:10]:
            if (
                len(line) > 3
                and not re.match(r"^[\d\W]+$", line)
                and not _DATE_PATTERNS[0].replace(r"\b", "")  # avoid date lines
                and not _INVOICE_NUM_PATTERN.search(line)
            ):
                # Skip lines that look like address numbers or amounts
                if not re.match(r"^\d", line) and not _AMOUNT_PATTERN.search(line):
                    result.vendor_name = line[:200]
                    break

    def _extract_line_items(self, lines: list[str], result: ParsedInvoice):
        """
        Heuristic line-item table detector.

        Looks for blocks of lines that contain:
          description  qty  unit_price  total
        separated by ≥2 spaces, or lines with a leading description and
        a trailing dollar amount.
        """
        items: list[ParsedLineItem] = []

        # Strategy 1: Structured 4-column pattern
        for line in lines:
            m = _LINE_ITEM_PATTERN.match(line)
            if m:
                desc, qty, unit_p, total_p = m.groups()
                items.append(
                    ParsedLineItem(
                        description=desc.strip(),
                        quantity=self._to_float(qty),
                        unit_price=self._to_float(unit_p),
                        total_price=self._to_float(total_p),
                        confidence=0.85,
                    )
                )

        # Strategy 2: Simple "description ... $amount" lines
        if not items:
            simple_item_re = re.compile(
                r"^(?!.*(?:total|subtotal|tax|vat|invoice|date))(.{3,50}?)\s{2,}([\d,.]+)\s*$",
                re.IGNORECASE,
            )
            for line in lines:
                m = simple_item_re.match(line)
                if m:
                    desc, amt = m.groups()
                    items.append(
                        ParsedLineItem(
                            description=desc.strip(),
                            total_price=self._to_float(amt),
                            confidence=0.60,
                        )
                    )

        result.line_items = items

    def _detect_currency(self, text: str, result: ParsedInvoice):
        """Infer currency from symbols or keywords in raw text."""
        for symbol, code in _CURRENCY_SYMBOLS.items():
            if symbol in text:
                result.currency = code
                return

    # ──────────────────────────────────────────────────────────────────────────
    # Confidence Scoring
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _score(result: ParsedInvoice) -> tuple[float, dict]:
        """
        Compute per-field and overall confidence scores (0.0–1.0).

        Fields are weighted by their business importance:
          - total_amount: 30%
          - vendor_name:  25%
          - invoice_date: 20%
          - line_items:   15%
          - invoice_number: 10%
        """
        weights = {
            "total_amount": 0.30,
            "vendor_name": 0.25,
            "invoice_date": 0.20,
            "line_items": 0.15,
            "invoice_number": 0.10,
        }
        scores = {
            "total_amount": 1.0 if result.total_amount is not None else 0.0,
            "vendor_name": 1.0 if result.vendor_name else 0.0,
            "invoice_date": 1.0 if result.invoice_date else 0.0,
            "line_items": min(len(result.line_items) / 3.0, 1.0),
            "invoice_number": 1.0 if result.invoice_number else 0.0,
        }
        overall = sum(scores[k] * weights[k] for k in weights)
        return round(overall, 4), {k: round(v, 4) for k, v in scores.items()}

    # ──────────────────────────────────────────────────────────────────────────
    # Helpers
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _find_amounts(text: str) -> list[float]:
        """Extract all monetary amounts from a text string."""
        results = []
        for m in _AMOUNT_PATTERN.finditer(text):
            raw = m.group(1).replace(",", "").replace("،", "")
            try:
                results.append(float(raw))
            except ValueError:
                pass
        return results

    @staticmethod
    def _find_dates(text: str) -> list[str]:
        """Find all date strings and normalise to YYYY-MM-DD where possible."""
        import dateutil.parser as dp

        found = []
        for pattern in _DATE_PATTERNS:
            for m in re.finditer(pattern, text, re.IGNORECASE):
                raw = m.group(1)
                try:
                    parsed = dp.parse(raw, dayfirst=True)
                    found.append(parsed.strftime("%Y-%m-%d"))
                except Exception:
                    found.append(raw)
        return found

    @staticmethod
    def _to_float(value: str | None) -> Optional[float]:
        if value is None:
            return None
        try:
            return float(str(value).replace(",", "").replace("،", ""))
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _normalise_lang(lang: str) -> str:
        if "ara" in lang:
            return "ar"
        return "en"

    def _get_nlp(self):
        """Lazy-load spaCy English model (fails gracefully if not installed)."""
        if self._nlp is not None:
            return self._nlp
        try:
            import spacy
            self._nlp = spacy.load("en_core_web_sm")
            return self._nlp
        except Exception:
            return None
