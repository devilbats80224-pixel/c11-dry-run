"""Official Binance public current 5m quantity. No historical backfill API."""
import http.client
import json
import ssl
from urllib.parse import urlencode

from bridge_protocol import need
from observer_store import FIVE, SYMBOL, wall_ms

HOST = 'fapi.binance.com'
PATH = '/futures/data/openInterestHist'


def _quantity_result(status,content_type,raw,requested,seen):
    need(status==200,f'C11_QUANTITY_HTTP_{status}')
    need(content_type.split(';')[0].strip()=='application/json','C11_QUANTITY_CONTENT_TYPE')
    need(0<len(raw)<=32768,'C11_QUANTITY_SIZE')
    rows=json.loads(raw)
    need(type(rows) is list and len(rows)==1,'C11_QUANTITY_RESPONSE')
    return requested//FIVE*FIVE,requested,seen,rows[0]


def latest_quantity(symbol,*,transport=None):
    need(type(symbol) is str and SYMBOL.fullmatch(symbol) and symbol.endswith('USDT'),
         'C11_QUANTITY_VERIFIED_SYMBOL_REQUIRED')
    query = urlencode({'symbol':symbol,'period':'5m','limit':'1'})
    if transport is not None:
        requested=wall_ms()
        proof,raw=transport('futures',PATH+'?'+query)
        return _quantity_result(proof['status'],proof['headers'].get('content-type',''),
                                raw,requested,wall_ms())
    connection = http.client.HTTPSConnection(HOST, timeout=5, context=ssl.create_default_context())
    try:
        requested = wall_ms()
        connection.request('GET', PATH+'?'+query,headers={'Accept':'application/json'})
        response = connection.getresponse()
        need(response.status==200,f'C11_QUANTITY_HTTP_{response.status}')
        need(response.getheader('Content-Type','').split(';')[0].strip()=='application/json',
             'C11_QUANTITY_CONTENT_TYPE')
        raw = response.read(32769)
        seen = wall_ms()
        return _quantity_result(response.status,response.getheader('Content-Type',''),raw,requested,seen)
    finally:
        connection.close()
