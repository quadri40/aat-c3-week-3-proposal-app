import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException

from app.config import get_settings
from app.errors import AppError, correlation_id
from app.logs import configure_logging
from app.routes import admin, auth, files, manager, proposals, public
from app.routes.deps import Db

configure_logging()
log = logging.getLogger("api")

_production = get_settings().environment == "production"
app = FastAPI(
    title="AI Proposal API",
    docs_url=None if _production else "/docs",
    redoc_url=None,
    openapi_url=None if _production else "/openapi.json",
)
app.include_router(auth.router)
app.include_router(proposals.router)
app.include_router(files.router)
app.include_router(public.router)
app.include_router(admin.router)
app.include_router(manager.router)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Webhooks carry a signature and no cookie, so the cross-site check doesn't apply.
WEBHOOKS = "/api/public/webhooks/"
CLIENT_LINKS = "/api/public/proposals/"


def _respond(error: AppError) -> JSONResponse:
    return JSONResponse(error.envelope(), status_code=error.status)


@app.middleware("http")
async def request_context(request: Request, call_next):
    correlation_id.set(f"req_{uuid.uuid4().hex}")
    started = time.perf_counter()
    path = request.url.path
    if (
        request.method not in SAFE_METHODS
        and "x-requested-with" not in request.headers
        and not path.startswith(WEBHOOKS)
    ):
        # Other sites can't add this header without a CORS check, which we never grant.
        response = _respond(AppError("CSRF_CHECK_FAILED", "Reload the page and try again.", status=403))
    else:
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error")
            response = _respond(
                AppError(
                    "INTERNAL_ERROR",
                    "Something went wrong on our side. Try again.",
                    status=500,
                    retryable=True,
                )
            )
    response.headers["X-Correlation-ID"] = correlation_id.get()
    response.headers["Cache-Control"] = "no-store"
    if path.startswith(CLIENT_LINKS):
        path = CLIENT_LINKS + "[token]"  # The link is the client's password, so keep it out of logs.
    if path != "/healthz":
        log.info(
            "request",
            extra={
                "method": request.method,
                "path": path,
                "status": response.status_code,
                "ms": round((time.perf_counter() - started) * 1000),
            },
        )
    return response


@app.exception_handler(AppError)
async def on_app_error(_: Request, error: AppError) -> JSONResponse:
    return _respond(error)


def _field(place: tuple[int | str, ...]) -> str:
    """The form field's name. For a row in a table, also which row: price_items.0.amount."""
    if "intake" in place[:-1]:
        return ".".join(map(str, place[place.index("intake") + 1 :]))
    return str(place[-1])


@app.exception_handler(RequestValidationError)
async def on_invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [
        {"field": _field(e["loc"]), "message": e["msg"].removeprefix("Value error, ")} for e in exc.errors()
    ]
    return _respond(
        AppError(
            "INVALID_REQUEST", "Some of the details can't be saved. Check them.", status=422, fields=fields
        )
    )


@app.exception_handler(HTTPException)
async def on_http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return _respond(AppError("HTTP_ERROR", str(exc.detail), status=exc.status_code))


@app.get("/healthz", include_in_schema=False)
def health(db: Db) -> dict[str, str]:
    db.execute(text("select 1"))
    return {"status": "ok"}
