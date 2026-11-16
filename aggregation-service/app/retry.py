import logging
import time

MAX_ATTEMPTS = 3
INITIAL_BACKOFF_SECONDS = 0.5

logger = logging.getLogger("aggregation-service.retry")


def retry(action, description):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return action()
        except Exception as error:
            if attempt == MAX_ATTEMPTS:
                raise
            delay = INITIAL_BACKOFF_SECONDS * 2 ** (attempt - 1)
            logger.warning("%s attempt %d/%d failed: %s, retry in %.1fs", description, attempt, MAX_ATTEMPTS, error, delay)
            time.sleep(delay)
