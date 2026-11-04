FROM python:3.12-slim AS codegen
RUN pip install --no-cache-dir grpcio-tools==1.85.1
WORKDIR /src
COPY proto proto
RUN mkdir generated && python -m grpc_tools.protoc -I proto --python_out=generated --grpc_python_out=generated proto/flight/v1/flight.proto

FROM python:3.12-slim
WORKDIR /service
COPY flight-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY flight-service/app app
COPY --from=codegen /src/generated generated
ENV PYTHONPATH=/service/generated PYTHONUNBUFFERED=1
CMD ["python", "-m", "app.main"]
