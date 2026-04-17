"""
Invoice Processing Service

Orchestrates the full pipeline:
  1. Load invoice image from storage
  2. Run OCR (ocr_service.py)
  3. Parse structured data (parser_service.py)
  4. Persist results via repository

This is the single entry point called from the Celery task.
"""
from __future__ import annotations

import logging
from typing import Optional

from .ocr_service import OCRService
from .parser_service import ParserService
from ..models import Invoice
from ..repositories import InvoiceRepository, InvoiceDataRepository

logger = logging.getLogger(__name__)

_ocr_service = OCRService()
_parser_service = ParserService()


class InvoiceProcessingService:
    """
    Stateless service that processes a single invoice end-to-end.

    Example usage (from Celery task):
        result = InvoiceProcessingService().process(invoice)
    """

    def process(self, invoice: Invoice) -> bool:
        """
        Run the full OCR → parse → save pipeline.

        Returns:
            True on success, False on failure.
        """
        logger.info("processing.start", extra={"invoice_id": str(invoice.id)})

        # Step 1: Get image path
        image_path = invoice.image.path
        if not image_path:
            self._fail(invoice, "No image path available")
            return False

        # Step 2: OCR
        ocr_result = _ocr_service.extract(image_path)
        if not ocr_result.success:
            self._fail(invoice, f"OCR failed: {ocr_result.error}")
            return False

        logger.info(
            "processing.ocr_done",
            extra={
                "invoice_id": str(invoice.id),
                "chars": len(ocr_result.raw_text),
                "ocr_confidence": ocr_result.avg_confidence,
                "preprocessing": ocr_result.preprocessing_applied,
            },
        )

        # Step 3: Parse
        parsed = _parser_service.parse(
            raw_text=ocr_result.raw_text,
            language=ocr_result.language,
        )

        # Blend OCR signal into per-field confidence
        blended_confidence = self._blend_confidence(
            ocr_avg=ocr_result.avg_confidence,
            parser_confidence=parsed.overall_confidence,
        )

        # Step 4: Save structured data
        InvoiceDataRepository.upsert(
            invoice=invoice,
            vendor_name=parsed.vendor_name,
            vendor_address=parsed.vendor_address,
            invoice_number=parsed.invoice_number,
            invoice_date=parsed.invoice_date,
            due_date=parsed.due_date,
            subtotal=parsed.subtotal,
            tax_amount=parsed.tax_amount,
            total_amount=parsed.total_amount,
            currency=parsed.currency,
            language=parsed.language,
            raw_ocr_text=ocr_result.raw_text,
            overall_confidence=blended_confidence,
            field_confidence={
                **parsed.field_confidence,
                "ocr_avg": round(ocr_result.avg_confidence, 4),
            },
            line_items=[
                {
                    "description": item.description,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                    "total_price": item.total_price,
                    "confidence": item.confidence,
                }
                for item in parsed.line_items
            ],
        )

        InvoiceRepository.mark_completed(invoice)

        logger.info(
            "processing.complete",
            extra={
                "invoice_id": str(invoice.id),
                "overall_confidence": blended_confidence,
                "line_items": len(parsed.line_items),
            },
        )
        return True

    @staticmethod
    def _fail(invoice: Invoice, reason: str):
        InvoiceRepository.mark_failed(invoice, reason)
        logger.error("processing.failed", extra={"invoice_id": str(invoice.id), "reason": reason})

    @staticmethod
    def _blend_confidence(ocr_avg: float, parser_confidence: float) -> float:
        """
        Weighted blend: OCR quality (40%) × parser extraction (60%).
        A great parser result on noisy OCR should still be penalised.
        """
        return round(0.4 * ocr_avg + 0.6 * parser_confidence, 4)
