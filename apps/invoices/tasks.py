"""
Celery Tasks for Invoice Processing

Task flow:
  process_invoice_task (triggered on upload)
    → loads Invoice from DB
    → marks status = processing
    → calls InvoiceProcessingService.process()
    → status = completed | failed (handled inside service)
"""
from __future__ import annotations

import logging

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    name="invoices.process_invoice",
    max_retries=3,
    default_retry_delay=60,       # 60s between retries
    acks_late=True,               # Re-queue if worker crashes mid-task
    reject_on_worker_lost=True,
    soft_time_limit=240,
    time_limit=300,
)
def process_invoice_task(self, invoice_id: str) -> dict:
    """
    Background task: run full OCR + parse pipeline for one invoice.

    Args:
        invoice_id: UUID string of the Invoice to process.

    Returns:
        Dict with status and invoice_id.
    """
    from .models import InvoiceStatus
    from .repositories import InvoiceRepository
    from .services import InvoiceProcessingService

    logger.info("task.start", extra={"invoice_id": invoice_id, "task_id": self.request.id})

    invoice = InvoiceRepository.get_by_id(invoice_id)
    if invoice is None:
        logger.error("task.invoice_not_found", extra={"invoice_id": invoice_id})
        return {"status": "error", "detail": "Invoice not found"}

    # Guard against duplicate processing
    if invoice.status == InvoiceStatus.COMPLETED:
        logger.warning("task.already_completed", extra={"invoice_id": invoice_id})
        return {"status": "skipped", "invoice_id": invoice_id}

    # Transition to processing
    InvoiceRepository.mark_processing(invoice, task_id=self.request.id)

    try:
        success = InvoiceProcessingService().process(invoice)
        return {
            "status": "completed" if success else "failed",
            "invoice_id": invoice_id,
        }

    except SoftTimeLimitExceeded:
        InvoiceRepository.mark_failed(invoice, "Processing timed out (soft limit)")
        logger.error("task.soft_timeout", extra={"invoice_id": invoice_id})
        return {"status": "timeout", "invoice_id": invoice_id}

    except Exception as exc:
        logger.error(
            "task.unexpected_error",
            extra={"invoice_id": invoice_id, "error": str(exc)},
            exc_info=True,
        )
        try:
            # Retry with exponential backoff
            raise self.retry(exc=exc, countdown=2 ** self.request.retries * 30)
        except self.MaxRetriesExceededError:
            InvoiceRepository.mark_failed(invoice, f"Max retries exceeded: {exc}")
            return {"status": "failed", "invoice_id": invoice_id}
