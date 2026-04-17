"""
Repository layer for the invoices domain.

All database access goes through these classes. Views and services
never query the ORM directly — they call repository methods.
This keeps business logic testable without a live DB.
"""
from __future__ import annotations

import logging
from typing import Optional
from uuid import UUID

from django.utils import timezone

from .models import Invoice, InvoiceData, InvoiceStatus, LineItem

logger = logging.getLogger(__name__)


class InvoiceRepository:
    """CRUD operations for Invoice records."""

    @staticmethod
    def create(
        *,
        image,
        original_filename: str,
        file_size: int,
        mime_type: str,
    ) -> Invoice:
        invoice = Invoice.objects.create(
            image=image,
            original_filename=original_filename,
            file_size=file_size,
            mime_type=mime_type,
            status=InvoiceStatus.PENDING,
        )
        logger.info("invoice.created", extra={"invoice_id": str(invoice.id)})
        return invoice

    @staticmethod
    def get_by_id(invoice_id: UUID | str) -> Optional[Invoice]:
        try:
            return Invoice.objects.select_related("data").get(id=invoice_id)
        except Invoice.DoesNotExist:
            return None

    @staticmethod
    def mark_processing(invoice: Invoice, task_id: str) -> Invoice:
        invoice.status = InvoiceStatus.PROCESSING
        invoice.task_id = task_id
        invoice.save(update_fields=["status", "task_id", "updated_at"])
        logger.info(
            "invoice.processing",
            extra={"invoice_id": str(invoice.id), "task_id": task_id},
        )
        return invoice

    @staticmethod
    def mark_completed(invoice: Invoice) -> Invoice:
        invoice.status = InvoiceStatus.COMPLETED
        invoice.processed_at = timezone.now()
        invoice.error_message = ""
        invoice.save(update_fields=["status", "processed_at", "error_message", "updated_at"])
        logger.info("invoice.completed", extra={"invoice_id": str(invoice.id)})
        return invoice

    @staticmethod
    def mark_failed(invoice: Invoice, error: str) -> Invoice:
        invoice.status = InvoiceStatus.FAILED
        invoice.error_message = error[:2000]  # Guard against huge tracebacks
        invoice.retry_count += 1
        invoice.save(
            update_fields=["status", "error_message", "retry_count", "updated_at"]
        )
        logger.error(
            "invoice.failed",
            extra={"invoice_id": str(invoice.id), "error": error[:200]},
        )
        return invoice

    @staticmethod
    def list_all(status: Optional[str] = None):
        qs = Invoice.objects.select_related("data").all()
        if status:
            qs = qs.filter(status=status)
        return qs


class InvoiceDataRepository:
    """CRUD operations for InvoiceData and LineItem records."""

    @staticmethod
    def upsert(
        *,
        invoice: Invoice,
        vendor_name: str = "",
        vendor_address: str = "",
        invoice_number: str = "",
        invoice_date=None,
        due_date=None,
        subtotal=None,
        tax_amount=None,
        total_amount: float | None = None,
        currency: str = "USD",
        language: str = "en",
        raw_ocr_text: str = "",
        overall_confidence: float = 0.0,
        field_confidence: dict | None = None,
        line_items: list[dict] | None = None,
    ) -> InvoiceData:
        """Create or update InvoiceData plus its LineItems."""

        data, _ = InvoiceData.objects.update_or_create(
            invoice=invoice,
            defaults=dict(
                vendor_name=vendor_name,
                vendor_address=vendor_address,
                invoice_number=invoice_number,
                invoice_date=invoice_date,
                due_date=due_date,
                subtotal=subtotal,
                tax_amount=tax_amount,
                total_amount=total_amount,
                currency=currency,
                language=language,
                raw_ocr_text=raw_ocr_text,
                overall_confidence=overall_confidence,
                field_confidence=field_confidence or {},
            ),
        )

        # Replace line items
        data.line_items.all().delete()
        if line_items:
            LineItem.objects.bulk_create(
                [
                    LineItem(
                        invoice_data=data,
                        description=item.get("description", ""),
                        quantity=item.get("quantity"),
                        unit_price=item.get("unit_price"),
                        total_price=item.get("total_price"),
                        confidence=item.get("confidence", 0.0),
                    )
                    for item in line_items
                ]
            )

        logger.info(
            "invoice_data.saved",
            extra={
                "invoice_id": str(invoice.id),
                "line_items_count": len(line_items or []),
                "confidence": overall_confidence,
            },
        )
        return data
