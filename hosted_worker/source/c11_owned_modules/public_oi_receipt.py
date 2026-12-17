"""Scoped public Binance USD-M OI evidence collection; no order access."""
from dataclasses import dataclass
from urllib.parse import urlencode

from requests import Request, RequestException, Response, Session
from requests.adapters import HTTPAdapter
from requests.structures import CaseInsensitiveDict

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


@dataclass(frozen=True)
class OiReceipt:
    scope: OiRange
    requested: int
    seen: int
    body: bytes


def fetch_receipt(scope, *, wall, budget, send=None, allowed=None, transport=None):
    """Capture the typed public response off-thread, without a DB handle."""
    if type(scope) is not OiRange:
        raise ValueError('C11_ORIGINAL_OI_EXACT_RANGE')
    url=scope.url()
    prepared=Request('GET',url).prepare()
    check_request(prepared.url,prepared.method,prepared.headers,prepared.body)
    if prepared.url!=url:
        raise ValueError('C11_ORIGINAL_OI_PREPARED_SCOPE')
    if send is not None and transport is not None:
        raise ValueError('C11_ORIGINAL_OI_TRANSPORT_CONFLICT')
    session=None
    if send is None and transport is None:
        session=Session()
        session.trust_env=False
        session.mount('https://',HTTPAdapter(max_retries=0,pool_connections=1,pool_maxsize=1))
        send=session.send
    try:
        requested=wall()
        if requested<scope.end or (allowed is not None and not allowed()):
            return None
        budget.claim_public_oi_before_wire()
        try:
            if transport is None:
                response=send(prepared,verify=True,allow_redirects=False,timeout=(2,2),stream=True,
                              proxies={},cert=None)
            else:
                try:
                    proof,raw=transport('futures',url.removeprefix('https://fapi.binance.com'))
                except (OSError,ValueError):
                    return None
                response=Response()
                response.url=url
                response.status_code=proof['status']
                response.headers=CaseInsensitiveDict(proof['headers'])
                response._content=raw
                response._content_consumed=True
            try:
                if response.url!=prepared.url or response.history:
                    return None
                if response.status_code in (418,429):
                    budget.optional_wire_fault(response.status_code,retry_ms(response.headers,wall()) or 0)
                    return None
                if response.status_code!=200:
                    return None
                declared=response.headers.get('Content-Length')
                if declared is not None and (not declared.isdecimal() or int(declared)>_CAP):
                    return None
                body=bytearray()
                for chunk in response.iter_content(65_536):
                    body.extend(chunk)
                    if len(body)>_CAP:
                        return None
                if not body:
                    return None
                seen=wall()
            finally:
                response.close()
        except RequestException:
            return None
        return OiReceipt(scope,requested,seen,bytes(body))
    finally:
        if session is not None:
            session.close()


def apply_receipt(receipt, *, store):
    """Publish using the immutable wire clock, never the owner drain clock."""
    if type(receipt) is not OiReceipt or type(receipt.scope) is not OiRange:
        return False
    scope=receipt.scope
    try:
        scope.url()
        return store.record_usd_oi(scope.symbol,scope.start,scope.end,receipt.requested,
                                   receipt.seen,receipt.body)
    except ValueError:
        return False


def fetch_and_record(scope, *, wall, budget, store, send=None):
    """Synchronous convenience used by the existing isolated wire fixture."""
    return apply_receipt(fetch_receipt(scope,wall=wall,budget=budget,send=send),store=store)
