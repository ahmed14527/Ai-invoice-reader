"""
Invoice API Views

Endpoints:
  POST   /api/v1/invoices/          — upload invoice image
  GET    /api/v1/invoices/          — list invoices (with optional status filter)
  GET    /api/v1/invoices/{id}/     — retrieve single invoice + extracted data
  POST   /api/v1/invoices/{id}/reprocess/  — re-trigger processing
  GET    /api/v1/health/            — health check
"""
from __future__ import annotations

import logging

from django.utils import timezone
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Invoice, InvoiceStatus
from .repositories import InvoiceRepository
from .serializers import (
    InvoiceListSerializer,
    InvoiceSerializer,
    InvoiceUploadSerializer,
)
from .tasks import process_invoice_task

logger = logging.getLogger(__name__)


class InvoiceListCreateView(APIView):
    """
    POST  — Upload a new invoice image for processing.
    GET   — List all invoices (filterable by status).
    """

    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        tags=["invoices"],
        summary="Upload an invoice image",
        description=(
            "Upload a JPEG/PNG/TIFF invoice image. "
            "The system will asynchronously run OCR and NLP extraction. "
            "Poll `GET /api/v1/invoices/{id}/` to check status."
        ),
        request={"multipart/form-data": InvoiceUploadSerializer},
        responses={
            202: OpenApiResponse(
                response=InvoiceSerializer,
                description="Invoice accepted for processing.",
            ),
            400: OpenApiResponse(description="Validation error (invalid file, too large, etc.)"),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = InvoiceUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": {"code": "validation_error", "details": serializer.errors}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        image_file = serializer.validated_data["image"]

        invoice = InvoiceRepository.create(
            image=image_file,
            original_filename=image_file.name,
            file_size=image_file.size,
            mime_type=getattr(image_file, "content_type", ""),
        )

        # Dispatch async processing task
        task = process_invoice_task.delay(str(invoice.id))
        InvoiceRepository.mark_processing(invoice, task_id=task.id)

        logger.info(
            "api.invoice_uploaded",
            extra={"invoice_id": str(invoice.id), "task_id": task.id},
        )

        out = InvoiceSerializer(invoice, context={"request": request})
        return Response(out.data, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        tags=["invoices"],
        summary="List all invoices",
        parameters=[
            OpenApiParameter(
                name="status",
                description="Filter by processing status",
                enum=[s.value for s in InvoiceStatus],
                required=False,
            )
        ],
        responses={200: InvoiceListSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        status_filter = request.query_params.get("status")
        qs = InvoiceRepository.list_all(status=status_filter)
        serializer = InvoiceListSerializer(qs, many=True, context={"request": request})
        return Response({"results": serializer.data, "count": qs.count()})


class InvoiceDetailView(APIView):
    """
    GET — Retrieve a single invoice with extracted structured data.
    """

    @extend_schema(
        tags=["invoices"],
        summary="Get invoice with extracted data",
        description=(
            "Returns the invoice record and all extracted fields "
            "(vendor, date, line items, total, confidence scores). "
            "If status is `pending` or `processing`, poll again later."
        ),
        responses={
            200: InvoiceSerializer,
            404: OpenApiResponse(description="Invoice not found"),
        },
    )
    def get(self, request: Request, invoice_id: str) -> Response:
        invoice = InvoiceRepository.get_by_id(invoice_id)
        if invoice is None:
            return Response(
                {"error": {"code": "not_found", "message": "Invoice not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = InvoiceSerializer(invoice, context={"request": request})
        return Response(serializer.data)


class InvoiceReprocessView(APIView):
    """
    POST — Re-trigger OCR + parsing for a failed (or completed) invoice.
    """

    @extend_schema(
        tags=["invoices"],
        summary="Reprocess an invoice",
        description="Re-triggers OCR and data extraction for an existing invoice.",
        responses={
            202: OpenApiResponse(description="Reprocessing started"),
            404: OpenApiResponse(description="Invoice not found"),
            409: OpenApiResponse(description="Invoice is already being processed"),
        },
    )
    def post(self, request: Request, invoice_id: str) -> Response:
        invoice = InvoiceRepository.get_by_id(invoice_id)
        if invoice is None:
            return Response(
                {"error": {"code": "not_found", "message": "Invoice not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if invoice.status == InvoiceStatus.PROCESSING:
            return Response(
                {"error": {"code": "conflict", "message": "Invoice is already being processed."}},
                status=status.HTTP_409_CONFLICT,
            )

        task = process_invoice_task.delay(str(invoice.id))
        InvoiceRepository.mark_processing(invoice, task_id=task.id)

        return Response(
            {"message": "Reprocessing started.", "task_id": task.id},
            status=status.HTTP_202_ACCEPTED,
        )


class APIIndexView(APIView):
    """
    GET — API root for /api/v1/.
    """

    @extend_schema(
        tags=["api"],
        summary="API root",
        responses={200: OpenApiResponse(description="API root info")},
    )
    def get(self, request: Request) -> Response:
        return Response(
            {
                "message": "AI Invoice Reader API",
                "endpoints": {
                    "upload_invoice": "/api/v1/invoices/",
                    "invoice_detail": "/api/v1/invoices/{invoice_id}/",
                    "reprocess_invoice": "/api/v1/invoices/{invoice_id}/reprocess/",
                    "health_check": "/api/v1/health/",
                    "docs": "/api/docs/",
                    "schema": "/api/schema/",
                },
            }
        )


class HealthCheckView(APIView):
    """
    GET — Liveness/readiness health check.
    """

    @extend_schema(
        tags=["health"],
        summary="Health check",
        responses={200: OpenApiResponse(description="Service is healthy")},
    )
    def get(self, request: Request) -> Response:
        from django.db import connection
        import redis as redis_lib
        from django.conf import settings

        checks = {}

        # Database
        try:
            connection.ensure_connection()
            checks["database"] = "ok"
        except Exception as e:
            checks["database"] = f"error: {e}"

        # Redis
        try:
            r = redis_lib.from_url(settings.REDIS_URL)
            r.ping()
            checks["redis"] = "ok"
        except Exception as e:
            checks["redis"] = f"error: {e}"

        all_ok = all(v == "ok" for v in checks.values())
        return Response(
            {"status": "healthy" if all_ok else "degraded", "checks": checks},
            status=status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        )
