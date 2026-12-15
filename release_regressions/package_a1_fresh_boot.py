"""Make the standalone host entrypoint artifact; does not install or sign it."""
from argparse import ArgumentParser
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
MODULES = {
    **{f'{n}.py': f'release_regressions/{n}.py' for n in (
        'a1_fresh_boot', 'a1_fresh_supervise', 'fresh_policy_boot', 'independent_release_review',
        'host_release_readiness', 'launcher_policy_relay')},
    **{f'{n}.py': f'hosted_worker/source/c11_owned_modules/{n}.py' for n in (
        'binding', 'fresh_epoch_receipt', 'standing_release_receipt')},
    'exact_symbol.py': 'hosted_worker/source/c11_worker/exact_symbol.py',
}


def build(destination, supervisor=False):
    with ZipFile(destination, 'x') as artifact:
        entry = 'a1_fresh_supervise' if supervisor else 'a1_fresh_boot'
        artifact.writestr(ZipInfo('__main__.py'), f'from {entry} import main\nraise SystemExit(main())\n')
        for module, source in sorted(MODULES.items()):
            artifact.writestr(ZipInfo(module), (ROOT/source).read_bytes())


if __name__ == '__main__':
    p = ArgumentParser()
    p.add_argument('destination', type=Path)
    p.add_argument('--supervisor', action='store_true')
    args=p.parse_args()
    build(args.destination,args.supervisor)
