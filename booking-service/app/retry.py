import logging
import time

import grpc

MAX_ATTEMPTS = 3
INITIAL_BACKOFF_SECONDS = 0.1
RETRYABLE_CODES = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}

logger = logging.getLogger("retry")


class RetryInterceptor(grpc.UnaryUnaryClientInterceptor):
    def intercept_unary_unary(self, continuation, client_call_details, request):
        for attempt in range(1, MAX_ATTEMPTS + 1):
            response = continuation(client_call_details, request)
            code = response.code()
            if code not in RETRYABLE_CODES or attempt == MAX_ATTEMPTS:
                return response
            backoff = INITIAL_BACKOFF_SECONDS * 2 ** (attempt - 1)
            logger.warning(
                "%s attempt %d/%d failed with %s, retrying in %d ms",
                client_call_details.method, attempt, MAX_ATTEMPTS, code.name, backoff * 1000,
            )
            time.sleep(backoff)
