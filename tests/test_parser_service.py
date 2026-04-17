"""
Unit tests for ParserService.

All tests are pure Python — no DB, no OCR, no external deps.
"""
import pytest

from apps.invoices.services.parser_service import ParsedInvoice, ParserService


@pytest.fixture
def parser():
    return ParserService()


SAMPLE_ENGLISH_TEXT = """
Acme Corporation
123 Business Avenue, New York, NY 10001
Tel: +1-555-0100

Invoice No: INV-2024-0042
Invoice Date: January 15, 2024
Due Date: February 15, 2024

Bill To:
Client Name Ltd
456 Client Road, Chicago, IL 60601

Description                  Qty    Unit Price    Total
-----------------------------------------------------------
Consulting Services          10     150.00        1500.00
Software License              1     500.00         500.00
Support & Maintenance         1     200.00         200.00

Subtotal:                                        2200.00
Tax (10%):                                        220.00
Total:                                           2420.00
"""

ARABIC_INVOICE_TEXT = """
شركة الأمثل للتجارة
الرياض، المملكة العربية السعودية

رقم الفاتورة: INV-AR-001
تاريخ الفاتورة: 15/01/2024

استشارات إدارية    5    1000.00    5000.00

المجموع الفرعي:    5000.00
ضريبة القيمة المضافة (15%):    750.00
الإجمالي:    5750.00
"""


class TestParserServiceAmounts:
    def test_extracts_total(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.total_amount == 2420.00

    def test_extracts_subtotal(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.subtotal == 2200.00

    def test_extracts_tax(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.tax_amount == 220.00

    def test_infers_total_from_subtotal_and_tax(self, parser):
        text = "Subtotal: 100.00\nTax: 10.00"
        result = parser.parse(text)
        assert result.total_amount == 110.00

    def test_no_amounts_gives_none(self, parser):
        result = parser.parse("This is a document with no prices.")
        assert result.total_amount is None


class TestParserServiceDates:
    def test_extracts_invoice_date_iso_format(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.invoice_date == "2024-01-15"

    def test_extracts_due_date(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.due_date == "2024-02-15"

    def test_extracts_slash_format_date(self, parser):
        result = parser.parse("Invoice Date: 15/01/2024\nTotal: 100.00")
        assert result.invoice_date == "2024-01-15"

    def test_no_dates_gives_none(self, parser):
        result = parser.parse("No date information here. Total: 50.00")
        assert result.invoice_date is None


class TestParserServiceInvoiceNumber:
    def test_extracts_invoice_number(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.invoice_number == "INV-2024-0042"

    def test_extracts_short_form_inv(self, parser):
        result = parser.parse("Inv. #: ABC-123\nTotal: 100")
        assert result.invoice_number == "ABC-123"

    def test_no_invoice_number_gives_empty(self, parser):
        result = parser.parse("Just some text. Total: 100")
        assert result.invoice_number == ""


class TestParserServiceLineItems:
    def test_extracts_line_items(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert len(result.line_items) >= 1

    def test_line_item_has_description_and_total(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        item = result.line_items[0]
        assert item.description
        assert item.total_price is not None

    def test_line_item_confidence_between_0_and_1(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        for item in result.line_items:
            assert 0.0 <= item.confidence <= 1.0

    def test_empty_text_has_no_line_items(self, parser):
        result = parser.parse("")
        assert result.line_items == []


class TestParserServiceCurrency:
    def test_detects_usd_symbol(self, parser):
        result = parser.parse("Total: $1500.00")
        assert result.currency == "USD"

    def test_detects_eur_symbol(self, parser):
        result = parser.parse("Total: €1500.00")
        assert result.currency == "EUR"

    def test_detects_sar_code(self, parser):
        result = parser.parse("Total: 1500 SAR")
        assert result.currency == "SAR"

    def test_default_currency_is_usd(self, parser):
        result = parser.parse("Total: 1500.00")
        assert result.currency == "USD"


class TestParserServiceLanguage:
    def test_arabic_language_normalised(self, parser):
        result = parser.parse(ARABIC_INVOICE_TEXT, language="ara+eng")
        assert result.language == "ar"

    def test_english_language_normalised(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT, language="eng")
        assert result.language == "en"

    def test_arabic_total_extraction(self, parser):
        result = parser.parse(ARABIC_INVOICE_TEXT, language="ara+eng")
        assert result.total_amount == 5750.00


class TestConfidenceScoring:
    def test_full_invoice_has_high_confidence(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        assert result.overall_confidence > 0.7

    def test_empty_text_has_zero_confidence(self, parser):
        result = parser.parse("")
        assert result.overall_confidence == 0.0

    def test_partial_invoice_has_medium_confidence(self, parser):
        partial = "Acme Corp\nTotal: 500.00"
        result = parser.parse(partial)
        assert 0.0 < result.overall_confidence < 1.0

    def test_field_confidence_keys_present(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        expected_keys = {"total_amount", "vendor_name", "invoice_date", "line_items", "invoice_number"}
        assert expected_keys.issubset(set(result.field_confidence.keys()))

    def test_field_confidence_values_in_range(self, parser):
        result = parser.parse(SAMPLE_ENGLISH_TEXT)
        for key, val in result.field_confidence.items():
            assert 0.0 <= val <= 1.0, f"{key} confidence {val} out of range"


class TestAmountHelpers:
    def test_find_amounts_basic(self):
        amounts = ParserService._find_amounts("Total: $1,500.00")
        assert 1500.0 in amounts

    def test_find_amounts_comma_thousands(self):
        amounts = ParserService._find_amounts("Grand Total: 10,250.99")
        assert 10250.99 in amounts

    def test_to_float_valid(self):
        assert ParserService._to_float("1,500.00") == 1500.0

    def test_to_float_none_input(self):
        assert ParserService._to_float(None) is None

    def test_to_float_invalid(self):
        assert ParserService._to_float("not a number") is None
