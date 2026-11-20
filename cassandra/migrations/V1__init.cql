CREATE KEYSPACE IF NOT EXISTS warehouse
  WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3}
  AND durable_writes = true;

CREATE TYPE IF NOT EXISTS warehouse.order_item (
  product_id text,
  zone_id text,
  quantity int
);

CREATE TABLE IF NOT EXISTS warehouse.inventory_by_product_zone (
  product_id text,
  zone_id text,
  available int,
  reserved int,
  PRIMARY KEY (product_id, zone_id)
) WITH CLUSTERING ORDER BY (zone_id ASC);

CREATE TABLE IF NOT EXISTS warehouse.inventory_by_product (
  product_id text PRIMARY KEY,
  total_available int,
  total_reserved int,
  last_event_at timestamp
);

CREATE TABLE IF NOT EXISTS warehouse.inventory_by_zone (
  zone_id text,
  product_id text,
  available int,
  reserved int,
  PRIMARY KEY (zone_id, product_id)
) WITH CLUSTERING ORDER BY (product_id ASC);

CREATE TABLE IF NOT EXISTS warehouse.processed_events (
  event_id uuid PRIMARY KEY,
  event_type text,
  entity_id text,
  occurred_at timestamp,
  processed_at timestamp,
  status text,
  schema_version int,
  kafka_partition int,
  kafka_offset bigint
);

CREATE TABLE IF NOT EXISTS warehouse.orders (
  order_id text PRIMARY KEY,
  status text,
  items list<frozen<warehouse.order_item>>,
  created_at timestamp,
  completed_at timestamp,
  last_event_at timestamp
);
