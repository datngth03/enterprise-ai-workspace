import time
from collections.abc import Callable

from app.modules.ai_gateway.contracts import ProviderRateLimitedError, ProviderUnavailableError

RETRY_AFTER_SECONDS = 1.0


def with_one_retry[T](call: Callable[[], T]) -> T:
    """A second try for problems that often pass within a second.

    Not after a timeout: the user has waited long enough, and the first call may still be billed.
    """
    try:
        return call()
    except (ProviderRateLimitedError, ProviderUnavailableError):
        time.sleep(RETRY_AFTER_SECONDS)
        return call()
