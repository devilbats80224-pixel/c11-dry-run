"""Native first frame stays tied to inherited OI20 bytes, then rolls natively."""
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from bridge_protocol import Refused
from docker_publication import ORIGIN,Publication,QUERY_SHA,SCHEMA,SOURCE

PROBE="a"*32
RECEIVED=datetime(2026,12,17,12,tzinfo=timezone.utc)
CLOCK=int(RECEIVED.timestamp()*1000)
TICK=10_000_000_000


class FirstPublicFrame(TestCase):
    def setUp(self):
        td=TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root=Path(td.name)/"source"
        root.mkdir()
        root.chmod(0o750)
        self.channel=root/"published"
        self.channel.mkdir()
        self.channel.chmod(0o750)
        self.path=self.channel/"latest.json"
        self.now=[CLOCK+1000,TICK+1_000_000_000]
        self.pub=Publication(root,os.getuid(),os.getgid(),10,lambda:self.now[0],
                             lambda:self.now[1],lambda:("synthetic-boot","time:[111]"))
        self.addCleanup(self.pub.close)

    def publish(self,generation,second):
        payload=dict(schema=SCHEMA,source=SOURCE,origin=ORIGIN,request_sha256=QUERY_SHA,
                     source_as_of=None,observation_only=True,entry_authorized=False,orders_enabled=False,
                     generation=generation,clock_boot="synthetic-boot",clock_namespace="time:[111]",
                     published_wall_ms=CLOCK+second*1000,published_monotonic_ns=TICK+second*10**9,
                     provider_ingestion=dict(status="FRESH_OBSERVATION",terminal=False,http_status=200,
                         offset=0,page_size=60,raw_row_count=60,numeric_rows=60,invalid_rows=0,
                         descending=True,units="PROVIDER_PUBLISHED_RAW_RATIO",
                         received_at=f"2026-12-17T12:00:{second:02d}.000Z",
                         lease_until=f"2026-12-17T12:01:{second:02d}.000Z",
                         rows=[dict(symbol=f"TEST{i:02d}",native_oi_change_24h_raw=str(60-i)) for i in range(60)]))
        raw=json.dumps(payload).encode()
        stage=self.channel/"next.json"
        stage.write_bytes(raw)
        stage.chmod(0o440)
        stage.replace(self.path)
        return sha256(raw).hexdigest()

    def test_first_exact_descriptor_then_next_generation_uses_native_mount(self):
        pin=self.publish(10,0)
        with self.path.open("rb") as source:
            self.pub.bind_first_descriptor(source.fileno(),pin,10)
        self.assertEqual(self.pub.response(PROBE)["generation"],10)
        self.publish(11,2)
        self.now[:]=[CLOCK+3000,TICK+3_000_000_000]
        self.assertEqual(self.pub.response(PROBE)["generation"],11)

    def test_inexact_or_expired_initial_state_refused_without_older_fallback(self):
        pin=self.publish(10,0)
        outsider=self.path.parent/"other"
        outsider.write_bytes(self.path.read_bytes())
        outsider.chmod(0o440)
        with outsider.open("rb") as source:
            with self.assertRaisesRegex(Refused,"C11_DOCKER_FIRST_DESCRIPTOR"):
                self.pub.bind_first_descriptor(source.fileno(),pin,10)
        with self.path.open("rb") as source:
            with self.assertRaisesRegex(Refused,"C11_DOCKER_FIRST_DESCRIPTOR"):
                self.pub.bind_first_descriptor(source.fileno(),"0"*64,10)
            self.pub.bind_first_descriptor(source.fileno(),pin,10)
        self.now[:]=[CLOCK+61000,TICK+61_000_000_000]
        with self.assertRaisesRegex(Refused,"EXPIRED"):
            self.pub.response(PROBE)
        self.publish(11,3)
        with self.assertRaisesRegex(Refused,"FIRST_DESCRIPTOR"):
            self.pub.response(PROBE)

    def test_docker_local_capture_uses_twice_checked_current_file_without_inherited_fd(self):
        self.publish(10,0)
        self.pub.arm_local_initial_descriptor()
        # No file is pinned before the actual first native read, so normal
        # publication rotation during earlier admission isn't a false failure.
        self.publish(11,2)
        self.now[:]=[CLOCK+3000,TICK+3_000_000_000]
        self.assertEqual(self.pub.response(PROBE)["generation"],11)
        self.publish(12,4)
        self.now[:]=[CLOCK+5000,TICK+5_000_000_000]
        self.assertEqual(self.pub.response(PROBE)["generation"],12)
