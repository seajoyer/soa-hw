import os
from collections import namedtuple

import grpc

API_KEY = os.environ["FLIGHT_SERVICE_API_KEY"]


class ClientCallDetails(
    namedtuple("ClientCallDetails", ("method", "timeout", "metadata", "credentials", "wait_for_ready", "compression")),
    grpc.ClientCallDetails,
):
    pass


class ApiKeyInterceptor(grpc.UnaryUnaryClientInterceptor):
    def intercept_unary_unary(self, continuation, client_call_details, request):
        details = ClientCallDetails(
            client_call_details.method,
            client_call_details.timeout,
            [*(client_call_details.metadata or []), ("x-api-key", API_KEY)],
            client_call_details.credentials,
            client_call_details.wait_for_ready,
            client_call_details.compression,
        )
        return continuation(details, request)
