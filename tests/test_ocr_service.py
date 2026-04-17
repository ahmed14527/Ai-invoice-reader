"""
Unit tests for OCRService.

OCR itself is mocked — we test the service's preprocessing logic,
error handling, and result normalisation without needing Tesseract installed.
"""
import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image as PILImage

from apps.invoices.services.ocr_service import OCRResult, OCRService


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def _make_pil_image() -> PILImage.Image:
    return PILImage.new("RGB", (400, 300), color=(255, 255, 255))


def _fake_image_to_data():
    """Return pytesseract-style word data dict."""
    return {
        "text": ["Acme", "Corp", "Total", "1500.00", ""],
        "conf": [92, 88, 95, 90, -1],
        "left": [10, 60, 10, 80, 0],
        "top": [10, 10, 50, 50, 0],
        "width": [40, 35, 40, 60, 0],
        "height": [20, 20, 20, 20, 0],
    }


# ──────────────────────────────────────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestOCRResult:
    def test_success_when_text_present(self):
        result = OCRResult(raw_text="Hello world", avg_confidence=0.9)
        assert result.success is True

    def test_not_success_when_error(self):
        result = OCRResult(raw_text="Hello", error="Something went wrong")
        assert result.success is False

    def test_not_success_when_empty_text(self):
        result = OCRResult(raw_text="   \n  ")
        assert result.success is False


class TestOCRService:
    """Tests for OCRService.extract() with pytesseract mocked."""

    def test_returns_failure_when_image_not_found(self, tmp_path):
        service = OCRService()
        result = service.extract(tmp_path / "nonexistent.jpg")

        assert result.success is False
        assert "not found" in result.error.lower()

    def test_extract_returns_raw_text(self, tmp_path):
        """Full happy path with tesseract mocked."""
        # Write a real image file so the path check passes
        img_path = tmp_path / "invoice.jpg"
        _make_pil_image().save(img_path)

        mock_data = _fake_image_to_data()
        expected_text = "Acme Corp\nTotal 1500.00"

        with (
            patch("apps.invoices.services.ocr_service.OCRService._preprocess") as mock_pre,
            patch("pytesseract.image_to_data", return_value=mock_data),
            patch("pytesseract.image_to_string", return_value=expected_text),
            patch("apps.invoices.services.ocr_service.OCRService._detect_lang_config",
                  return_value=("eng", "--oem 3 --psm 6")),
        ):
            mock_pre.return_value = (_make_pil_image(), ["grayscale", "denoise"])
            service = OCRService()
            result = service.extract(img_path)

        assert result.success is True
        assert result.raw_text == expected_text
        assert result.language == "eng"
        assert 0.0 <= result.avg_confidence <= 1.0
        assert "grayscale" in result.preprocessing_applied

    def test_extract_handles_tesseract_exception(self, tmp_path):
        img_path = tmp_path / "invoice.jpg"
        _make_pil_image().save(img_path)

        with (
            patch("apps.invoices.services.ocr_service.OCRService._preprocess") as mock_pre,
            patch("pytesseract.image_to_data", side_effect=Exception("Tesseract binary not found")),
        ):
            mock_pre.return_value = (_make_pil_image(), [])
            service = OCRService()
            result = service.extract(img_path)

        assert result.success is False
        assert result.error is not None

    def test_parse_word_data_filters_low_confidence(self):
        data = {
            "text": ["Hello", "World", "", "Bad"],
            "conf": [90, 85, -1, -1],
            "left": [0, 50, 0, 0],
            "top": [0, 0, 0, 0],
            "width": [40, 40, 0, 0],
            "height": [20, 20, 0, 0],
        }
        words, avg = OCRService._parse_word_data(data)

        assert len(words) == 2
        assert words[0]["text"] == "Hello"
        assert words[1]["text"] == "World"
        assert 0.8 < avg < 1.0

    def test_parse_word_data_empty_input(self):
        data = {"text": [], "conf": [], "left": [], "top": [], "width": [], "height": []}
        words, avg = OCRService._parse_word_data(data)
        assert words == []
        assert avg == 0.0

    def test_deskew_returns_original_on_exception(self):
        import numpy as np
        img = np.ones((100, 100), dtype=np.uint8) * 255
        result, angle = OCRService._deskew(img)
        # Should not raise; returns either corrected or original
        assert result is not None

    def test_arabic_detection_in_lang_config(self):
        """Arabic chars in sample text should trigger ara+eng config."""
        img = _make_pil_image()
        arabic_sample = "فاتورة رقم 001 Total: 500"

        with patch("pytesseract.image_to_string", return_value=arabic_sample):
            lang, config = OCRService._detect_lang_config(img)

        assert "ara" in lang
        assert "preserve_interword_spaces" in config
