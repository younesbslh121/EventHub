import importlib, os, time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from opentelemetry.propagate import extract
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from shared.store import Store
from shared.telemetry import setup, log, REQUESTS, LATENCY
from shared.security import internal
from shared.bus import start
from shared.seed import seed

name = os.getenv("SERVICE", "gateway")
store = Store(os.getenv("DATABASE_URL", "sqlite:////data/" + name + ".db"))
tracer = setup(name)
service = None
tick = None
if name == "ticket-function":
    from functions.ticket_document.storage import storage
    from functions.ticket_document.handler import handle

    objects = storage()
    handler = lambda m: handle(m, objects)
else:
    if name in ("catalog", "orders", "tickets", "reporting", "provider"):
        module = importlib.import_module("services." + name + ".application")
        cls = getattr(
            module,
            {
                "catalog": "Catalog",
                "orders": "Orders",
                "tickets": "Tickets",
                "reporting": "Reporting",
                "provider": "Provider",
            }[name],
        )
        service = (
            cls(store, ttl=int(os.getenv("RESERVATION_TTL", "600")))
            if name == "catalog"
            else cls(store)
        )
    elif name == "payments":
        from services.payments.application import Payments
        from services.payments.adapters.provider import HttpPaymentProvider

        service = Payments(store, HttpPaymentProvider())
    elif name == "notifications":
        from services.notifications.application import Notifications
        from services.notifications.adapters.channel import channel

        service = Notifications(store, channel())
    handler = getattr(service, "handle", lambda m: None)
    tick = getattr(service, "tick", None)


@asynccontextmanager
async def lifespan(app):
    seed(name, store)
    stop, threads = start(name, store, handler, tick)
    log("service_started", service=name)
    yield
    stop.set()
    for thread in threads:
        thread.join(timeout=2)


app = FastAPI(title="EventHub / " + name, version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def trace_requests(request: Request, call_next):
    started = time.monotonic()
    with tracer.start_as_current_span(
        request.method + " " + request.url.path, context=extract(dict(request.headers))
    ) as span:
        if name != "gateway" and request.url.path not in (
            "/health",
            "/metrics",
            "/openapi.json",
            "/docs",
            "/redoc",
        ):
            try:
                internal(request)
            except HTTPException:
                return Response("Forbidden", status_code=403)
        response = await call_next(request)
        span.set_attribute("http.response.status_code", response.status_code)
        response.headers["X-Trace-Id"] = format(
            span.get_span_context().trace_id, "032x"
        )
        REQUESTS.labels(name, request.method, str(response.status_code)).inc()
        LATENCY.labels(name).observe(time.monotonic() - started)
        if request.url.path not in ("/health", "/metrics"):
            log(
                "http", service=name, path=request.url.path, status=response.status_code
            )
        return response


@app.get("/health")
def health():
    with store.transaction() as tx:
        tx.get("__health__")
    return {"status": "ok", "service": name}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


if name == "ticket-function":

    @app.get("/documents/{tid}")
    def document(tid: str):
        import uuid

        try:
            uuid.UUID(tid)
        except ValueError:
            raise HTTPException(422, "Invalid ID")
        try:
            return Response(objects.get(tid + ".pdf"), media_type="application/pdf")
        except FileNotFoundError:
            raise HTTPException(404, "Billet en cours de génération")
elif name == "gateway":
    from services.gateway.adapters.api import router

    app.include_router(router(store), prefix="/api")
    app.mount("/static", StaticFiles(directory="web"), name="static")

    @app.get("/")
    def home():
        return FileResponse("web/index.html")
else:
    module = importlib.import_module("services." + name + ".adapters.api")
    app.include_router(
        module.router(
            store if name in ("catalog", "payments", "notifications") else service
        )
    )
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
