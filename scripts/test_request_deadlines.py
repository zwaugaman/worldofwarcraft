"""Shared HTTP deadlines, cancellation draining and bounded scheduler resources."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import socket
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

import request_deadlines as deadlines
import test_windows_deadlines as http_fixture
import windows_lab as lab


class Transport:
    def __init__(self):
        self.closed=Event()
        self.shutdowns=0

    def shutdown(self,how):
        self.shutdowns+=1

    def close(self):
        self.closed.set()


class SharedDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.scheduler=deadlines.SocketDeadlines(idle_timeout=.03)
        self.addCleanup(lambda:self.assertTrue(self.scheduler.wait_idle(timeout=2)))

    def watch(self,transport,deadline):
        ticket=self.scheduler.watch(transport,deadline)
        self.addCleanup(ticket.cancel)
        return ticket

    def test_simultaneous_deadlines_share_one_worker_and_it_exits_when_idle(self):
        transports=[Transport() for _ in range(24)]
        deadline=time.monotonic()+.03
        tickets=[self.watch(transport,deadline) for transport in transports]
        for transport,ticket in zip(transports,tickets):
            self.assertTrue(transport.closed.wait(timeout=1))
            ticket.cancel()
            self.assertTrue(ticket.expired.is_set())
        self.assertEqual(self.scheduler.stats()["workers_started"],1)
        self.assertTrue(self.scheduler.wait_idle(timeout=1))
        self.assertFalse(self.scheduler.stats()["worker_alive"])
        self.assertEqual(self.scheduler.stats()["pending"],0)

    def test_earlier_arrival_wakes_a_worker_waiting_on_a_later_deadline(self):
        late,early=Transport(),Transport()
        later=self.watch(late,time.monotonic()+10)
        earlier=self.watch(early,time.monotonic()+.02)
        self.assertTrue(early.closed.wait(timeout=1))
        self.assertFalse(late.closed.is_set())
        self.assertTrue(earlier.expired.is_set())
        self.assertFalse(later.expired.is_set())

    def test_cancelled_deadline_cannot_close_a_subsequent_connection(self):
        with ExitStack() as stack:
            first,peer=socket.socketpair()
            stack.enter_context(first)
            stack.enter_context(peer)
            cancelled=self.watch(first,time.monotonic()+.03)
            cancelled.cancel()
            first.close()
            peer.close()
            second,other=socket.socketpair()
            stack.enter_context(second)
            stack.enter_context(other)
            current=self.watch(second,time.monotonic()+10)
            time.sleep(.06)
            other.sendall(b"still open")
            second.settimeout(1)
            self.assertEqual(second.recv(20),b"still open")
            self.assertFalse(cancelled.expired.is_set())
            self.assertFalse(current.expired.is_set())
            current.cancel()

    def test_cancel_drains_an_expiry_already_closing_its_socket(self):
        entered,released,returned=Event(),Event(),Event()
        class BlockedTransport(Transport):
            def shutdown(self,how):
                entered.set()
                released.wait(timeout=2)
                super().shutdown(how)
        transport=BlockedTransport()
        ticket=self.watch(transport,time.monotonic()+.01)
        self.assertTrue(entered.wait(timeout=1))
        def cancel():
            ticket.cancel()
            returned.set()
        caller=Thread(target=cancel)
        caller.start()
        try:
            self.assertFalse(returned.wait(timeout=.02))
        finally:
            released.set()
            caller.join(timeout=1)
        self.assertTrue(returned.is_set())
        self.assertTrue(transport.closed.is_set())
        ticket.cancel()

    def test_many_cancellations_do_not_accumulate_behind_an_active_deadline(self):
        anchor=self.watch(Transport(),time.monotonic()+100)
        for _ in range(5000):
            ticket=self.scheduler.watch(Transport(),time.monotonic()+1000)
            ticket.cancel()
        stats=self.scheduler.stats()
        self.assertEqual(stats["pending"],1)
        self.assertLessEqual(stats["scheduled_entries"],64)
        self.assertEqual(stats["workers_started"],1)
        anchor.cancel()
        self.assertEqual(self.scheduler.stats()["scheduled_entries"],0)

    def test_expirations_compact_cancelled_entries_as_the_active_set_shrinks(self):
        self.watch(Transport(),time.monotonic()+100)
        deadline=time.monotonic()+.2
        expiring=[self.watch(Transport(),deadline) for _ in range(128)]
        for _ in range(200):
            ticket=self.scheduler.watch(Transport(),time.monotonic()+1000)
            ticket.cancel()
        for ticket in expiring:
            self.assertTrue(ticket.expired.wait(timeout=1))
            ticket.cancel()
        stats=self.scheduler.stats()
        self.assertEqual(stats["pending"],1)
        self.assertLessEqual(stats["scheduled_entries"],64)

    def test_transport_error_does_not_disable_other_expirations(self):
        class BrokenTransport(Transport):
            def shutdown(self,how):
                raise RuntimeError("injected transport failure")
        broken=BrokenTransport()
        healthy=Transport()
        first=self.watch(broken,time.monotonic()+.01)
        second=self.watch(healthy,time.monotonic()+.02)
        self.assertTrue(healthy.closed.wait(timeout=1))
        first.cancel()
        second.cancel()
        self.assertTrue(broken.closed.is_set())
        self.assertIsInstance(first.error,RuntimeError)
        self.assertEqual(self.scheduler.stats()["errors"],1)

    def test_failed_worker_start_rolls_back_and_a_later_request_can_start(self):
        for failure in (RuntimeError("cannot create worker"),KeyboardInterrupt()):
            with self.subTest(error=type(failure).__name__):
                with patch.object(Thread,"start",side_effect=failure):
                    with self.assertRaises(type(failure)):
                        self.scheduler.watch(Transport(),time.monotonic()+1)
                self.assertEqual(self.scheduler.stats()["pending"],0)
                self.assertEqual(self.scheduler.stats()["scheduled_entries"],0)
                self.assertFalse(self.scheduler.stats()["worker_alive"])
        transport=Transport()
        ticket=self.watch(transport,time.monotonic()+.01)
        self.assertTrue(transport.closed.wait(timeout=1))
        ticket.cancel()

    def test_idle_worker_restarts_for_new_requests(self):
        first=self.watch(Transport(),time.monotonic()+1)
        first.cancel()
        self.assertTrue(self.scheduler.wait_idle(timeout=1))
        second=self.watch(Transport(),time.monotonic()+.01)
        self.assertTrue(second.expired.wait(timeout=1))
        second.cancel()
        self.assertEqual(self.scheduler.stats()["workers_started"],2)

    def test_real_concurrent_header_and_body_streams_keep_independent_deadlines(self):
        with http_fixture.slow_server("headers") as headers,http_fixture.slow_server("body") as body, \
             http_fixture.slow_server("complete",protocol="HTTP/1.1") as healthy, \
             patch.object(lab.request_deadlines,"watch",side_effect=self.scheduler.watch):
            def slow(port):
                try:
                    lab.local_http("GET",port,"/",timeout=.12)
                except TimeoutError:
                    return "timed out"
                return "unexpected success"
            started=time.monotonic()
            with ThreadPoolExecutor(max_workers=13) as callers:
                failures=[callers.submit(slow,headers if index%2 else body) for index in range(12)]
                success=callers.submit(lab.local_http,"GET",healthy,"/",timeout=2)
                status,payload=success.result(timeout=2)
                self.assertEqual(status,200)
                self.assertEqual(payload,b"r"*150000)
                self.assertTrue(all(future.result(timeout=2)=="timed out" for future in failures))
            self.assertLess(time.monotonic()-started,1.5)
        stats=self.scheduler.stats()
        self.assertEqual(stats["pending"],0)
        self.assertEqual(stats["firing"],0)
        self.assertEqual(stats["workers_started"],1)


if __name__=="__main__":
    unittest.main()
