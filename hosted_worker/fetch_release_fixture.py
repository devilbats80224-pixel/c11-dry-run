"""Fetch a reviewed public GitHub fixture. Only pinned bytes reach extraction."""
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from subprocess import run
from tempfile import TemporaryDirectory
from time import sleep
from urllib.parse import urlsplit
import re
import sys

ROOT = ('https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/'
        'c11-ci-replay-fixtures-v1/')
REVIEWED = frozenset(ROOT+name for name in ('c11-ci-paper-replay-v1.tar.gz',
                                            'c11-ci-warm-replay-v1.tar.gz',
                                            'c11-full-official-history-v1.tar.gz',
                                            'october-opening-public-tape.json.gz',
                                            'october-contiguous-8h.json.gz',
                                            'october-modeled-roster-v1.json.gz',
                                            'november-opening-public-tape.json.gz',
                                            'november-contiguous-8h.json.gz',
                                            'october-8h-route-oi.json.gz',
                                            'october-retained-prefix-v1.json.gz',
                                            'november-aiot-retained-v1.json.gz',
                                            'c11-nov-16-source-shards-v1.tar',
                                            'c11-nov-16-original-oi-inputs-v1.tar',
                                            'c11-october-primary-day-00-v1.tar'))
RELEASE_REDIRECTS = frozenset(('release-assets.githubusercontent.com','objects.githubusercontent.com'))
TRANSIENT = frozenset(('429','500','502','503','504'))
ATTEMPTS = 3


def verified_digest(path):
    with path.open('rb') as stream:
        digest=sha256()
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url,pin,target):
    import os
    seed = os.environ.get('C11_FRESH_FULL_PRESEED')
    name = url.removeprefix(ROOT)
    if seed is not None and name in (
            'c11-october-primary-day-00-v1.tar', 'c11-nov-16-source-shards-v1.tar',
            'c11-nov-16-original-oi-inputs-v1.tar'):
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from c11_fresh_full_contract import INPUT_PINS, verified_frozen_input
            if url != ROOT+name or INPUT_PINS.get(name) != pin:
                raise ValueError('C11_FRESH_FULL_FIXTURE_PIN_MISMATCH')
            verified_frozen_input(Path(seed), name, target.absolute())
            print('C11_FRESH_FULL_PRESEED_VERIFIED', name, flush=True)
            return 0
        except (OSError, ValueError):
            print('C11_FRESH_FULL_PRESEED_REFUSED', name, file=sys.stderr)
            return 1
    if url not in REVIEWED or re.fullmatch('[a-f0-9]{64}',pin) is None:
        print('C11_FIXTURE_SOURCE_OR_PIN_UNREVIEWED',file=sys.stderr)
        return 1
    with TemporaryDirectory(prefix='.fixture-transfer-',dir=target.parent) as root:
        tentative=Path(root)/'bytes'
        fresh=False
        for index in range(ATTEMPTS):
            request=(url+'?c11_fetch_nonce='+token_hex(12)) if fresh else url
            args=['curl','--disable','--silent','--location','--max-redirs','5',
                  '--proto','=https','--proto-redir','=https','--connect-timeout','20',
                  '--max-time','180','--output',str(tentative),'--write-out','%{http_code}\n%{url_effective}']
            if fresh:
                args+=['--header','Cache-Control: no-cache']
            reply=run([*args,request],capture_output=True,text=True,check=False)
            code,_,effective=reply.stdout.strip().partition("\n")
            host=urlsplit(effective).hostname if effective else None
            if reply.returncode==0 and code=='200':
                if verified_digest(tentative)!=pin:
                    print('C11_FIXTURE_DIGEST_MISMATCH',file=sys.stderr)
                    return 1
                tentative.replace(target)
                print('C11_FIXTURE_PIN_VERIFIED',target.name,flush=True)
                return 0
            expired=False
            if reply.returncode==0 and code=='618' and host in RELEASE_REDIRECTS and tentative.is_file():
                # 618 is not broadly treated as retryable. Read only enough
                # to match GitHub's signed URL expiry marker, never log body.
                with tentative.open('rb') as body:
                    expired=b'jwt:expired' in body.read(4096).lower()
            transport=reply.returncode in {5,6,7,18,28,35,52,55,56,92}
            transient=(code not in {"401","403","404","618"} and
                       ((reply.returncode==0 and code in TRANSIENT) or transport))
            if index+1>=ATTEMPTS or not (expired or transient):
                status=code if re.fullmatch('[0-9]{3}',code) else 'unknown'
                print('C11_FIXTURE_HTTP_REFUSED',status,'curl_exit',reply.returncode,file=sys.stderr)
                return 1
            fresh=True
            tentative.unlink(missing_ok=True)
            # Start from the same permanent reviewed URL. Never persist or
            # refresh a signed CDN redirect itself; the nonce is cache-only.
            if transient:
                sleep(index+1)
    return 1


if __name__=='__main__':
    if len(sys.argv)!=4:
        raise SystemExit(64)
    raise SystemExit(fetch(sys.argv[1],sys.argv[2],Path(sys.argv[3])))
