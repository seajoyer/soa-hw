import logging
import os
import threading
import time
from collections import deque

import grpc

FAILURE_THRESHOLD = int(os.environ["CIRCUIT_BREAKER_FAILURE_THRESHOLD"])
WINDOW_SECONDS = float(os.environ["CIRCUIT_BREAKER_WINDOW_SECONDS"])
OPEN_TIMEOUT_SECONDS = float(os.environ["CIRCUIT_BREAKER_OPEN_TIMEOUT_SECONDS"])
FAILURE_CODES = {
    grpc.StatusCode.UNAVAILABLE,
    grpc.StatusCode.DEADLINE_EXCEEDED,
    grpc.StatusCode.INTERNAL,
    grpc.StatusCode.UNKNOWN,
}

CLOSED = "CLOSED"
OPEN = "OPEN"
HALF_OPEN = "HALF_OPEN"

logger = logging.getLogger("circuit_breaker")


class CircuitOpenError(grpc.RpcError):
    def code(self):
        return grpc.StatusCode.UNAVAILABLE

    def details(self):
        return "Flight Service is unavailable: circuit breaker is open"


class CircuitBreakerInterceptor(grpc.UnaryUnaryClientInterceptor):
    def __init__(self):
        self.lock = threading.Lock()
        self.state = CLOSED
        self.failures = deque()
        self.opened_at = 0.0
        self.probe_in_flight = False

    def transition(self, state):
        logger.warning("%s -> %s", self.state, state)
        self.state = state

    def open(self, now):
        self.transition(OPEN)
        self.opened_at = now
        self.failures.clear()

    def allow(self):
        with self.lock:
            if self.state == OPEN:
                if time.monotonic() - self.opened_at < OPEN_TIMEOUT_SECONDS:
                    return False
                self.transition(HALF_OPEN)
            if self.state == HALF_OPEN:
                if self.probe_in_flight:
                    return False
                self.probe_in_flight = True
            return True

    def record(self, failed):
        with self.lock:
            now = time.monotonic()
            if self.state == HALF_OPEN:
                self.probe_in_flight = False
                if failed:
                    self.open(now)
                else:
                    self.transition(CLOSED)
                return
            if self.state == OPEN or not failed:
                return
            self.failures.append(now)
            while now - self.failures[0] > WINDOW_SECONDS:
                self.failures.popleft()
            if len(self.failures) >= FAILURE_THRESHOLD:
                self.open(now)

    def intercept_unary_unary(self, continuation, client_call_details, request):
        if not self.allow():
            raise CircuitOpenError()
        try:
            response = continuation(client_call_details, request)
        except Exception:
            self.record(True)
            raise
        self.record(response.code() in FAILURE_CODES)
        return response
