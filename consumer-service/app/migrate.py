import logging
import os
from pathlib import Path

from cassandra.query import SimpleStatement

from app.cassandra import connect

logger = logging.getLogger("consumer-service.migrate")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    session = connect(os.environ["CASSANDRA_CONTACT_POINTS"])
    for path in sorted(Path(os.environ["MIGRATIONS_DIR"]).glob("*.cql")):
        for statement in path.read_text().split(";"):
            if statement.strip():
                session.execute(SimpleStatement(statement.strip()))
        logger.info("applied %s", path.name)


if __name__ == "__main__":
    main()
