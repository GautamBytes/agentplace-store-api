import os
import re
import secrets
import sqlite3
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import Path as ApiPath
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from store.database import connect, initialize


@dataclass(frozen=True)
class Settings:
    database: Path
    customer_token: str
    stock_token: str

    def __post_init__(self):
        tokens = (self.customer_token, self.stock_token)
        if any(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) is None for token in tokens):
            raise ValueError("Configure two distinct URL-safe tokens of 32 to 128 characters.")
        if secrets.compare_digest(*tokens):
            raise ValueError("Customer and stock tokens must be different.")

    @classmethod
    def from_environment(cls):
        return cls(
            Path(os.environ.get("STORE_DATABASE", "store.sqlite3")),
            os.environ.get("STORE_CUSTOMER_TOKEN", ""),
            os.environ.get("STORE_STOCK_TOKEN", ""),
        )


@dataclass(frozen=True)
class Principal:
    customer_id: str | None


class Stock(BaseModel):
    product_id: str
    name: str
    stock: int
    available: bool


class OrderStatus(BaseModel):
    order_id: str
    status: Literal["processing", "packed", "shipped", "delivered", "cancelled"]


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


ERROR_RESPONSES = {status: {"model": ErrorResponse} for status in (401, 404, 422, 503)}


bearer = HTTPBearer(auto_error=False)
ProductId = Annotated[str, ApiPath(pattern=r"^p_[0-9]{3}$", max_length=5)]
OrderId = Annotated[str, ApiPath(pattern=r"^o_[0-9]{3}$", max_length=5)]


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings.from_environment()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize(config.database)
        yield

    app = FastAPI(title="Store API", version="0.1.0", lifespan=lifespan)

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Principal:
        if credentials is not None and credentials.credentials.isascii():
            if secrets.compare_digest(credentials.credentials, config.customer_token):
                return Principal(customer_id="c_001")
            if secrets.compare_digest(credentials.credentials, config.stock_token):
                return Principal(customer_id=None)
        raise HTTPException(
            401,
            detail={"code": "unauthorized", "message": "A valid Bearer token is required."},
            headers={"WWW-Authenticate": "Bearer"},
        )

    Caller = Annotated[Principal, Depends(authenticate)]

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"code": "request_refused", "message": str(exc.detail)}
        )
        return JSONResponse({"error": detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(
            {
                "error": {
                    "code": "invalid_id",
                    "message": "Use p_ or o_ followed by exactly three digits.",
                }
            },
            status_code=422,
        )

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, exc: sqlite3.Error):
        return JSONResponse(
            {
                "error": {
                    "code": "service_unavailable",
                    "message": "Store data is temporarily unavailable. Try again later.",
                }
            },
            status_code=503,
            headers={"Retry-After": "5"},
        )

    @app.get("/healthz", include_in_schema=False)
    def health():
        with closing(connect(config.database)) as db:
            db.execute("SELECT 1 FROM products LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get(
        "/v1/products/{product_id}/stock",
        response_model=Stock,
        operation_id="get_stock",
        responses=ERROR_RESPONSES,
    )
    def stock(product_id: ProductId, caller: Caller):
        with closing(connect(config.database)) as db:
            row = db.execute(
                "SELECT id, name, stock FROM products WHERE id = ?", (product_id,)
            ).fetchone()
        if row is None:
            raise HTTPException(404, {"code": "product_not_found", "message": "Product not found."})
        return Stock(
            product_id=row["id"], name=row["name"], stock=row["stock"], available=row["stock"] > 0
        )

    @app.get(
        "/v1/orders/{order_id}/status",
        response_model=OrderStatus,
        operation_id="get_order_status",
        responses={**ERROR_RESPONSES, 403: {"model": ErrorResponse}},
    )
    def order_status(order_id: OrderId, caller: Caller):
        if caller.customer_id is None:
            raise HTTPException(
                403, {"code": "forbidden", "message": "This credential cannot read orders."}
            )
        with closing(connect(config.database)) as db:
            row = db.execute(
                "SELECT id, status FROM orders WHERE id = ? AND customer_id = ?",
                (order_id, caller.customer_id),
            ).fetchone()
        if row is None:
            raise HTTPException(404, {"code": "order_not_found", "message": "Order not found."})
        return OrderStatus(order_id=row["id"], status=row["status"])

    return app
