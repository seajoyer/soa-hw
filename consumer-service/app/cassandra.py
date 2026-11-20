import logging
import time

from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, NoHostAvailable
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

logger = logging.getLogger("consumer-service.cassandra")

KEYSPACE = "warehouse"
LOCAL_DC = "dc1"
REQUEST_TIMEOUT_SECONDS = 10
PROTOCOL_VERSION = 5
RETRY_BACKOFF_SECONDS = 2


class CassandraUnavailable(Exception):
    pass


def connect(contact_points, keyspace=None):
    profile = ExecutionProfile(
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=LOCAL_DC)),
        consistency_level=ConsistencyLevel.QUORUM,
        request_timeout=REQUEST_TIMEOUT_SECONDS,
    )
    cluster = Cluster(contact_points.split(","), protocol_version=PROTOCOL_VERSION, execution_profiles={EXEC_PROFILE_DEFAULT: profile})
    while True:
        try:
            return cluster.connect(keyspace)
        except NoHostAvailable as error:
            logger.warning("cassandra is not available yet: %s", error)
            time.sleep(RETRY_BACKOFF_SECONDS)
