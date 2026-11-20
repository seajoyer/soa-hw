from datetime import datetime, timezone

from app.events import ORDER_EVENTS, EventError, validate
from app.store import OrderItem

APPLIED = "APPLIED"
SKIPPED_DUPLICATE = "SKIPPED_DUPLICATE"
SKIPPED_STALE = "SKIPPED_STALE"


def storage_time(value):
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


class Zone:
    def __init__(self, product_id, zone_id, available=0, reserved=0):
        self.product_id = product_id
        self.zone_id = zone_id
        self.available = available or 0
        self.reserved = reserved or 0
        self.touched = False
        self.supplier_id = None
        self.supplier_set = False

    def change(self, available=0, reserved=0):
        if self.available + available < 0:
            raise EventError("VALIDATION_ERROR", f"Insufficient available stock of {self.product_id} in {self.zone_id}: {self.available} < {-available}")
        if self.reserved + reserved < 0:
            raise EventError("VALIDATION_ERROR", f"Insufficient reserved stock of {self.product_id} in {self.zone_id}: {self.reserved} < {-reserved}")
        self.available += available
        self.reserved += reserved
        self.touched = True

    def receive(self, quantity, supplier_id):
        self.change(available=quantity)
        self.supplier_id = supplier_id
        self.supplier_set = True

    def count(self, quantity):
        self.available = quantity
        self.touched = True


class ProductState:
    def __init__(self, warehouse, product_id):
        self.product_id = product_id
        self.zones = {}
        for row in warehouse.read("select_product_zones", (product_id,)):
            self.zones[row.zone_id] = Zone(product_id, row.zone_id, row.available, row.reserved)

    def zone(self, zone_id):
        if zone_id not in self.zones:
            self.zones[zone_id] = Zone(self.product_id, zone_id)
        return self.zones[zone_id]

    def zone_with_stock(self, quantity):
        for zone in self.zones.values():
            if zone.available >= quantity:
                return zone
        raise EventError("VALIDATION_ERROR", f"No zone with available stock of {self.product_id} >= {quantity}")

    def statements(self, occurred_at):
        statements = []
        total_available = 0
        total_reserved = 0
        for zone in self.zones.values():
            total_available += zone.available
            total_reserved += zone.reserved
            if not zone.touched:
                continue
            if zone.supplier_set:
                statements.append(("update_product_zone_supplier", (zone.available, zone.reserved, zone.supplier_id, self.product_id, zone.zone_id)))
            else:
                statements.append(("update_product_zone", (zone.available, zone.reserved, self.product_id, zone.zone_id)))
            statements.append(("update_zone", (zone.available, zone.reserved, zone.zone_id, self.product_id)))
        statements.append(("update_product", (total_available, total_reserved, occurred_at, self.product_id)))
        return statements


def processed_statement(event, version, message, occurred_at, status, entity_id):
    return (
        "insert_processed",
        (
            event["event_id"],
            event["event_type"],
            entity_id,
            occurred_at,
            datetime.now(timezone.utc).replace(tzinfo=None),
            status,
            version,
            event["supplier_id"],
            message.partition(),
            message.offset(),
        ),
    )


def is_stale(last_event_at, occurred_at):
    return last_event_at is not None and occurred_at <= last_event_at


def product_states(warehouse, product_ids):
    states = {}
    for product_id in product_ids:
        if product_id not in states:
            states[product_id] = ProductState(warehouse, product_id)
    return states


def handle_product(warehouse, event, version, message, occurred_at):
    event_type = event["event_type"]
    product_id = event["product_id"]
    row = warehouse.read("select_product", (product_id,)).one()
    if row is not None and is_stale(row.last_event_at, occurred_at):
        warehouse.write([processed_statement(event, version, message, occurred_at, SKIPPED_STALE, product_id)])
        return SKIPPED_STALE
    state = ProductState(warehouse, product_id)
    quantity = event["quantity"]
    zone_id = event["zone_id"]
    if event_type == "PRODUCT_RECEIVED":
        state.zone(zone_id).receive(quantity, event["supplier_id"])
    elif event_type == "PRODUCT_SHIPPED":
        state.zone(zone_id).change(available=-quantity)
    elif event_type == "PRODUCT_MOVED":
        state.zone(event["from_zone_id"]).change(available=-quantity)
        state.zone(event["to_zone_id"]).change(available=quantity)
    elif event_type == "PRODUCT_RESERVED":
        state.zone(zone_id).change(available=-quantity, reserved=quantity)
    elif event_type == "PRODUCT_RELEASED":
        state.zone(zone_id).change(available=quantity, reserved=-quantity)
    else:
        state.zone(zone_id).count(quantity)
    statements = state.statements(occurred_at)
    statements.append(processed_statement(event, version, message, occurred_at, APPLIED, product_id))
    warehouse.write(statements)
    return APPLIED


def handle_order(warehouse, event, version, message, occurred_at):
    event_type = event["event_type"]
    order_id = event["order_id"]
    order = warehouse.read("select_order", (order_id,)).one()
    if event_type == "ORDER_CREATED":
        if order is not None:
            raise EventError("PROCESSING_ERROR", f"Order {order_id} already exists")
        states = product_states(warehouse, [item["product_id"] for item in event["items"]])
        items = []
        for item in event["items"]:
            state = states[item["product_id"]]
            zone = state.zone(item["zone_id"]) if item.get("zone_id") else state.zone_with_stock(item["quantity"])
            zone.change(available=-item["quantity"], reserved=item["quantity"])
            items.append(OrderItem(item["product_id"], zone.zone_id, item["quantity"]))
        order_statement = ("insert_order", (order_id, items, occurred_at, occurred_at))
    else:
        if order is None:
            raise EventError("PROCESSING_ERROR", f"Order {order_id} not found")
        if is_stale(order.last_event_at, occurred_at):
            warehouse.write([processed_statement(event, version, message, occurred_at, SKIPPED_STALE, order_id)])
            return SKIPPED_STALE
        if order.status == "COMPLETED":
            raise EventError("PROCESSING_ERROR", f"Order {order_id} is already completed")
        states = product_states(warehouse, [item.product_id for item in order.items])
        for item in order.items:
            states[item.product_id].zone(item.zone_id).change(reserved=-item.quantity)
        order_statement = ("complete_order", (occurred_at, occurred_at, order_id))
    statements = [statement for state in states.values() for statement in state.statements(occurred_at)]
    statements.append(order_statement)
    statements.append(processed_statement(event, version, message, occurred_at, APPLIED, order_id))
    warehouse.write(statements)
    return APPLIED


def handle(warehouse, event, version, message):
    validate(event)
    if warehouse.read("select_processed", (event["event_id"],)).one() is not None:
        return SKIPPED_DUPLICATE
    occurred_at = storage_time(event["timestamp"])
    if event["event_type"] in ORDER_EVENTS:
        return handle_order(warehouse, event, version, message, occurred_at)
    return handle_product(warehouse, event, version, message, occurred_at)
