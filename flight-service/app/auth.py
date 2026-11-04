import hmac
import os

import grpc

API_KEY = os.environ["FLIGHT_SERVICE_API_KEY"]


def reject(request, context):
    context.abort(grpc.StatusCode.UNAUTHENTICATED, "missing or invalid x-api-key")


class ApiKeyInterceptor(grpc.ServerInterceptor):
    def intercept_service(self, continuation, handler_call_details):
        metadata = dict(handler_call_details.invocation_metadata)
        if hmac.compare_digest(metadata.get("x-api-key", "").encode(), API_KEY.encode()):
            return continuation(handler_call_details)
        return grpc.unary_unary_rpc_method_handler(reject)
