"""
Unit tests for the repository layer.
"""
import pytest

from apps.invoices.models import Invoice, InvoiceData, InvoiceStatus, LineItem
from apps.invoices.repositories import InvoiceDataRepository, InvoiceRepository

from .conftest import make_upload_file


@pytest.mark.django_db
class TestInvoiceRepository:
    def test_create_invoice(self):
        invoice = InvoiceRepository.create(
            image=make_upload_file(),
            original_filename="test.jpg",
            file_size=2048,
            mime_type="image/jpeg",
        )
        assert invoice.pk is not None
        assert invoice.status == InvoiceStatus.PENDING

    def test_get_by_id_existing(self, pending_invoice):
        found = InvoiceRepository.get_by_id(pending_invoice.id)
        assert found is not None
        assert found.id == pending_invoice.id

    def test_get_by_id_nonexistent_returns_none(self):
        import uuid
        result = InvoiceRepository.get_by_id(uuid.uuid4())
        assert result is None

    def test_mark_processing(self, pending_invoice):
        task_id = "celery-task-abc-123"
        updated = InvoiceRepository.mark_processing(pending_invoice, task_id)
        assert updated.status == InvoiceStatus.PROCESSING
        assert updated.task_id == task_id

    def test_mark_completed(self, pending_invoice):
        InvoiceRepository.mark_processing(pending_invoice, "task-1")
        updated = InvoiceRepository.mark_completed(pending_invoice)
        assert updated.status == InvoiceStatus.COMPLETED
        assert updated.processed_at is not None

    def test_mark_failed(self, pending_invoice):
        updated = InvoiceRepository.mark_failed(pending_invoice, "OCR binary not found")
        assert updated.status == InvoiceStatus.FAILED
        assert "OCR binary" in updated.error_message
        assert updated.retry_count == 1

    def test_mark_failed_increments_retry_count(self, pending_invoice):
        InvoiceRepository.mark_failed(pending_invoice, "Error 1")
        InvoiceRepository.mark_failed(pending_invoice, "Error 2")
        pending_invoice.refresh_from_db()
        assert pending_invoice.retry_count == 2

    def test_list_all_no_filter(self, pending_invoice, completed_invoice):
        qs = InvoiceRepository.list_all()
        ids = list(qs.values_list("id", flat=True))
        assert pending_invoice.id in ids
        assert completed_invoice.id in ids

    def test_list_all_with_status_filter(self, pending_invoice, completed_invoice):
        qs = InvoiceRepository.list_all(status="completed")
        statuses = list(qs.values_list("status", flat=True))
        assert all(s == "completed" for s in statuses)


@pytest.mark.django_db
class TestInvoiceDataRepository:
    def test_upsert_creates_invoice_data(self, pending_invoice):
        data = InvoiceDataRepository.upsert(
            invoice=pending_invoice,
            vendor_name="Test Vendor",
            total_amount=999.99,
            overall_confidence=0.88,
        )
        assert data.pk is not None
        assert data.vendor_name == "Test Vendor"
        assert float(data.total_amount) == 999.99

    def test_upsert_creates_line_items(self, pending_invoice):
        InvoiceDataRepository.upsert(
            invoice=pending_invoice,
            line_items=[
                {"description": "Item A", "total_price": 100.0, "confidence": 0.9},
                {"description": "Item B", "total_price": 200.0, "confidence": 0.8},
            ],
        )
        count = LineItem.objects.filter(invoice_data__invoice=pending_invoice).count()
        assert count == 2

    def test_upsert_replaces_existing_line_items(self, pending_invoice):
        # First upsert
        InvoiceDataRepository.upsert(
            invoice=pending_invoice,
            line_items=[{"description": "Old Item", "total_price": 50.0, "confidence": 0.7}],
        )
        # Second upsert with different items
        InvoiceDataRepository.upsert(
            invoice=pending_invoice,
            line_items=[
                {"description": "New Item 1", "total_price": 100.0, "confidence": 0.9},
                {"description": "New Item 2", "total_price": 200.0, "confidence": 0.85},
            ],
        )
        items = LineItem.objects.filter(invoice_data__invoice=pending_invoice)
        descriptions = list(items.values_list("description", flat=True))
        assert "Old Item" not in descriptions
        assert "New Item 1" in descriptions
        assert "New Item 2" in descriptions

    def test_upsert_updates_existing_data(self, pending_invoice):
        InvoiceDataRepository.upsert(invoice=pending_invoice, vendor_name="Old Name")
        InvoiceDataRepository.upsert(invoice=pending_invoice, vendor_name="New Name")

        data = InvoiceData.objects.get(invoice=pending_invoice)
        assert data.vendor_name == "New Name"
        assert InvoiceData.objects.filter(invoice=pending_invoice).count() == 1
