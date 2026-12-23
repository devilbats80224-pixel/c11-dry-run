"""Deterministically assemble the protected incumbent plus exact startup leaves.

This is source preparation, not an OCI attestation, install, or launch.
The verified rollback baseline must still check the final packaged objects.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from .a1_rollback_baseline import OLD_SOURCE, OLD_TREE, CHANGEABLE, require

SOURCE_ROOT='hosted_worker/source/'
PROJECTION_ROOT='native_ccxt_projection/'


def build(checkout, candidate, out, *, original=False):
    require(not out.exists())
    def git(*args):
        return subprocess.check_output(['git','-C',str(checkout),*args],stderr=subprocess.DEVNULL)
    require(git('rev-parse',OLD_SOURCE+'^{tree}').decode().strip()==OLD_TREE)
    exact=git('rev-parse','--verify',candidate+'^{commit}').decode().strip()
    def records(revision):
        raw=git('ls-tree','-rz',revision,'--',SOURCE_ROOT,PROJECTION_ROOT)
        result={}
        for entry in raw.decode().split('\0')[:-1]:
            head,name=entry.split('\t',1)
            mode,kind,_=head.split()
            if name.endswith('.py'):
                require(mode in ('100644','100755') and kind=='blob' and
                        all(piece not in ('','.','..') for piece in name.split('/')))
                result[name]=git('show',revision+':'+name)
        return result
    old=records(OLD_SOURCE)
    selected=records(exact)
    paths={SOURCE_ROOT+path.removeprefix('/opt/') for path in CHANGEABLE}
    require(len(old)==231 and paths<=selected.keys() and all(path.endswith('.py') for path in paths))
    result=old if original else old|{p:selected[p] for p in paths}
    require({p for p in old.keys()|result.keys() if old.get(p)!=result.get(p)}==(set() if original else paths))
    out.mkdir(mode=0o700,parents=False)
    for path,raw in sorted(result.items()):
        target=out/path
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as stream:
            stream.write(raw)
    manifest=dict(schema='C11_PROTECTED_OLD_PAPER_ROLLBACK_SOURCE_V1',source=OLD_SOURCE,source_tree=OLD_TREE,
                  selected=exact,activation_authorized=False,
                  strategy_and_config_from_old=True,old_executable_count=len(old),
                  files={p:sha256(blob).hexdigest() for p,blob in sorted(result.items())})
    with (out/'rollback-source.json').open('x') as stream:
        json.dump(manifest,stream,sort_keys=True,separators=(',',':'))
        stream.write('\n')
    return manifest


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('checkout',type=Path)
    parser.add_argument('candidate')
    parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    report=build(args.checkout,args.candidate,args.destination)
    print(json.dumps({k:v for k,v in report.items() if k!='files'},sort_keys=True))


if __name__=='__main__':
    main()
