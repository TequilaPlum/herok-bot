"""Bound deferred construction separately from the RPC workers that may wait for it."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
import logging
import threading

from agent.memory_provider import ctx_bound, spawn_context_thread

logger = logging.getLogger(__name__)


class BuildTicket:
    """The prompt watchdog and idle-exit probe follow one generation, not a shared worker."""

    def __init__(self) -> None:
        self.done = threading.Event()

    def is_alive(self) -> bool:
        return not self.done.is_set()

    def join(self, timeout: float | None = None) -> None:
        self.done.wait(timeout)


class AgentBuildQueue:
    """Demand can use every slot; speculative prewarms leave one free for a submitted turn.

    Workers drain a burst then exit. No idle thread retains a session's profile or transport.
    Queue membership, promotion, cancellation and the last worker's exit share one lock.
    """

    def __init__(self, max_workers: int) -> None:
        if max_workers < 2:
            raise ValueError("need a prewarm slot and a demand slot")
        self._limit = max_workers
        self._lock = threading.RLock()
        self._workers = 0
        self._warming = 0
        self._streak = 0
        self._warm: OrderedDict[BuildTicket, Callable[[], None]] = OrderedDict()
        self._demand: OrderedDict[BuildTicket, Callable[[], None]] = OrderedDict()

    def submit(self, build: Callable[[], None], *, interactive: bool) -> BuildTicket:
        ticket = BuildTicket()
        with self._lock:
            queue = self._demand if interactive else self._warm
            queue[ticket] = ctx_bound(build)
            self._wake(ticket)
        return ticket

    def promote(self, ticket: BuildTicket) -> None:
        with self._lock:
            if (job := self._warm.pop(ticket, None)) is not None:
                self._demand[ticket] = job
                self._wake(ticket)

    def cancel(self, ticket: BuildTicket) -> bool:
        """Only pending jobs can be withdrawn. Active builds own their orphan cleanup."""
        with self._lock:
            if self._warm.pop(ticket, None) is None and self._demand.pop(ticket, None) is None:
                return False
            ticket.done.set()
            return True

    def _wake(self, ticket: BuildTicket) -> None:
        if self._workers >= self._limit or (not self._demand and self._warming >= self._limit - 1):
            return
        self._workers += 1
        try:
            spawn_context_thread(self._drain, name="tui-agent-build").start()
        except RuntimeError:
            self._workers -= 1
            if not self._workers:
                self.cancel(ticket)
                raise
            logger.warning("Could not add an agent build worker; existing workers will drain", exc_info=True)

    def _drain(self) -> None:
        warming = False
        while True:
            with self._lock:
                if warming:
                    self._warming -= 1
                # Bound the priority burst too: a continuous stream of turns must not starve recovery.
                can_warm = bool(self._warm) and self._warming < self._limit - 1
                if can_warm and (not self._demand or self._streak >= self._limit):
                    ticket, job = self._warm.popitem(last=False)
                    warming = True
                    self._warming += 1
                    self._streak = 0
                elif self._demand:
                    ticket, job = self._demand.popitem(last=False)
                    warming = False
                    self._streak = self._streak + 1 if self._warm else 0
                else:
                    self._workers -= 1
                    return
            try:
                job()
            except BaseException:  # health: allow BLE001 -- one failed build must not strand unrelated waiters
                logger.exception("Agent build worker exited abnormally")
            finally:
                ticket.done.set()
