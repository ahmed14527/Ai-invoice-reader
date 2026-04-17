from django.contrib import admin
from .models import Invoice, InvoiceData, LineItem


class LineItemInline(admin.TabularInline):
    model = LineItem
    extra = 0
    readonly_fields = ["id", "confidence"]


class InvoiceDataInline(admin.StackedInline):
    model = InvoiceData
    extra = 0
    readonly_fields = [
        "id", "vendor_name", "vendor_address", "invoice_number",
        "invoice_date", "due_date", "subtotal", "tax_amount",
        "total_amount", "currency", "language", "overall_confidence",
        "field_confidence", "raw_ocr_text", "extracted_at",
    ]
    show_change_link = True


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["id", "original_filename", "status", "file_size", "created_at", "processed_at"]
    list_filter = ["status", "created_at"]
    search_fields = ["id", "original_filename", "task_id"]
    readonly_fields = ["id", "task_id", "created_at", "updated_at", "processed_at"]
    inlines = [InvoiceDataInline]
    ordering = ["-created_at"]


@admin.register(InvoiceData)
class InvoiceDataAdmin(admin.ModelAdmin):
    list_display = ["invoice", "vendor_name", "invoice_date", "total_amount", "overall_confidence"]
    search_fields = ["vendor_name", "invoice_number"]
    inlines = [LineItemInline]
