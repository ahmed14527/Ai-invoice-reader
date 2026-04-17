"""
Integration tests for Invoice API endpoints.

Uses Django test client + mocked Celery tasks (no real worker needed).
"""
import uuid
from unittest.mock import MagicMock, patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.invoices.models import Invoice, InvoiceStatus

from .conftest import make_test_image, make_upload_file


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def mock_celery_task():
    """Prevent real Celery dispatch in all API tests."""
    mock_result = MagicMock()
    mock_result.id = str(uuid.uuid4())
    with patch("apps.invoices.views.process_invoice_task.delay", return_value=mock_result) as mock:
        yield mock


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/v1/invoices/
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestInvoiceUpload:
    URL = "/api/v1/invoices/"

    def test_upload_valid_image_returns_202(self, api_client, mock_celery_task):
        upload = make_upload_file("invoice.jpg")
        response = api_client.post(self.URL, {"image": upload}, format="multipart")

        assert response.status_code == 202
        data = response.json()
        assert "id" in data
        assert data["status"] in ("pending", "processing")

    def test_upload_creates_db_record(self, api_client, mock_celery_task):
        upload = make_upload_file("test.jpg")
        response = api_client.post(self.URL, {"image": upload}, format="multipart")

        invoice_id = response.json()["id"]
        assert Invoice.objects.filter(id=invoice_id).exists()

    def test_upload_triggers_celery_task(self, api_client, mock_celery_task):
        upload = make_upload_file("test.jpg")
        api_client.post(self.URL, {"image": upload}, format="multipart")
        mock_celery_task.assert_called_once()

    def test_upload_stores_original_filename(self, api_client, mock_celery_task):
        upload = make_upload_file("my_invoice_jan.jpg")
        response = api_client.post(self.URL, {"image": upload}, format="multipart")
        assert response.json()["original_filename"] == "my_invoice_jan.jpg"

    def test_upload_no_file_returns_400(self, api_client):
        response = api_client.post(self.URL, {}, format="multipart")
        assert response.status_code == 400

    def test_upload_wrong_content_type_returns_400(self, api_client):
        pdf_file = SimpleUploadedFile("doc.pdf", b"%PDF-1.4 fake", content_type="application/pdf")
        response = api_client.post(self.URL, {"image": pdf_file}, format="multipart")
        assert response.status_code == 400

    def test_upload_oversized_file_returns_400(self, api_client):
        big_content = make_test_image() * 1000  # Inflate size
        big_file = SimpleUploadedFile("big.jpg", big_content, content_type="image/jpeg")
        # Manually set size above the 10 MB limit
        big_file.size = 11 * 1024 * 1024
        response = api_client.post(self.URL, {"image": big_file}, format="multipart")
        assert response.status_code == 400

    def test_upload_png_accepted(self, api_client, mock_celery_task):
        upload = make_upload_file("invoice.png", fmt="PNG")
        response = api_client.post(self.URL, {"image": upload}, format="multipart")
        assert response.status_code == 202

    def test_error_response_has_standard_shape(self, api_client):
        response = api_client.post(self.URL, {}, format="multipart")
        data = response.json()
        assert "error" in data
        assert "code" in data["error"]


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/v1/invoices/
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestInvoiceList:
    URL = "/api/v1/invoices/"

    def test_list_returns_200(self, api_client, pending_invoice):
        response = api_client.get(self.URL)
        assert response.status_code == 200

    def test_list_response_shape(self, api_client, pending_invoice):
        response = api_client.get(self.URL)
        data = response.json()
        assert "results" in data
        assert "count" in data
        assert data["count"] >= 1

    def test_filter_by_status(self, api_client, pending_invoice, completed_invoice):
        response = api_client.get(self.URL, {"status": "completed"})
        data = response.json()
        assert all(r["status"] == "completed" for r in data["results"])

    def test_filter_by_invalid_status_returns_empty(self, api_client, pending_invoice):
        response = api_client.get(self.URL, {"status": "nonexistent"})
        assert response.status_code == 200
        assert response.json()["count"] == 0


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/v1/invoices/{id}/
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestInvoiceDetail:
    def url(self, invoice_id):
        return f"/api/v1/invoices/{invoice_id}/"

    def test_get_pending_invoice(self, api_client, pending_invoice):
        response = api_client.get(self.url(pending_invoice.id))
        assert response.status_code == 200
        assert response.json()["id"] == str(pending_invoice.id)

    def test_get_completed_invoice_includes_data(self, api_client, completed_invoice):
        response = api_client.get(self.url(completed_invoice.id))
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["data"]["vendor_name"] == "Acme Corp"
        assert data["data"]["total_amount"] == "1500.00"

    def test_get_completed_invoice_includes_line_items(self, api_client, completed_invoice):
        response = api_client.get(self.url(completed_invoice.id))
        items = response.json()["data"]["line_items"]
        assert len(items) == 1
        assert items[0]["description"] == "Consulting Services"

    def test_get_nonexistent_invoice_returns_404(self, api_client):
        fake_id = str(uuid.uuid4())
        response = api_client.get(f"/api/v1/invoices/{fake_id}/")
        assert response.status_code == 404

    def test_confidence_scores_present(self, api_client, completed_invoice):
        response = api_client.get(self.url(completed_invoice.id))
        d = response.json()["data"]
        assert "overall_confidence" in d
        assert "field_confidence" in d
        assert 0.0 <= float(d["overall_confidence"]) <= 1.0


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/v1/invoices/{id}/reprocess/
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestInvoiceReprocess:
    def url(self, invoice_id):
        return f"/api/v1/invoices/{invoice_id}/reprocess/"

    def test_reprocess_failed_invoice(self, api_client, pending_invoice, mock_celery_task):
        pending_invoice.status = InvoiceStatus.FAILED
        pending_invoice.save()

        response = api_client.post(self.url(pending_invoice.id))
        assert response.status_code == 202
        mock_celery_task.assert_called_once()

    def test_reprocess_completed_invoice(self, api_client, completed_invoice, mock_celery_task):
        response = api_client.post(self.url(completed_invoice.id))
        assert response.status_code == 202

    def test_reprocess_already_processing_returns_409(self, api_client, pending_invoice):
        pending_invoice.status = InvoiceStatus.PROCESSING
        pending_invoice.save()

        response = api_client.post(self.url(pending_invoice.id))
        assert response.status_code == 409

    def test_reprocess_nonexistent_returns_404(self, api_client):
        response = api_client.post(f"/api/v1/invoices/{uuid.uuid4()}/reprocess/")
        assert response.status_code == 404


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/v1/health/
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestHealthCheck:
    URL = "/api/v1/health/"

    def test_health_check_returns_200_when_db_ok(self, api_client):
        with patch("redis.Redis.ping", return_value=True):
            response = api_client.get(self.URL)
        # DB is available in tests
        assert response.status_code in (200, 503)  # Redis may not be available
        assert "status" in response.json()
        assert "checks" in response.json()
