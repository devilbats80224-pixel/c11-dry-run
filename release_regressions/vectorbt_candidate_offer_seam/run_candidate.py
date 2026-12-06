"""Run the installed-candidate offer arm against the verified VectorBT archive."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import resource
import shutil
import signal
import sys
import time

# -I deliberately excludes the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from offer_adapter import WINDOW, build_variant, digest, install_once, parse, require, verified

SITE = Path('/opt/c11-frozen')
PACKET = Path('/opt/c11-candidate')
SRC = SITE / 'research/c11_observed_partial_fee_native_0510Z_v1'
ADAPTER = SRC.parent / 'c11_packed_source_0225Z_v1'
ARCHIVE_LIMIT_KIB = {"OCT": 2304 * 1024, "NOV": 840 * 1024}
OUTPUT_KEYS = ('FIELDS.json', 'FILLS.json', 'SLOTS.json', 'TRACE.npy',
               'SOURCE_GATE.json', 'SUPPLEMENTS.json', 'PARTIAL_AUDIT.json')


def load_offers(window, package, manifest, scope, raw_pins, packet=PACKET):
    offers = verified((packet / 'manifest.json').read_bytes(), (packet / 'events.jsonl').read_bytes(),
                      package_pin=package, manifest_pin=manifest, scope_pin=scope,
                      input_pins=parse(raw_pins))
    require(window == offers.window, 'WRONG_PACKET_WINDOW')
    return offers


def working(args):
    require(sys.platform.startswith('linux') and sys.version_info[:2] == (3, 12)
            and os.environ.get('C11_FROZEN_ISOLATED_CI') == '1', 'REQUIRES_ISOLATED_LINUX_CI')
    out = Path('/out/result')
    require(not out.exists() and not out.is_symlink(), 'EXISTING_OUTPUT')
    offers = load_offers(args.window, args.package_sha, args.manifest_sha, args.scope_sha, args.input_pins)
    original = SRC / 'run.py'
    code = build_variant(original.read_bytes(), str(original), window=args.window)
    old = SRC / f'{args.window}_{args.mode}_DIRECT_RECEIPT.json'
    parity = parse(old.read_bytes())['parity']
    require(bool(parity) and all(v is True for v in parity.values()), 'DIRECT_CONTROL_PROOF')
    out.mkdir(mode=0o700)
    scratch = out / 'tmp'
    scratch.mkdir()
    shutil.copyfile(old, out / old.name)

    def locked(event, args):
        paths = ()
        if event == 'open' and (args[2] or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            paths = args[:1]
        if event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.utime', 'os.truncate'):
            paths = args[:1]
        if event in ('os.symlink', 'os.link', 'os.rename', 'os.replace'):
            paths = args[:2]
        if event in ('subprocess.Popen', 'os.exec', 'os.system', 'socket.connect'):
            raise PermissionError('C11_CANDIDATE_EXTERNAL_IO')
        for f in paths:
            if isinstance(f, (str, bytes, os.PathLike)):
                actual = Path(os.fsdecode(f)).resolve()
                if actual != Path('/dev/null') and not actual.is_relative_to(out):
                    raise PermissionError('C11_CANDIDATE_OUTPUT_GUARD')

    sys.dont_write_bytecode = True
    os.environ.update({k: str(scratch) for k in ('TMPDIR', 'NUMBA_CACHE_DIR', 'XDG_CACHE_HOME', 'MPLCONFIGDIR')})
    os.environ.update({k: '1' for k in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'NUMBA_NUM_THREADS')})
    sys.addaudithook(locked)
    t0 = time.monotonic()

    def guard(*_):
        if time.monotonic()-t0 > 240 or resource.getrusage(resource.RUSAGE_SELF).ru_maxrss > ARCHIVE_LIMIT_KIB[args.window]:
            raise RuntimeError('C11_CANDIDATE_RESOURCE_BOUND')

    signal.signal(signal.SIGALRM, guard)
    signal.setitimer(signal.ITIMER_REAL, .4, .4)
    try:
        os.chdir(ADAPTER)
        sys.path[:0] = [str(ADAPTER), str(SRC)]
        import adapter_c11
        import vectorbt

        require(vectorbt.__version__ == '1.2.0', 'VECTORBT_VERSION')
        print('C11_VECTORBT_CANDIDATE_START', args.window, args.mode, args.package_sha, flush=True)
        install_once(code, adapter_c11.load, offers, output=out, mode=args.mode)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)

    name = f'{args.window}_{args.mode}_HALF_EARLY_HALF_BOOK_CAP'
    ref, got = SRC / name, out / name
    keys = ('closed', 'realized', 'net', 'dd')
    rows = [{k: parse((p / 'DONE.json').read_bytes())[k] for k in keys} for p in (ref, got)]
    hashes = {key: {label: digest((path / key).read_bytes()) for label, path in (('original', ref), ('candidate', got))}
              for key in OUTPUT_KEYS}
    result = dict(scope='CONTINUOUS_VECTORBT_CANDIDATE_OFFERS_NOT_DRY_RUN', window=args.window, mode=args.mode,
                  start_stop=WINDOW[args.window], daily_reset=False, package_sha256=args.package_sha,
                  candidate_manifest_sha256=offers.manifest_pin, original=rows[0], candidate=rows[1],
                  differential_before_review={k: rows[1][k]-rows[0][k] for k in keys},
                  output_sha256=hashes, elapsed_s=round(time.monotonic()-t0, 3))
    (out / 'comparison.json').write_text(json.dumps(result, sort_keys=True, allow_nan=False)+'\n')
    print(json.dumps(result, sort_keys=True, allow_nan=False), flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('window', choices=tuple(WINDOW))
    cli.add_argument('mode', choices=('IDEAL', 'STRESS'))
    for option in ('package-sha', 'manifest-sha', 'scope-sha', 'input-pins'):
        cli.add_argument('--'+option, required=True)
    working(cli.parse_args())
