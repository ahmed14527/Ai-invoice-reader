"""
DRF Serializers for the invoices domain.
"""
from rest_framework import serializers
from .models import Invoice, InvoiceData, LineItem


class LineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = LineItem
        fields = [
            "id",
            "description",
            "quantity",
            "unit_price",
            "total_price",
            "confidence",
        ]


class InvoiceDataSerializer(serializers.ModelSerializer):
    line_items = LineItemSerializer(many=True, read_only=True)

    class Meta:
        model = InvoiceData
        fields = [
            "vendor_name",
            "vendor_address",
            "invoice_number",
            "invoice_date",
            "due_date",
            "subtotal",
            "tax_amount",
            "total_amount",
            "currency",
            "language",
            "line_items",
            "overall_confidence",
            "field_confidence",
            "extracted_at",
        ]


class InvoiceSerializer(serializers.ModelSerializer):
    """Full invoice representation including extracted data."""

    data = InvoiceDataSerializer(read_only=True)
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = [
            "id",
            "status",
            "original_filename",
            "file_size",
            "mime_type",
            "task_id",
            "error_message",
            "retry_count",
            "image_url",
            "data",
            "created_at",
            "updated_at",
            "processed_at",
        ]
        read_only_fields = fields

    def get_image_url(self, obj: Invoice) -> str | None:
        request = self.context.get("request")
        if obj.image and request:
            return request.build_absolute_uri(obj.image.url)
        return None


class InvoiceUploadSerializer(serializers.Serializer):
    """Validates an incoming invoice upload request."""

    image = serializers.ImageField(
        help_text="Invoice image (JPEG, PNG, TIFF, WebP). Max 10 MB."
    )

    def validate_image(self, value):
        from django.conf import settings

        max_size = getattr(settings, "MAX_UPLOAD_SIZE_BYTES", 10 * 1024 * 1024)
        allowed_types = getattr(
            settings,
            "ALLOWED_IMAGE_TYPES",
            ["image/jpeg", "image/png", "image/tiff", "image/webp"],
        )

        if value.size > max_size:
            raise serializers.ValidationError(
                f"File too large. Maximum size is {max_size // (1024*1024)} MB."
            )

        # content_type may be None for some upload backends
        ct = getattr(value, "content_type", None)
        if ct and ct not in allowed_types:
            raise serializers.ValidationError(
                f"Unsupported file type '{ct}'. "
                f"Allowed: {', '.join(allowed_types)}"
            )

        return value


class InvoiceListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for list endpoints."""

    class Meta:
        model = Invoice
        fields = [
            "id",
            "status",
            "original_filename",
            "file_size",
            "created_at",
            "processed_at",
        ]
