from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.core.logging import request_id_var


class AppError(Exception):
    """Base of expected errors. Raise a subclass anywhere; it becomes the HTTP response."""

    status_code: int
    code: str
    message: str
    headers: Mapping[str, str] | None = None


class NotAuthenticatedError(AppError):
    status_code = 401
    code = "not_authenticated"
    message = "Missing, invalid or expired access token"
    headers = {"WWW-Authenticate": "Bearer"}


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"
    message = "Your role does not allow this action"


class RequestTooLargeError(HTTPException):
    """An HTTPException because FastAPI turns any other error during body reading into a 400."""

    def __init__(self) -> None:
        super().__init__(413, "The request body is too large")


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str | None


class ErrorResponse(BaseModel):
    error: ErrorDetail


def error_response(
    status_code: int, code: str, message: str, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    detail = ErrorDetail(code=code, message=message, request_id=request_id_var.get())
    return JSONResponse(ErrorResponse(error=detail).model_dump(), status_code, headers)


def internal_error_response() -> JSONResponse:
    # The details are in the log, under the same request ID.
    return error_response(500, "internal_error", "Something went wrong on the server")


async def _handle_app_error(_: Request, error: AppError) -> JSONResponse:
    return error_response(error.status_code, error.code, error.message, error.headers)


async def _handle_request_too_large(_: Request, error: RequestTooLargeError) -> JSONResponse:
    return error_response(413, "request_too_large", error.detail)


async def _handle_http_exception(_: Request, error: HTTPException) -> JSONResponse:
    """Errors raised by the framework itself, such as an unknown URL."""
    code = HTTPStatus(error.status_code).name.lower()
    return error_response(error.status_code, code, str(error.detail), error.headers)


async def _handle_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    # Name the field and the rule, but never repeat the value: it may be a password.
    problems = [
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()
    ]
    return error_response(422, "validation_error", "; ".join(problems))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestTooLargeError, _handle_request_too_large)
    app.add_exception_handler(HTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
