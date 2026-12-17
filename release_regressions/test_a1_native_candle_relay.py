"""Use the pinned synchronous and async CCXT parser, without venue traffic."""
from contextlib import closing
import json
import os
import socket
import threading
import unittest
from unittest.mock import patch

from async_native_ccxt import SharedNativeAsync
from public_history_ccxt import ClosedPage, checked_public_one, installed_unsigned
from runtime_support.paper.public_market_relay import Reply, async_exchange, exchange, serve_one


START = 900000
PAGE = ClosedPage("BTCUSDT", START, START + 900000, 15, 60000)
ROWS = [[t, "2.000", "3.00", "1.00", "2.50", "10.00", t+59999,
         "25.00", 2, "1.00", "2.50", "0"] for t in range(START, PAGE.stop, 60000)]
BODY = json.dumps(ROWS, indent=2).encode()


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Linux Unix peer credentials")
class NativeCandleRelay(unittest.IsolatedAsyncioTestCase):
    def wire(self, status, received):
        def call(request):
            received.append((request.origin, request.target))
            return Reply(status, (("Content-Type", "application/json"),
                         ("Retry-After", "3"), ("X-MBX-USED-WEIGHT-1M", "41")),
                         BODY if status == 200 else b'{"msg":"synthetic retry"}')
        a,b = socket.socketpair()
        thread = threading.Thread(target=serve_one,args=(a,os.geteuid(),os.getegid(),call))
        thread.start()
        return a,b,thread

    async def test_pinned_native_lexeme_sequence_and_status(self):
        sync_seen,async_seen = [],[]
        for status in (200,429,503):
            def sync_transport(origin,target):
                a,b,thread = self.wire(status,sync_seen)
                with closing(a),closing(b):
                    try:
                        return exchange(b,origin,target)
                    finally:
                        thread.join(2)
            async def async_transport(origin,target):
                a,b,thread = self.wire(status,async_seen)
                with closing(a),closing(b):
                    try:
                        return await async_exchange(b,origin,target)
                    finally:
                        thread.join(2)
            client=installed_unsigned()
            try:
                with patch.object(client.session,"send",side_effect=AssertionError("direct sync allowed")):
                    reply=checked_public_one(client,PAGE,lambda: True,transport=sync_transport)
            finally:
                client.close()
            class NoDirect:
                def get(self,*args,**kwargs):
                    raise AssertionError("direct async allowed")
            candidate=SharedNativeAsync(NoDirect(),transport=async_transport)
            try:
                ticket,rows=await candidate.page(PAGE.params(),lambda: True)
            finally:
                await candidate.close()
            self.assertEqual((reply.status,ticket.status),(status,status))
            expected=tuple(tuple(row) for row in ROWS) if status==200 else ()
            self.assertEqual(reply.rows,expected)
            self.assertEqual(tuple(tuple(row) for row in rows),expected)
            if status==200:
                self.assertEqual((reply.used,ticket.weight),(41,41))
        self.assertEqual(sync_seen,async_seen)
        self.assertEqual(len(sync_seen),3)
        self.assertTrue(all(origin=="futures" and target.startswith("/fapi/v1/klines?")
                            for origin,target in sync_seen))

    async def test_current_and_historical_oi_and_archive_preserve_clocks_and_bytes(self):
        from auto_cold_archive import Hold
        from runtime_support.paper.relay_archive import RelayArchiveHTTP
        from binance_quantity import latest_quantity
        from public_oi_receipt import OiRange, fetch_receipt
        from bridge_protocol import Refused

        archive="https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/1m/BTCUSDT-1m-2026-12-01.zip"
        actual=[]
        clock=lambda: 900000

        def team(reply):
            def transport(origin,target):
                def wire(req):
                    actual.append((req.origin,req.target))
                    return reply
                a,b=socket.socketpair()
                thread=threading.Thread(target=serve_one,args=(a,os.geteuid(),os.getegid(),wire))
                with closing(a),closing(b):
                    thread.start()
                    try:return exchange(b,origin,target)
                    finally:thread.join(2)
            return transport

        class Budget:
            def __init__(self): self.events=[]
            def claim_public_oi_before_wire(self): self.events.append("claim")
            def optional_wire_fault(self,status,retry): self.events.append((status,retry))
        class Cancel:
            def is_set(self): return False
        native=b'[{"sumOpenInterest":"1.2300","timestamp":600000}]'
        zip_raw=b'PK\x03\x04\x00\x80'
        for status in (200,429,503):
            reply=Reply(status,(("Content-Type","application/json"),("Retry-After","3")),native)
            transport=team(reply)
            with patch("binance_quantity.http.client.HTTPSConnection",
                       side_effect=AssertionError("direct current OI")):
                if status==200:
                    self.assertEqual(latest_quantity("BTCUSDT",transport=transport)[3]["sumOpenInterest"],"1.2300")
                else:
                    with self.assertRaisesRegex(Refused,f"C11_QUANTITY_HTTP_{status}"):
                        latest_quantity("BTCUSDT",transport=transport)
            budget=Budget()
            with patch("public_oi_receipt.Session",side_effect=AssertionError("direct historical OI")):
                receipt=fetch_receipt(OiRange("BTCUSDT",300000,600000),wall=clock,budget=budget,transport=transport)
            self.assertEqual(budget.events,["claim",(429,3000)] if status==429 else ["claim"])
            if status==200:
                self.assertEqual((receipt.body,receipt.requested,receipt.seen),(native,900000,900000))
            else:
                self.assertIsNone(receipt)
            archive_client=RelayArchiveHTTP(clock,relay=team(
                Reply(status,(("Retry-After","3"),),zip_raw)))
            if status==200:
                self.assertEqual(archive_client.get(archive,1024,Cancel()).body,zip_raw)
            else:
                with self.assertRaisesRegex(Hold,"AUTO_ARCHIVE_TRANSIENT"):
                    archive_client.get(archive,1024,Cancel())
                self.assertEqual(archive_client.next_allowed_ms,903000)
        self.assertEqual(len(actual),9)
        with self.assertRaisesRegex(Hold,"AUTO_ARCHIVE_UNVERIFIED"):
            RelayArchiveHTTP(clock,relay=team(Reply(200,(),zip_raw))).get(
                archive.replace("data.binance.vision","different.invalid"),1024,Cancel())
        self.assertEqual(len(actual),9)

    async def test_async_order_request_never_uses_venue(self):
        a,b,thread=self.wire(200,[])
        with closing(a),closing(b):
            try:
                with self.assertRaisesRegex(ValueError,"route or query not allowed"):
                    await async_exchange(b,"futures","/fapi/v1/order")
            finally:
                b.close()
                thread.join(2)


    async def test_denied_native_claim_never_contacts_either_transport(self):
        def forbidden(*args,**kwargs):
            raise AssertionError("denied claim called a transport")
        client=installed_unsigned()
        try:
            with patch.object(client.session,"send",side_effect=forbidden):
                reply=checked_public_one(client,PAGE,lambda:False,transport=forbidden)
            self.assertEqual(reply.rows,())
        finally:
            client.close()
        class NoDirect:
            get=staticmethod(forbidden)
        candidate=SharedNativeAsync(NoDirect(),transport=forbidden)
        try:
            ticket,rows=await candidate.page(PAGE.params(),lambda:False)
            self.assertFalse(ticket.entered)
            self.assertEqual(rows,())
        finally:
            await candidate.close()

    async def test_native_composition_keeps_original_bridge_and_meter_edges(self):
        from aiohttp import ClientSession
        from freqtrade.exceptions import OperationalException
        from requests import Request, Session
        import supervisor_relay as adapter
        from native_site_callbacks import verify_tls
        from inspect import signature

        calls=[]
        def local_sync(origin,target):
            a,b,thread=self.wire(429,calls)
            with closing(a),closing(b):
                try:return exchange(b,origin,target)
                finally:thread.join(2)
        async def local_async(origin,target):
            a,b,thread=self.wire(503,calls)
            with closing(a),closing(b):
                try:return await async_exchange(b,origin,target)
                finally:thread.join(2)
        url="https://fapi.binance.com/fapi/v1/time"
        self.assertFalse(adapter.SCOPED.get())
        with adapter.supervisor_scope(True):
            self.assertTrue(adapter.SCOPED.get())
            with Session() as sync_session, patch.object(adapter,"sync",side_effect=local_sync):
                adapter.wire_session(sync_session,True)
                result=sync_session.send(Request("GET",url).prepare(),verify=True)
                self.assertEqual((result.status_code,result.content,result.headers["retry-after"]),
                                 (429,b'{"msg":"synthetic retry"}',"3"))
                with self.assertRaises(OperationalException):
                    sync_session.send(Request("GET",url.replace("/time","/order")).prepare(),verify=True)
            async with ClientSession(trust_env=False) as session:
                with patch.object(adapter,"asynchronous",side_effect=local_async):
                    adapter.wire_session(session,False)
                    self.assertTrue(verify_tls(signature(session._request).parameters["ssl"].default))
                    async with session.get(url) as result:
                        self.assertEqual((result.status,await result.read(),result.headers["retry-after"]),
                                         (503,b'{"msg":"synthetic retry"}',"3"))
        self.assertFalse(adapter.SCOPED.get())
        self.assertEqual(calls,[("futures","/fapi/v1/time")]*2)
