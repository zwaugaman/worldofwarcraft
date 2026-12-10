"""One lazy, idle-expiring worker for owned loopback HTTP socket deadlines."""
import heapq
import itertools
import math
import socket
import threading
import time


class SocketDeadline:
    def __init__(self,scheduler,transport,expired):
        self._scheduler=scheduler
        self._transport=transport
        self._state="pending"
        self._done=threading.Event()
        self.expired=expired
        self.error=None

    def cancel(self):
        """Cancel a pending expiry or drain the expiry already closing this socket."""
        self._scheduler.cancel(self)

    def _expire(self):
        self.expired.set()
        try:
            try:
                self._transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        finally:
            try:
                self._transport.close()
            except OSError:
                pass


class SocketDeadlines:
    def __init__(self,idle_timeout=1.0):
        if not math.isfinite(idle_timeout) or idle_timeout<=0:
            raise ValueError("Scheduler idle timeout must be positive and finite")
        self._idle_timeout=idle_timeout
        self._condition=threading.Condition()
        self._queue=[]
        self._pending=set()
        self._sequence=itertools.count()
        self._worker=None
        self._firing=0
        self._workers_started=0
        self._errors=0

    def watch(self,transport,deadline,expired=None):
        if not math.isfinite(deadline):
            raise ValueError("Socket deadline must be finite")
        ticket=SocketDeadline(self,transport,expired if expired is not None else threading.Event())
        with self._condition:
            self._pending.add(ticket)
            heapq.heappush(self._queue,(deadline,next(self._sequence),ticket))
            try:
                if self._worker is None:
                    worker=threading.Thread(target=self._run,name="local-http-deadlines",daemon=True)
                    self._worker=worker
                    try:
                        worker.start()
                    except BaseException:
                        if not worker.is_alive():
                            self._worker=None
                        raise
                    self._workers_started+=1
            except BaseException:
                self._pending.discard(ticket)
                ticket._state="cancelled"
                ticket._done.set()
                self._compact()
                self._condition.notify()
                raise
            self._condition.notify()
        return ticket

    def _compact(self):
        if not self._pending:
            self._queue.clear()
        elif len(self._queue)>max(64,2*len(self._pending)):
            self._queue=[entry for entry in self._queue if entry[2] in self._pending]
            heapq.heapify(self._queue)

    def cancel(self,ticket):
        with self._condition:
            if ticket._state=="pending":
                self._pending.remove(ticket)
                ticket._state="cancelled"
                ticket._done.set()
                self._compact()
                self._condition.notify()
        # Never let a late expiry race response/socket teardown after returning.
        ticket._done.wait()

    def _run(self):
        idle_until=None
        while True:
            with self._condition:
                while self._queue and self._queue[0][2] not in self._pending:
                    heapq.heappop(self._queue)
                if not self._pending:
                    if idle_until is None:
                        idle_until=time.monotonic()+self._idle_timeout
                    remaining=idle_until-time.monotonic()
                    if remaining<=0:
                        if self._worker is threading.current_thread():
                            self._worker=None
                        return
                    self._condition.wait(remaining)
                    continue
                idle_until=None
                deadline,_,ticket=self._queue[0]
                remaining=deadline-time.monotonic()
                if remaining>0:
                    self._condition.wait(remaining)
                    continue
                heapq.heappop(self._queue)
                self._pending.remove(ticket)
                self._compact()
                ticket._state="firing"
                self._firing+=1
            try:
                ticket._expire()
            except Exception as error:
                # A single transport failure must not disable other deadlines.
                ticket.error=error
                with self._condition:
                    self._errors+=1
            finally:
                with self._condition:
                    ticket._state="finished"
                    self._firing-=1
                    ticket._done.set()
            ticket=None

    def stats(self):
        with self._condition:
            return {"pending":len(self._pending),"scheduled_entries":len(self._queue),
                    "firing":self._firing,"workers_started":self._workers_started,"errors":self._errors,
                    "worker_alive":self._worker is not None and self._worker.is_alive()}

    def wait_idle(self,timeout=2.0):
        """Observe idle shutdown; do not cancel or close any request."""
        with self._condition:
            worker=self._worker
        if worker is not None:
            worker.join(timeout=timeout)
        with self._condition:
            return self._worker is None and (worker is None or not worker.is_alive())


_scheduler=SocketDeadlines()


def watch(transport,deadline,expired=None):
    return _scheduler.watch(transport,deadline,expired)
