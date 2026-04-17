"""
Custom exception handling for consistent API error responses.

All errors return:
  {
    "error": {
      "code": "validation_error",
      "message": "Human-readable summary",
      "details": { ... }   # optional
    }
  }
"""
from __future__ import annotations

import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


def custom_exception_handler(exc, context) -> Response | None:
    """
    Override DRF default exception handler to return a uniform shape.
    """
    # Let DRF translate its own exceptions first
    response = drf_exception_handler(exc, context)

    if response is not None:
        view = context.get("view")
        logger.warning(
            "api.exception",
            extra={
                "exception": type(exc).__name__,
                "status_code": response.status_code,
                "view": type(view).__name__ if view else "unknown",
            },
        )
        response.data = {
            "error": {
                "code": _get_error_code(exc),
                "message": _get_message(response.data),
                "details": response.data if isinstance(response.data, dict) else {},
            }
        }
        return response

    # Handle Django's own ValidationError
    if isinstance(exc, DjangoValidationError):
        return Response(
            {"error": {"code": "validation_error", "message": str(exc)}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Unhandled exceptions → 500
    logger.error("api.unhandled_exception", exc_info=exc)
    return Response(
        {"error": {"code": "server_error", "message": "An unexpected error occurred."}},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def _get_error_code(exc) -> str:
    code = getattr(exc, "default_code", None)
    if code:
        return code
    return type(exc).__name__.lower().replace("exception", "_error")


def _get_message(data) -> str:
    if isinstance(data, dict):
        if "detail" in data:
            return str(data["detail"])
        if "non_field_errors" in data:
            return str(data["non_field_errors"][0])
    if isinstance(data, list) and data:
        return str(data[0])
    return "Request failed."
