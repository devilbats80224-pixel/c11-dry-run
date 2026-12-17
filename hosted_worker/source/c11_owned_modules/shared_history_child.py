"""One guarded public-only async CCXT child. No account or database access."""
import asyncio,os,re,socket,ssl,struct,sys,time
sys.path[:0]=['/opt/c11_owned_modules','/opt/c11_worker','/opt/c11_worker/ports',
              '/opt/c11_background_review','/opt/c11','/opt/c11/transport','/freqtrade','/home/ftuser/.local/lib/python3.14/site-packages']
import aiohttp
from requests.adapters import DEFAULT_CA_BUNDLE_PATH
from exact_symbol import quote_contract_shape
from async_native_ccxt import SharedNativeAsync
from child_fs_profile import lock_system_reads
from owner_child_protocol import frame,strict_line,PeerHold
import stage_pin

def millis():
    return time.time_ns()//1000000

def decode_page(p):
    fields={'symbol','start','stop','count','width'}
    if (type(p) is not dict or set(p) not in (fields,fields|{'bootstrap'},fields|{'bootstrap','sweep_subset'},
                          fields|{'terminal_wire'},fields|{'bootstrap','terminal_subset'},
                          fields|{'bootstrap','terminal_subset','terminal_wire'},fields|{'direct_quarter'})
            or any(p[k] is not True for k in set(p)-fields)):
        raise PeerHold('C11_SHARED_PAGE_SHAPE')
    s,a,b,n,w=(p[k] for k in ('symbol','start','stop','count','width'))
    if p.get('direct_quarter') is True:
        q=900000
        if (not quote_contract_shape(s) or len(s)>32 or any(type(v) is not int for v in (a,b,n,w))
                or w!=q or not 0<a<b<=millis() or a%q or b%q or not 1<=n<=495 or b-a!=n*q):
            raise PeerHold('C11_SHARED_EXACT_CLOSED_15M')
        return dict(symbol=s,interval='15m',startTime=a,endTime=b-1,limit=n)
    bootstrap=p.get('bootstrap') is True
    grid,min_count=(60000,1) if bootstrap else (900000,15)
    if (not quote_contract_shape(s) or len(s)>32 or any(type(v) is not int for v in (a,b,n,w))
            or w!=60000 or not (0<a<b<=millis()) or a%grid or b%grid
            or not min_count<=n<=495 or b-a!=n*60000):
        raise PeerHold('C11_SHARED_CLOSED_1M_ONLY')
    return dict(symbol=s,interval='1m',startTime=a,endTime=b-1,limit=n)

async def serve(sock,abi,session,*,transport=None):
    loop=asyncio.get_running_loop()
    # Legacy callers and reviewed fixtures keep their original constructor ABI.
    e=SharedNativeAsync(session) if transport is None else SharedNativeAsync(session,transport=transport)
    buf=b''; parked={}; running={}; revoked=set(); write=asyncio.Lock()
    async def send(value,cap=None):
        data=frame(value) if cap is None else frame(value,cap)
        async with write:
            await loop.sock_sendall(sock,data)
    async def run(tag,params,until,bootstrap,sweep_subset,terminal_wire):
        try:
            status=0;used=None;rows=();at=millis(); wire_ms=None
            def authorize_wire():
                nonlocal wire_ms
                now=millis()
                if tag in revoked or now>=until:return False
                wire_ms=now;return True
            async def response_witness(started,arrived):
                if tag not in revoked:
                    await send({'wire_started':tag,'wire_ms':started,'headers_ms':arrived},256)
            try:
                async with asyncio.timeout(max(0,(until-at)/1000)):
                    extra={}
                    if terminal_wire:extra['response_witness']=response_witness
                    if params['interval']=='15m':extra['direct_quarter']=True
                    t,rows=await e.page(params,authorize_wire,bootstrap=bootstrap,
                                        sweep_subset=sweep_subset,**extra)
                    status,used,at=t.status or 0,t.weight,millis()
            except TimeoutError:
                at=millis()
            try:
                await send(dict(tag=tag,status=status,used=used,rows=rows,received=at,wire_ms=wire_ms))
            except PeerHold:
                await send(dict(tag=tag,status=status,used=used,rows=[],received=at,wire_ms=wire_ms),256)
        finally:
            running.pop(tag,None)
            revoked.discard(tag)
    try:
        while True:
            more=await loop.sock_recv(sock,4096)
            if not more:return
            buf+=more
            lines=buf.split(b'\n');buf=lines.pop()
            if len(buf)>=4096:raise PeerHold('C11_SHARED_COMMAND_TOO_LONG')
            for l in lines:
                x=strict_line(l+b'\n',4096)
                key=next((k for k in ('tag','go','cancel') if k in x),None)
                tag=x.get(key)
                if type(tag) is not str or re.fullmatch('[0-9a-f]{32}',tag) is None:
                    raise PeerHold('C11_SHARED_COMMAND_TAG')
                if set(x)=={'tag','page'}:
                    if tag in parked or tag in running:raise PeerHold('C11_SHARED_DUPLICATE_TAG')
                    page=x['page']
                    parked[tag]=(decode_page(page),page.get('bootstrap') is True,
                                 (page.get('sweep_subset') is True or page.get('terminal_subset') is True),
                                 page.get('terminal_wire') is True)
                    await send({'ready':tag,'abi':abi},256)
                elif set(x)=={'go','until'}:
                    until=x['until'];p=parked.pop(tag,None);now=millis()
                    if p is not None and type(until) is int and now<until<=now+950:
                        running[tag]=asyncio.create_task(run(tag,p[0],until,p[1],p[2],p[3]))
                    elif p is not None:
                        await send(dict(tag=tag,status=0,used=None,rows=[],received=now,wire_ms=None),256)
                elif set(x)=={'cancel'}:
                    parked.pop(tag,None)
                    # Do not cancel a partial socket frame and corrupt the peers.
                    if tag in running:revoked.add(tag)
                else:raise PeerHold('C11_SHARED_COMMAND_SHAPE')
    finally:
        tasks=tuple(running.values())
        for t in tasks:t.cancel()
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)
        await e.close()

async def main(sock,abi,relay=False):
    if relay:
        from supervisor_relay import asynchronous
        await serve(sock,abi,None,transport=asynchronous)
        return
    tls=ssl.create_default_context(cafile=DEFAULT_CA_BUNDLE_PATH)
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=tls),
                cookie_jar=aiohttp.DummyCookieJar(),trust_env=False) as session:
        await serve(sock,abi,session)

def guarded_main():
    with socket.socket(fileno=1) as sock:
        peer=struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))
        if peer!=(os.getppid(),1000,2000):raise PeerHold('C11_SHARED_CHILD_PEER_MISMATCH')
        if stage_pin.AUTH_SHA is None:
            from history_startup_receipt import require_docker_paper_child_parent
            require_docker_paper_child_parent(peer)
        from supervisor_relay import child_mode
        relay=stage_pin.AUTH_SHA is None and child_mode()
        abi,_=lock_system_reads(DEFAULT_CA_BUNDLE_PATH)
        sock.setblocking(False)
        asyncio.run(main(sock,abi,relay))

if __name__=='__main__':
    if sys.argv[1:]!=['--fd','1']:raise SystemExit(24)
    guarded_main()
