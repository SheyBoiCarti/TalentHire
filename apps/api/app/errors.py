from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


class AppError(Exception):
    def __init__(
        self,
        code: str,
        status: int,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.status = status
        self.message = message
        self.details = details
        super().__init__(message)


def error_response(
    code: str, status: int, message: str, details: dict[str, Any] | None = None
) -> JSONResponse:
    content: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details:
        content["error"]["details"] = details
    return JSONResponse(status_code=status, content=content)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def application_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.code, exc.status, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        paths = sorted(
            {
                ".".join(str(part) for part in error["loc"] if isinstance(part, (str, int)))
                for error in errors
            }
        )
        body_messages = [
            str(error.get("msg", "")).removeprefix("Value error, ").strip()
            for error in errors
            if tuple(error.get("loc", ())) == ("body",) and error.get("msg")
        ]
        if paths == ["body"] and body_messages:
            return error_response(
                "validation_error", 422, "; ".join(dict.fromkeys(body_messages))
            )
        return error_response("validation_error", 422, "Invalid fields: " + ", ".join(paths))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        codes = {
            400: ("invalid_request", "Invalid request"),
            404: ("not_found", "Resource not found"),
            405: ("method_not_allowed", "Method not allowed"),
            413: ("request_too_large", "Request body exceeds the size limit"),
            415: ("unsupported_media_type", "A JSON body is required"),
        }
        code, message = codes.get(exc.status_code, ("http_error", "Request failed"))
        return error_response(code, exc.status_code, message)
