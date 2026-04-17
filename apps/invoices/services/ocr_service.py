"""
OCR Service

Handles image preprocessing (OpenCV) and raw text extraction (Tesseract).
Supports English and Arabic. Returns OCR result with confidence metadata.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class OCRResult:
    """Typed result from the OCR service."""

    raw_text: str
    language: str = "en"
    avg_confidence: float = 0.0
    word_data: list[dict] = field(default_factory=list)
    preprocessing_applied: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.error is None and bool(self.raw_text.strip())


class OCRService:
    """
    Wraps Tesseract OCR with optional OpenCV preprocessing.

    Usage:
        result = OCRService().extract(image_path)
        if result.success:
            print(result.raw_text)
    """

    # Tesseract config: OEM 3 = LSTM + legacy, PSM 6 = assume uniform block of text
    _TESS_CONFIG = r"--oem 3 --psm 6"
    _TESS_CONFIG_RTL = r"--oem 3 --psm 6 -c preserve_interword_spaces=1"

    def __init__(self):
        self._setup_tesseract()

    def _setup_tesseract(self):
        """Configure pytesseract binary path from Django settings.

        Windows users: install Tesseract from
          https://github.com/UB-Mannheim/tesseract/wiki
        Default install path: C:\\Program Files\\Tesseract-OCR\\tesseract.exe
        Override via TESSERACT_CMD in your .env file.
        """
        try:
            import pytesseract
            from django.conf import settings

            # Windows default; Linux/Mac users override via .env
            default_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            cmd = getattr(settings, "TESSERACT_CMD", default_cmd)
            pytesseract.pytesseract.tesseract_cmd = cmd
            if not os.path.exists(cmd):
                logger.warning(
                    "Tesseract not found at: %s — "
                    "Download from https://github.com/UB-Mannheim/tesseract/wiki",
                    cmd,
                )
        except ImportError:
            logger.warning("pytesseract not installed; OCR unavailable.")

    # ──────────────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────────────

    def extract(self, image_path: str | Path) -> OCRResult:
        """
        Main entry point. Preprocesses image then runs Tesseract.

        Args:
            image_path: Path to the invoice image file.

        Returns:
            OCRResult with raw text and confidence metadata.
        """
        try:
            import pytesseract
            from PIL import Image
        except ImportError as e:
            return OCRResult(raw_text="", error=f"Missing dependency: {e}")

        image_path = Path(image_path)
        if not image_path.exists():
            return OCRResult(raw_text="", error=f"Image not found: {image_path}")

        try:
            img, applied = self._preprocess(image_path)
            lang, config = self._detect_lang_config(img)

            # Full OCR with per-word confidence data
            data = pytesseract.image_to_data(
                img,
                lang=lang,
                config=config,
                output_type=pytesseract.Output.DICT,
            )
            raw_text = pytesseract.image_to_string(img, lang=lang, config=config)

            word_data, avg_conf = self._parse_word_data(data)

            logger.info(
                "ocr.extracted",
                extra={
                    "path": str(image_path),
                    "lang": lang,
                    "avg_confidence": round(avg_conf, 2),
                    "word_count": len(word_data),
                },
            )

            return OCRResult(
                raw_text=raw_text.strip(),
                language=lang,
                avg_confidence=avg_conf,
                word_data=word_data,
                preprocessing_applied=applied,
            )

        except Exception as exc:
            logger.error("ocr.failed", extra={"path": str(image_path), "error": str(exc)})
            return OCRResult(raw_text="", error=str(exc))

    # ──────────────────────────────────────────────────────────────────────────
    # Image Preprocessing (OpenCV)
    # ──────────────────────────────────────────────────────────────────────────

    def _preprocess(self, image_path: Path):
        """
        Apply a preprocessing pipeline to improve OCR accuracy.

        Steps applied (in order):
          1. Convert to grayscale
          2. Denoise (fastNlMeansDenoising)
          3. Adaptive thresholding (binarization)
          4. Deskew (straighten rotated scans)

        Falls back to raw PIL image if OpenCV is unavailable.
        """
        applied: list[str] = []

        try:
            import cv2
            import numpy as np
            from PIL import Image

            img_bgr = cv2.imread(str(image_path))
            if img_bgr is None:
                raise ValueError("OpenCV could not read image")

            # 1. Grayscale
            gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
            applied.append("grayscale")

            # 2. Denoise
            denoised = cv2.fastNlMeansDenoising(gray, h=10, templateWindowSize=7, searchWindowSize=21)
            applied.append("denoise")

            # 3. Adaptive threshold (handles uneven lighting)
            binary = cv2.adaptiveThreshold(
                denoised, 255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY, 11, 2,
            )
            applied.append("adaptive_threshold")

            # 4. Deskew
            binary, skew_angle = self._deskew(binary)
            if abs(skew_angle) > 0.5:
                applied.append(f"deskew({skew_angle:.1f}°)")

            # Convert numpy array → PIL Image for pytesseract
            pil_img = Image.fromarray(binary)
            return pil_img, applied

        except ImportError:
            logger.warning("OpenCV not available; skipping preprocessing.")
            from PIL import Image
            return Image.open(image_path).convert("L"), ["grayscale_pil"]

        except Exception as exc:
            logger.warning("ocr.preprocess_failed", extra={"error": str(exc)})
            from PIL import Image
            return Image.open(image_path), []

    @staticmethod
    def _deskew(image):
        """Correct rotation using Hough line transform."""
        try:
            import cv2
            import numpy as np

            coords = np.column_stack(np.where(image > 0))
            if len(coords) < 10:
                return image, 0.0

            angle = cv2.minAreaRect(coords)[-1]
            if angle < -45:
                angle = -(90 + angle)
            else:
                angle = -angle

            if abs(angle) < 0.5:
                return image, angle

            h, w = image.shape[:2]
            center = (w // 2, h // 2)
            M = cv2.getRotationMatrix2D(center, angle, 1.0)
            rotated = cv2.warpAffine(
                image, M, (w, h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )
            return rotated, angle

        except Exception:
            return image, 0.0

    # ──────────────────────────────────────────────────────────────────────────
    # Language Detection
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _detect_lang_config(pil_img):
        """
        Quick heuristic: run a fast Tesseract pass, check if Arabic chars
        appear in the result.  Fall back to eng-only for speed if no Arabic
        is detected.
        """
        try:
            import pytesseract

            sample = pytesseract.image_to_string(pil_img, lang="eng+ara", config="--psm 11")
            arabic_chars = sum(1 for c in sample if "\u0600" <= c <= "\u06ff")
            if arabic_chars > 5:
                return "ara+eng", r"--oem 3 --psm 6 -c preserve_interword_spaces=1"
            return "eng", r"--oem 3 --psm 6"
        except Exception:
            return "eng", r"--oem 3 --psm 6"

    # ──────────────────────────────────────────────────────────────────────────
    # Word-level Confidence Parsing
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_word_data(data: dict) -> tuple[list[dict], float]:
        """Extract per-word confidence from pytesseract image_to_data output."""
        words = []
        confidences = []

        for i, word in enumerate(data["text"]):
            conf = data["conf"][i]
            if not isinstance(conf, int):
                try:
                    conf = int(conf)
                except (ValueError, TypeError):
                    continue

            if conf < 0 or not word.strip():
                continue

            words.append(
                {
                    "text": word,
                    "confidence": conf / 100.0,
                    "left": data["left"][i],
                    "top": data["top"][i],
                    "width": data["width"][i],
                    "height": data["height"][i],
                }
            )
            confidences.append(conf)

        avg_conf = sum(confidences) / len(confidences) / 100.0 if confidences else 0.0
        return words, round(avg_conf, 4)
