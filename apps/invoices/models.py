"""
Invoice domain models.

Status flow: pending → processing → completed | failed
"""
import uuid
from django.db import models
from django.utils.translation import gettext_lazy as _


def invoice_upload_path(instance, filename):
    """Upload invoices to media/invoices/<uuid>/<filename>."""
    return f"invoices/{instance.id}/{filename}"


class InvoiceStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    PROCESSING = "processing", _("Processing")
    COMPLETED = "completed", _("Completed")
    FAILED = "failed", _("Failed")


class Invoice(models.Model):
    """
    Core invoice record.

    Stores the uploaded image and tracks processing status.
    Extracted data is stored in the related InvoiceData record.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    image = models.ImageField(upload_to=invoice_upload_path)
    original_filename = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveIntegerField(help_text="File size in bytes")
    mime_type = models.CharField(max_length=100, blank=True)

    status = models.CharField(
        max_length=20,
        choices=InvoiceStatus.choices,
        default=InvoiceStatus.PENDING,
        db_index=True,
    )

    # Celery task reference for status polling
    task_id = models.CharField(max_length=255, blank=True, db_index=True)

    # Failure tracking
    error_message = models.TextField(blank=True)
    retry_count = models.PositiveSmallIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "invoices"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
        ]
        verbose_name = "Invoice"
        verbose_name_plural = "Invoices"

    def __str__(self):
        return f"Invoice {self.id} [{self.status}]"

    @property
    def is_processable(self) -> bool:
        return self.status in (InvoiceStatus.PENDING, InvoiceStatus.FAILED)


class LineItem(models.Model):
    """Individual line item extracted from an invoice."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice_data = models.ForeignKey(
        "InvoiceData", on_delete=models.CASCADE, related_name="line_items"
    )
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(
        max_digits=10, decimal_places=3, null=True, blank=True
    )
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    total_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    confidence = models.FloatField(
        default=0.0,
        help_text="Confidence score 0.0–1.0 for this line item extraction",
    )

    class Meta:
        db_table = "invoice_line_items"
        verbose_name = "Line Item"
        verbose_name_plural = "Line Items"

    def __str__(self):
        return f"{self.description} — {self.total_price}"


class InvoiceData(models.Model):
    """
    Structured data extracted from an invoice.

    One-to-one with Invoice. Created after successful OCR + parsing.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.OneToOneField(
        Invoice, on_delete=models.CASCADE, related_name="data"
    )

    # Extracted fields
    vendor_name = models.CharField(max_length=500, blank=True)
    vendor_address = models.TextField(blank=True)
    invoice_number = models.CharField(max_length=100, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=10, blank=True, default="USD")
    language = models.CharField(max_length=10, blank=True, default="en")

    # Raw OCR output for debugging / reprocessing
    raw_ocr_text = models.TextField(blank=True)

    # Overall confidence score (average across all extracted fields)
    overall_confidence = models.FloatField(default=0.0)

    # Per-field confidence breakdown stored as JSON
    field_confidence = models.JSONField(default=dict, blank=True)

    extracted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "invoice_data"
        verbose_name = "Invoice Data"
        verbose_name_plural = "Invoice Data"

    def __str__(self):
        return f"Data for Invoice {self.invoice_id}"
