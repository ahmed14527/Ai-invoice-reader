from django.urls import path
from .views import (
    APIIndexView,
    InvoiceListCreateView,
    InvoiceDetailView,
    InvoiceReprocessView,
    HealthCheckView,
)

urlpatterns = [
    path("", APIIndexView.as_view(), name="api-root"),
    path("invoices/", InvoiceListCreateView.as_view(), name="invoice-list-create"),
    path("invoices/<uuid:invoice_id>/", InvoiceDetailView.as_view(), name="invoice-detail"),
    path("invoices/<uuid:invoice_id>/reprocess/", InvoiceReprocessView.as_view(), name="invoice-reprocess"),
    path("health/", HealthCheckView.as_view(), name="health-check"),
]
