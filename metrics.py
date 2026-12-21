import time

from flask import Response, g, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests handled, by method, route and status code.",
    ["method", "route", "status"],
)
LATENCY = Histogram(
    "http_request_duration_seconds",
    "Time taken to handle a request, by method and route.",
    ["method", "route"],
)

# Health probes and the metrics scrape itself are not user traffic, so they are not counted.
NOT_COUNTED = {"/healthz", "/metrics"}
# Anything else is folded into one label value, so a client cannot create new time series
# by sending odd methods or random paths.
KNOWN_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


def init_metrics(app):
    @app.before_request
    def start_timer():
        g.request_started = time.perf_counter()

    @app.after_request
    def record_request(response):
        route = request.url_rule.rule if request.url_rule else "unmatched"
        if route not in NOT_COUNTED:
            method = request.method if request.method in KNOWN_METHODS else "OTHER"
            started = g.get("request_started", time.perf_counter())
            REQUESTS.labels(method, route, str(response.status_code)).inc()
            LATENCY.labels(method, route).observe(time.perf_counter() - started)
        return response

    @app.route("/metrics")
    def metrics():
        return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)
