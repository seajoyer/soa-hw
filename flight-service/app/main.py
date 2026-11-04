import logging
import signal
from concurrent import futures

import grpc

from flight.v1 import flight_pb2_grpc

from app.auth import ApiKeyInterceptor
from app.servicer import FlightServicer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("flight-service")


def serve():
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10), interceptors=[ApiKeyInterceptor()])
    flight_pb2_grpc.add_FlightServiceServicer_to_server(FlightServicer(), server)
    server.add_insecure_port("[::]:50051")
    server.start()
    signal.signal(signal.SIGTERM, lambda *_: server.stop(5))
    logger.info("gRPC server listening on :50051")
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
