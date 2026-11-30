"""Scoped public Binance USD-M OI evidence collection; no order access."""
from dataclasses import dataclass
from urllib.parse import urlencode

from requests import Request, RequestException, Session
from requests.adapters import HTTPAdapter

from public_only import check_request
from weight_catalog import classify_official
from native_shadow_queue import retry_ms

_ENDPOINT = 'https://fapi.binance.com/futures/data/openInterestHist'
_PERIOD = 300_000
_CAP = 512 * 1024


@dataclass(frozen=True)
class OiRange:
    symbol: str
    start: int
    end: int

    def url(self):
        if type(self.start) is not int or type(self.end) is not int:
            raise ValueError('C11_ORIGINAL_OI_EXACT_RANGE')
        params = dict(symbol=self.symbol, period='5m', startTime=self.start,
                      endTime=self.end, limit=(self.end-self.start)//_PERIOD+1)
        url = _ENDPOINT+'?'+urlencode(params)
        if classify_official(url).oi_requests_5m != 1:
            raise ValueError('C11_ORIGINAL_OI_EXACT_RANGE')
        return url


def fetch_and_record(scope, *, wall, budget, store, send=None):
    """Record only the exact response as observed; the caller owns scheduling."""
    if type(scope) is not OiRange:
        raise ValueError('C11_ORIGINAL_OI_EXACT_RANGE')
    url=scope.url()
    prepared=Request('GET',url).prepare()
    check_request(prepared.url,prepared.method,prepared.headers,prepared.body)
    if prepared.url!=url:
        raise ValueError('C11_ORIGINAL_OI_PREPARED_SCOPE')
    session=None
    if send is None:
        session=Session()
        session.trust_env=False
        session.mount('https://',HTTPAdapter(max_retries=0,pool_connections=1,pool_maxsize=1))
        send=session.send
    try:
        requested=wall()
        if requested<scope.end:
            return False
        budget.claim_public_oi_before_wire()
        try:
            response=send(prepared,verify=True,allow_redirects=False,timeout=(2,2),stream=True,
                          proxies={},cert=None)
            try:
                if response.url!=prepared.url or response.history:
                    return False
                if response.status_code in (418,429):
                    budget.optional_wire_fault(response.status_code,retry_ms(response.headers,wall()) or 0)
                    return False
                if response.status_code!=200:
                    return False
                declared=response.headers.get('Content-Length')
                if declared is not None and (not declared.isdecimal() or int(declared)>_CAP):
                    return False
                body=bytearray()
                for chunk in response.iter_content(65_536):
                    body.extend(chunk)
                    if len(body)>_CAP:
                        return False
                if not body:
                    return False
                seen=wall()
            finally:
                response.close()
        except RequestException:
            return False
        try:
            return store.record_usd_oi(scope.symbol,scope.start,scope.end,requested,seen,bytes(body))
        except ValueError:
            return False
    finally:
        if session is not None:
            session.close()
