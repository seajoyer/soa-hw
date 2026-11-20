import struct
from pathlib import Path

from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import MessageField, SerializationContext

SUBJECT = "warehouse-events-value"
READER_SCHEMA_FILE = "warehouse-events-value-v2.avsc"
SUPPORTED_VERSIONS = (1, 2)

ORDER_EVENTS = ("ORDER_CREATED", "ORDER_COMPLETED")
QUANTITY_EVENTS = ("PRODUCT_RECEIVED", "PRODUCT_SHIPPED", "PRODUCT_MOVED", "PRODUCT_RESERVED", "PRODUCT_RELEASED")

REQUIRED_FIELDS = {
    "PRODUCT_RECEIVED": ("product_id", "quantity", "zone_id"),
    "PRODUCT_SHIPPED": ("product_id", "quantity", "zone_id"),
    "PRODUCT_MOVED": ("product_id", "quantity", "from_zone_id", "to_zone_id"),
    "PRODUCT_RESERVED": ("product_id", "quantity", "zone_id"),
    "PRODUCT_RELEASED": ("product_id", "quantity", "zone_id"),
    "INVENTORY_COUNTED": ("product_id", "quantity", "zone_id"),
    "ORDER_CREATED": ("order_id", "items"),
    "ORDER_COMPLETED": ("order_id",),
}


class EventError(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason


class EventDecoder:
    def __init__(self, registry_url, schema_dir):
        self.registry = SchemaRegistryClient({"url": registry_url})
        self.reader_schema = (Path(schema_dir) / READER_SCHEMA_FILE).read_text()
        self.deserializer = AvroDeserializer(self.registry, self.reader_schema)
        self.versions = self.load_versions()

    def load_versions(self):
        versions = {}
        for version in self.registry.get_versions(SUBJECT):
            details = self.registry.get_version(SUBJECT, version)
            versions[details.schema_id] = version
        return versions

    def decode(self, message):
        value = message.value()
        if len(value) < 5:
            raise EventError("DESERIALIZATION_ERROR", "message is too short to contain a schema id")
        magic, schema_id = struct.unpack(">bI", value[:5])
        if magic != 0:
            raise EventError("DESERIALIZATION_ERROR", f"unsupported wire format: magic byte {magic}")
        version = self.versions.get(schema_id)
        if version is None:
            raise EventError("DESERIALIZATION_ERROR", f"schema id {schema_id} is not registered for {SUBJECT}")
        if version not in SUPPORTED_VERSIONS:
            raise EventError("DESERIALIZATION_ERROR", f"unsupported schema version {version}")
        context = SerializationContext(message.topic(), MessageField.VALUE, message.headers())
        try:
            event = self.deserializer(value, context)
        except Exception as error:
            raise EventError("DESERIALIZATION_ERROR", str(error)) from error
        return version, event


def apply_version(event, version):
    if version == 1:
        return {**event, "supplier_id": None}
    return event


def validate(event):
    event_type = event["event_type"]
    for field in REQUIRED_FIELDS.get(event_type, ()):
        if event.get(field) is None:
            raise EventError("VALIDATION_ERROR", f"Missing required field '{field}' for {event_type}")
    if event_type == "INVENTORY_COUNTED":
        if event["quantity"] < 0:
            raise EventError("VALIDATION_ERROR", f"Invalid counted quantity: {event['quantity']} (must be non-negative)")
    elif event_type in QUANTITY_EVENTS and event["quantity"] <= 0:
        raise EventError("VALIDATION_ERROR", f"Invalid quantity: {event['quantity']} (must be positive)")
    if event_type == "PRODUCT_MOVED" and event["from_zone_id"] == event["to_zone_id"]:
        raise EventError("VALIDATION_ERROR", f"Invalid move: source and destination zones are the same ({event['from_zone_id']})")
    if event_type == "ORDER_CREATED":
        items = event.get("items") or []
        if not items:
            raise EventError("VALIDATION_ERROR", "Order must contain at least one item")
        for item in items:
            if item["quantity"] <= 0:
                raise EventError("VALIDATION_ERROR", f"Invalid quantity: {item['quantity']} (must be positive)")
