import logging
import os
from datetime import timezone

import redis
from redis.sentinel import Sentinel

TTL_SECONDS = 300

logger = logging.getLogger("cache")
sentinel = Sentinel(
    [(host, int(port)) for host, port in (address.split(":") for address in os.environ["REDIS_SENTINELS"].split(","))],
    socket_timeout=1,
    socket_connect_timeout=1,
)
client = sentinel.master_for(os.environ["REDIS_MASTER_NAME"], socket_timeout=1, socket_connect_timeout=1)


def flight_key(flight_id):
    return f"flight:{flight_id}"


def search_key(origin, destination, date):
    return f"search:{origin}:{destination}:{date.isoformat() if date else 'any'}"


def get(key):
    try:
        value = client.get(key)
    except redis.RedisError as error:
        logger.warning("unavailable key=%s error=%s", key, error)
        return None
    logger.info("%s key=%s", "hit" if value is not None else "miss", key)
    return value


def set(key, value):
    try:
        client.set(key, value, ex=TTL_SECONDS)
    except redis.RedisError as error:
        logger.warning("unavailable key=%s error=%s", key, error)


def invalidate_flight(flight):
    date = flight.departure_time.astimezone(timezone.utc).date()
    keys = [
        flight_key(flight.id),
        search_key(flight.origin, flight.destination, date),
        search_key(flight.origin, flight.destination, None),
    ]
    try:
        client.delete(*keys)
    except redis.RedisError as error:
        logger.warning("unavailable keys=%s error=%s", keys, error)
        return
    logger.info("invalidate keys=%s", keys)
