"""Single flight: concurrent calls with one key share one run of the work (OP3-INT-01, OP12-UNIT-21)."""

import threading
from collections.abc import Callable
from concurrent.futures import Future


class SingleFlight[T]:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._flights: dict[str, Future[T]] = {}

    def run(self, key: str, work: Callable[[], T]) -> T:
        with self._lock:
            flight = self._flights.get(key)
            leader = flight is None
            if flight is None:
                flight = self._flights[key] = Future()
        if not leader:
            return flight.result()
        try:
            flight.set_result(work())
        except BaseException as e:
            flight.set_exception(e)
            raise
        finally:
            with self._lock:
                del self._flights[key]
        return flight.result()
