from collections import namedtuple

from cassandra import DriverException
from cassandra.cluster import NoHostAvailable
from cassandra.query import BatchStatement, BatchType

from app import metrics
from app.cassandra import CassandraUnavailable

OrderItem = namedtuple("OrderItem", ["product_id", "zone_id", "quantity"])

QUERIES = {
    "select_processed": "SELECT event_id FROM warehouse.processed_events WHERE event_id = ?",
    "insert_processed": """
        INSERT INTO warehouse.processed_events
        (event_id, event_type, entity_id, occurred_at, processed_at, status, schema_version, supplier_id, kafka_partition, kafka_offset)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,
    "select_product": "SELECT last_event_at FROM warehouse.inventory_by_product WHERE product_id = ?",
    "select_product_zones": "SELECT zone_id, available, reserved FROM warehouse.inventory_by_product_zone WHERE product_id = ?",
    "update_product": "UPDATE warehouse.inventory_by_product SET total_available = ?, total_reserved = ?, last_event_at = ? WHERE product_id = ?",
    "update_product_zone": "UPDATE warehouse.inventory_by_product_zone SET available = ?, reserved = ? WHERE product_id = ? AND zone_id = ?",
    "update_product_zone_supplier": "UPDATE warehouse.inventory_by_product_zone SET available = ?, reserved = ?, supplier_id = ? WHERE product_id = ? AND zone_id = ?",
    "update_zone": "UPDATE warehouse.inventory_by_zone SET available = ?, reserved = ? WHERE zone_id = ? AND product_id = ?",
    "select_order": "SELECT status, items, last_event_at FROM warehouse.orders WHERE order_id = ?",
    "insert_order": "INSERT INTO warehouse.orders (order_id, status, items, created_at, last_event_at) VALUES (?, 'CREATED', ?, ?, ?)",
    "complete_order": "UPDATE warehouse.orders SET status = 'COMPLETED', completed_at = ?, last_event_at = ? WHERE order_id = ?",
}


class Warehouse:
    def __init__(self, session):
        self.session = session
        self.statements = {name: session.prepare(cql) for name, cql in QUERIES.items()}

    def execute(self, statement, timeout=None):
        try:
            return self.session.execute(statement, timeout=timeout)
        except (DriverException, NoHostAvailable) as error:
            metrics.cassandra_write_errors_total.inc()
            raise CassandraUnavailable(str(error)) from error

    def read(self, name, parameters=(), timeout=None):
        return self.execute(self.statements[name].bind(parameters), timeout)

    def write(self, statements):
        batch = BatchStatement(batch_type=BatchType.LOGGED)
        for name, parameters in statements:
            batch.add(self.statements[name].bind(parameters))
        return self.execute(batch)
