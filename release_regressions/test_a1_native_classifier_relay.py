"""Native classifier parity through an actual credential-checked local stream."""
from contextlib import closing, nullcontext
import hashlib
import json
import os
import socket
import threading
import unittest
from urllib.parse import parse_qsl
from unittest.mock import patch

from bridge_protocol import Refused
from entry_feed import EntryFeed
import public_market
from runtime_support.paper.public_market_relay import Reply, exchange, serve_one


BODY = json.dumps({"symbols": [
    {"symbol": "BTCUSDT", "underlyingSubType": ["CRYPTO"], "underlyingType": "COIN",
     "contractType": "PERPETUAL", "baseAsset": "BTC", "status": "TRADING",
     "quoteAsset": "USDT", "marginAsset": "USDT"},
    {"symbol": "ETHUSDT", "underlyingSubType": ["CRYPTO"], "underlyingType": "COIN",
     "contractType": "PERPETUAL", "baseAsset": "ETH", "status": "BREAK",
     "quoteAsset": "USDT", "marginAsset": "USDT"},
]}, indent=2).encode()


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Linux Unix peer credentials")
class NativeClassifierRelayTests(unittest.TestCase):
    def test_same_bytes_native_result_cache_and_no_direct_retry(self):
        seen = []
        responses = [429, 503, 200]

        def server(req):
            seen.append((req.origin, req.target))
            return Reply(responses.pop(0), (("Content-Type", "application/json"),
                         ("Retry-After", "3"), ("X-MBX-USED-WEIGHT-1M", "42")), BODY)

        def transport(origin, target):
            a, b = socket.socketpair()
            with closing(a), closing(b):
                thread = threading.Thread(target=serve_one, args=(a, os.geteuid(), os.getegid(), server))
                thread.start()
                try:
                    return exchange(b, origin, target)
                finally:
                    thread.join(2)
                    self.assertFalse(thread.is_alive())

        with patch.object(public_market.http.client, "HTTPSConnection",
                          side_effect=AssertionError("direct HTTPS escaped explicit relay")):
            for status in (429, 503):
                feed = EntryFeed(None, 0, classifier_transport=transport)
                with self.assertRaisesRegex(Refused, f"C11_BINANCE_HTTP_{status}"):
                    feed.refresh_classification()
                with self.assertRaisesRegex(Refused, "C11_BINANCE_CLASSIFICATION_NOT_READY"):
                    feed.refresh_classification()
            feed = EntryFeed(None, 0, classifier_transport=transport)
            result = feed.refresh_classification()
            self.assertEqual(result, public_market.classify(BODY, result.received_monotonic_ns))
            self.assertEqual(result.verified, {"BTCUSDT": "BTC/USDT:USDT"})
            self.assertEqual(result.body_sha256, hashlib.sha256(BODY).hexdigest())
            self.assertIs(feed.refresh_classification(), result)

        self.assertEqual(seen, [("futures", public_market.PATH)] * 3)

    def test_mounted_native_default_classifier_with_strict_host_broker(self):
        packaged = os.environ.get("C11_TEST_PACKAGED_CLASSIFIER_RELAY") == "1"
        if packaged:
            from supervisor_relay import supervisor_scope
        seen = []
        def strict_host(raw, **opts):
            if raw == "" and opts.get("strict_parsing"):
                raise ValueError("bad query field")
            return parse_qsl(raw, **opts)
        def server(req):
            seen.append((req.origin, req.target))
            return Reply(200, (("Content-Type", "application/json"),), BODY)
        def transport(origin, target):
            a,b = socket.socketpair()
            with closing(a), closing(b):
                thread = threading.Thread(target=serve_one, args=(a, os.getuid(), os.getgid(), server))
                thread.start()
                try:
                    return exchange(b, origin, target)
                finally:
                    thread.join(2)
                    self.assertFalse(thread.is_alive())
        import paper_public_relay
        from runtime_support.paper.a1_relay_socket_boot import install_exact_classifier_compatibility
        with (patch("weight_catalog.parse_qsl", side_effect=strict_host),
              patch.object(paper_public_relay,"classify_official",paper_public_relay.classify_official),
              patch("supervisor_relay.sync", side_effect=transport) if packaged else nullcontext(),
              patch.object(public_market.http.client, "HTTPSConnection",
                           side_effect=AssertionError("direct HTTPS forbidden")),
              supervisor_scope(True) if packaged else nullcontext()):
            install_exact_classifier_compatibility(paper_public_relay)
            result = EntryFeed(None, 0, classifier_transport=None if packaged else transport).refresh_classification()
        self.assertEqual(result.verified, {"BTCUSDT": "BTC/USDT:USDT"})
        self.assertEqual(seen, [("futures", public_market.PATH)])

    def test_no_ambiguous_dual_transport(self):
        feed = EntryFeed(None, 0, classifier_transport=lambda *a: self.fail("relay unexpectedly called"))
        feed._reviewed_metaclass_fetch = lambda: self.fail("alternate direct callback unexpectedly called")
        with self.assertRaisesRegex(Refused, "C11_CLASSIFIER_TRANSPORT_CONFLICT"):
            feed.refresh_classification()

    def test_original_default_callback_unchanged(self):
        original = public_market.classify(BODY, public_market.time.monotonic_ns())
        with patch.object(public_market, "fetch", return_value=original) as direct:
            feed = EntryFeed(None, 0)
            self.assertIs(feed.refresh_classification(), original)
            self.assertIs(feed.refresh_classification(), original)
        direct.assert_called_once_with()
