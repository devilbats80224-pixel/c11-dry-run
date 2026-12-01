"""Offline test provider behind installed parent asynchronous IPC boundary."""
from socket import socketpair
from concurrent.futures import Future
from urllib.parse import urlencode
from owner_child_protocol import frame, strict_line
from shared_history_forwarder import SharedHistoryForwarder
from shared_history_child import decode_page
from direct_quarter_lane import DirectQuarterLane
from unittest.mock import patch

def attach_quarter_fixture(scheduler, public):
    history=scheduler.isolated_history
    assert history is not None and getattr(history,'direct_quarter',None) is None
    owner,fixture=socketpair()
    owner.setblocking(False)
    fixture.setblocking(False)
    start=Future()
    start.set_result(owner)
    wire=SharedHistoryForwarder(scheduler.queue.limiter,scheduler.wall,start=lambda:start)
    pump=wire.pump
    pending={}
    buf=b''
    def offline_socket():
        nonlocal buf
        pump()
        while True:
            try:chunk=fixture.recv(65536)
            except BlockingIOError:break
            assert chunk
            buf+=chunk
        lines=buf.split(b'\n')
        buf=lines.pop()
        for line in lines:
            x=strict_line(line+b'\n')
            if 'page' in x:
                with patch('shared_history_child.millis',scheduler.wall):
                    pending[x['tag']]=decode_page(x['page'])
                fixture.sendall(frame(dict(ready=x['tag'],abi=3),256))
            elif 'cancel' in x:
                pending.pop(x['cancel'],None)
            else:
                at=scheduler.wall()
                params=pending.pop(x['go'])
                assert params['interval']=='15m' and at<x['until']
                rows=public('https://fapi.binance.com/fapi/v1/klines?'+urlencode(params))
                fixture.sendall(frame(dict(tag=x['go'],status=200,used=12,rows=rows,received=at,wire_ms=at)))
    wire.pump=offline_socket
    history.store=scheduler.adapter.ready.store
    history.direct_quarter=DirectQuarterLane(wire,history.store,
                                           scheduler.wall,scheduler.plan.mono,
                                           scheduler.covers_native_interval)
    close=history.close
    def finish():
        try:wire.close()
        finally:
            fixture.close()
            return close()
    history.close=finish
