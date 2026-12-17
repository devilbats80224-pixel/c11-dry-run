import json
import unittest
from a1_transit_owner_handoff import owner_status, check

class OwnerHandoff(unittest.TestCase):
    def test_pre_init_only_never_emits_cluster_receipt(self):
        data=dict(initialized=False,sealed=True,standby=True,cluster_id="not public")
        got=owner_status(501,json.dumps(data).encode())
        self.assertEqual(got["wallet_usdt"],1000)
        self.assertEqual(got["state"],"A1_OWNER_HANDOFF_UNINITIALIZED_NO_AUTHORIZATION")
        self.assertNotIn("cluster_id",got)
        for status, changed in ((200,{}),(307,{}),(501,{"sealed":False}),(501,{"initialized":0}),
                                (501,{"standby":False}),(501,{"replication_dr_mode":"secondary"})):
            with self.subTest(status=status,changed=changed), self.assertRaises(PermissionError):
                owner_status(status,json.dumps(data|changed).encode())

    def test_duplicate_oversized_malformed_and_invalid_pin(self):
        for body in (b'{"sealed":true,"sealed":false}', b'x'*8193, b'["unexpected"]',b'broken'):
            with self.subTest(body=body[:30]), self.assertRaises(PermissionError):
                owner_status(501,body)
        for ca,pin in (("relative","a"*64),("/unused","0"*64),("/unused","garbage")):
            with self.assertRaises(PermissionError): check(ca,pin)

    def test_real_loopback_tls_exact_host_leaf_and_route(self):
        import hashlib
        import http.server
        from pathlib import Path
        import ssl
        import subprocess
        import tempfile
        import threading
        from unittest.mock import patch
        import a1_transit_owner_handoff as module

        with tempfile.TemporaryDirectory() as d:
            cert, key = str(Path(d)/"synthetic.pem"),str(Path(d)/"synthetic.key")
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes",
                            "-keyout",key,"-out",cert,"-subj","/CN="+module.HOST,
                            "-addext","subjectAltName=DNS:"+module.HOST,"-days","1"],
                           check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            der=ssl.PEM_cert_to_DER_cert(Path(cert).read_text())
            pin=hashlib.sha256(der).hexdigest()
            seen=[]
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self,*args): pass
                def do_GET(self):
                    seen.append((self.path,self.headers.get("X-Vault-Token"),self.headers.get("Authorization")))
                    self.send_response(501)
                    self.end_headers()
                    self.wfile.write(b'{"initialized":false,"sealed":true,"standby":true}')
            server=http.server.HTTPServer(("127.0.0.1",0),Handler)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert,key)
            server.socket=ctx.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                with patch.object(module,"PORT",server.server_port):
                    self.assertEqual(check(cert,pin)["state"],"A1_OWNER_HANDOFF_UNINITIALIZED_NO_AUTHORIZATION")
                    with self.assertRaises(PermissionError):
                        check(cert,"1"*64)
                self.assertEqual(seen,[("/v1/sys/health",None,None)])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
