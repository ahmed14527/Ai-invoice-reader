"""
Shared test fixtures and factories.
"""
import io
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image as PILImage

from apps.invoices.models import Invoice, InvoiceData, InvoiceStatus, LineItem
from apps.invoices.services.ocr_service import OCRResult
from apps.invoices.services.parser_service import ParsedInvoice, ParsedLineItem


# ──────────────────────────────────────────────────────────────────────────────
# Image helpers
# ──────────────────────────────────────────────────────────────────────────────

def make_test_image(width=400, height=300, fmt="JPEG") -> bytes:
    """Generate a minimal in-memory image for upload tests."""
    buf = io.BytesIO()
    img = PILImage.new("RGB", (width, height), color=(255, 255, 255))
    img.save(buf, format=fmt)
    buf.seek(0)
    return buf.read()


def make_upload_file(filename="invoice.jpg", fmt="JPEG") -> SimpleUploadedFile:
    content = make_test_image(fmt=fmt)
    mime = "image/jpeg" if fmt == "JPEG" else "image/png"
    return SimpleUploadedFile(filename, content, content_type=mime)


# ──────────────────────────────────────────────────────────────────────────────
# Model factories
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def pending_invoice(db) -> Invoice:
    return Invoice.objects.create(
        image=make_upload_file(),
        original_filename="test_invoice.jpg",
        file_size=1024,
        mime_type="image/jpeg",
        status=InvoiceStatus.PENDING,
    )


@pytest.fixture
def completed_invoice(db, pending_invoice) -> Invoice:
    pending_invoice.status = InvoiceStatus.COMPLETED
    pending_invoice.save()

    data = InvoiceData.objects.create(
        invoice=pending_invoice,
        vendor_name="Acme Corp",
        invoice_number="INV-2024-001",
        invoice_date="2024-01-15",
        total_amount="1500.00",
        currency="USD",
        language="en",
        raw_ocr_text="Acme Corp\nINV-2024-001\nTotal: $1500.00",
        overall_confidence=0.85,
        field_confidence={
            "vendor_name": 1.0,
            "total_amount": 1.0,
            "invoice_date": 1.0,
            "line_items": 0.5,
            "invoice_number": 1.0,
        },
    )
    LineItem.objects.create(
        invoice_data=data,
        description="Consulting Services",
        quantity=10,
        unit_price=150.00,
        total_price=1500.00,
        confidence=0.9,
    )
    return pending_invoice


@pytest.fixture
def sample_ocr_result() -> OCRResult:
    return OCRResult(
        raw_text=(
            "Acme Corp\n"
            "123 Business St, New York, NY 10001\n"
            "Invoice No: INV-2024-001\n"
            "Invoice Date: 2024-01-15\n"
            "Due Date: 2024-02-15\n\n"
            "Consulting Services     10     150.00     1500.00\n\n"
            "Subtotal:    1500.00\n"
            "Tax (10%):    150.00\n"
            "Total:    1650.00\n"
        ),
        language="eng",
        avg_confidence=0.92,
        preprocessing_applied=["grayscale", "denoise", "adaptive_threshold"],
    )


@pytest.fixture
def sample_parsed_invoice() -> ParsedInvoice:
    return ParsedInvoice(
        vendor_name="Acme Corp",
        vendor_address="123 Business St, New York, NY 10001",
        invoice_number="INV-2024-001",
        invoice_date="2024-01-15",
        due_date="2024-02-15",
        subtotal=1500.00,
        tax_amount=150.00,
        total_amount=1650.00,
        currency="USD",
        language="en",
        line_items=[
            ParsedLineItem(
                description="Consulting Services",
                quantity=10.0,
                unit_price=150.00,
                total_price=1500.00,
                confidence=0.85,
            )
        ],
        overall_confidence=0.88,
        field_confidence={
            "vendor_name": 1.0,
            "total_amount": 1.0,
            "invoice_date": 1.0,
            "line_items": 1.0,
            "invoice_number": 1.0,
        },
    )
