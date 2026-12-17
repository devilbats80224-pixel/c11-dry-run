from contextlib import closing
import hashlib
import os
import socket
import threading
import unittest
from unittest.mock import patch

from runtime_support.paper.public_market_relay import (
    Refused,Reply,decode_request,encode_request,https_pull,receive_reply,serve_one,transfer,
)


class MarketRelayTests(unittest.TestCase):
    def request(self,origin,target):
        return encode_request(origin,target,"a"*32)

    def test_covers_exact_native_market_and_archive_request_shapes(self):
        calls=[
            ("futures","/fapi/v1/exchangeInfo"),("futures","/fapi/v1/time"),
            ("futures","/fapi/v1/ticker/24hr"),("futures","/fapi/v1/ticker/price?symbol=BTCUSDT"),
            ("futures","/fapi/v1/ticker/bookTicker?symbol=BTCUSDT"),("futures","/fapi/v1/depth?symbol=BTCUSDT&limit=5"),
            ("futures","/fapi/v1/klines?symbol=BTCUSDT&interval=1m&limit=20"),
            ("futures","/fapi/v1/markPriceKlines?symbol=BTCUSDT&interval=5m"),
            ("futures","/fapi/v1/indexPriceKlines?pair=BTCUSDT&interval=1h"),
            ("futures","/fapi/v1/premiumIndex?symbol=BTCUSDT"),
            ("futures","/fapi/v1/fundingRate?symbol=BTCUSDT&limit=2"),
            ("futures","/fapi/v1/aggTrades?symbol=BTCUSDT&limit=10"),
            ("futures","/fapi/v2/ticker/price"),("futures","/fapi/v1/fundingInfo"),
            ("futures","/futures/data/openInterestHist?symbol=BTCUSDT&period=5m&limit=1"),
            ("futures","/futures/data/openInterestHist?symbol=BTCUSDT&period=5m&startTime=300000&endTime=600000&limit=2"),
            ("futures","/fapi/v1/klines?symbol=%E6%97%A5%E6%9C%ACUSDT&interval=1m&limit=20"),
            ("archive","/data/futures/um/daily/klines/BTCUSDT/1m/BTCUSDT-1m-2026-12-01.zip"),
            ("archive","/data/futures/um/monthly/klines/BTCUSDT/1m/BTCUSDT-1m-2026-12.zip.CHECKSUM"),
        ]
        for origin,target in calls:
            with self.subTest(origin=origin,target=target):
                self.assertEqual(decode_request(self.request(origin,target)).target,target)

    def test_exchange_info_exact_queryless_route_on_strict_host_python(self):
        from urllib.parse import parse_qsl
        def strict_host(raw, **opts):
            if raw == "" and opts.get("strict_parsing"):
                raise ValueError("bad query field")
            return parse_qsl(raw, **opts)
        import paper_public_relay
        from runtime_support.paper.a1_relay_socket_boot import install_exact_classifier_compatibility
        with (patch("weight_catalog.parse_qsl", side_effect=strict_host),
              patch.object(paper_public_relay,"classify_official",paper_public_relay.classify_official)):
            route = "/fapi/v1/exchangeInfo"
            with self.assertRaises(Refused):
                decode_request(self.request("futures", route))
            install_exact_classifier_compatibility(paper_public_relay)
            self.assertEqual(decode_request(self.request("futures", route)).target, route)
            self.assertEqual(decode_request(self.request("futures", "/fapi/v1/time")).target, "/fapi/v1/time")
            with self.assertRaises(Refused):
                decode_request(self.request("futures", "/fapi/v1/time?signature=x"))
            for origin, target in (("futures", route + "?"), ("futures", route + "?apiKey=x"),
                                    ("futures", route + "?signature=x"), ("futures", route + "/"),
                                    ("archive", route), ("futures", "/fapi/v1/order")):
                with self.assertRaises(Refused):
                    decode_request(self.request(origin, target))
            for raw in (self.request("futures", route).replace(b'"GET"', b'"POST"'),
                        self.request("futures", route)[:-1] + b',"Authorization":"x"}'):
                with self.assertRaises(Refused):
                    decode_request(raw)

    def test_rejects_order_and_escape_routes_before_upstream_call(self):
        for origin,target in [
            ("futures","/fapi/v1/order"),("futures","/fapi/v2/account"),
            ("futures","/fapi/v1/time?%73ignature=x"),("futures","/fapi/v1/time?apiKey=x"),
            ("futures","/fapi/v1/depth?symbol=BTCUSDT&symbol=ETHUSDT"),
            ("futures","/fapi/v1/klines?symbol=BTCUSDT&interval=2m"),
            ("futures","/futures/data/openInterestHist?symbol=BTCUSDT&period=5m&limit=99"),
            ("futures","//fapi.binance.com/fapi/v1/time"),("futures","/fapi/v1/%2e%2e/order"),
            ("futures","/fapi/v1/time#ignored"),("arbitrary","/fapi/v1/time"),
            ("archive","/data/futures/um/daily/klines/BTCUSDT/1m/ETHUSDT-1m-2026-12-01.zip"),
            ("archive","/data/futures/um/daily/klines/BTCUSDT/1m/BTCUSDT-1m-2026-12-01.zip?a=b"),
        ]:
            with self.subTest(origin=origin,target=target):
                with self.assertRaises(Refused):
                    decode_request(self.request(origin,target))
        raw=self.request("futures","/fapi/v1/time")
        for tampered in (raw.replace(b'"GET"',b'"POST"'),raw[:-1]+b',"Authorization":"x"}',
                         raw[:-1]+b',"origin":"futures"}'):
            with self.assertRaises(Refused):
                decode_request(tampered)

    def test_keeps_raw_status_and_weight_but_never_follows_redirect_or_cookies(self):
        request=decode_request(self.request("futures","/fapi/v1/time"))
        for status in (200,429,503):
            fixture=Reply(status,(("Content-Type","application/json"),("X-MBX-USED-WEIGHT-1M","42"),
                ("Retry-After","3"),("Set-Cookie","fixture-not-forwarded")),b'{"fixture":true}')
            out=transfer(request,lambda q: fixture)
            self.assertEqual((out.status,out.body),(status,fixture.body))
            self.assertEqual(dict(out.headers)["retry-after"],"3")
            self.assertEqual(dict(out.headers)["x-mbx-used-weight-1m"],"42")
            self.assertNotIn("set-cookie",dict(out.headers))
        with self.assertRaises(Refused):
            transfer(request,lambda q: Reply(302,(("Location","https://other.invalid/"),),b""))

    def test_https_connector_uses_fixed_tls_origin_and_no_auth_or_redirect(self):
        request=decode_request(self.request("futures","/fapi/v1/time"))
        with patch("runtime_support.paper.public_market_relay.http.client.HTTPSConnection") as cls:
            conn=cls.return_value
            response=conn.getresponse.return_value
            response.status=302
            with self.assertRaises(Refused):
                https_pull(request)
            self.assertEqual(cls.call_args.args,("fapi.binance.com",))
            self.assertTrue(cls.call_args.kwargs["context"].check_hostname)
            conn.request.assert_called_once_with("GET","/fapi/v1/time",headers={"Accept-Encoding":"identity"})
            response.read.assert_not_called()
            conn.close.assert_called_once()

    def test_response_wrong_target_cannot_be_reused_under_same_nonce(self):
        import json
        request=decode_request(self.request("futures","/fapi/v1/time"))
        reply={"body_sha256":hashlib.sha256(b"").hexdigest(),"body_size":0,"headers":{},
               "nonce":request.nonce,"observed_origin":"futures","observed_target":"/fapi/v1/exchangeInfo",
               "received_ms":1,"status":200}
        data=json.dumps(reply,sort_keys=True,separators=(",",":")).encode("ascii")
        a,b=socket.socketpair()
        with closing(a),closing(b):
            a.sendall(len(data).to_bytes(4,"big")+data)
            with self.assertRaises(Refused):
                receive_reply(b,request)

    @unittest.skipUnless(hasattr(socket,"SO_PEERCRED"),"Linux Unix peer credentials")
    def test_real_unix_peer_gate_frames_and_receipts(self):
        calls=[]
        def upstream(request):
            calls.append(request.target)
            return Reply(503,(("Retry-After","3"),),b"synthetic no market data")
        raw=self.request("futures","/fapi/v1/time")
        for uid in (os.geteuid()+1,os.geteuid()):
            a,b=socket.socketpair()
            with closing(a),closing(b):
                t=threading.Thread(target=serve_one,args=(a,uid,os.getegid(),upstream))
                t.start()
                b.sendall(len(raw).to_bytes(4,"big")+raw)
                if uid==os.geteuid():
                    evidence,body=receive_reply(b,decode_request(raw))
                    self.assertEqual(evidence["body_sha256"],hashlib.sha256(body).hexdigest())
                    self.assertEqual((evidence["status"],evidence["observed_origin"]), (503,"futures"))
                else:
                    with self.assertRaises(Refused):
                        receive_reply(b,decode_request(raw))
                t.join(2)
                self.assertFalse(t.is_alive())
        self.assertEqual(calls,["/fapi/v1/time"])
