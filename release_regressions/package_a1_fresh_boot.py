"""Make the standalone host entrypoint artifact; does not install or sign it."""
from argparse import ArgumentParser
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
MODULES = {
    **{f'{n}.py': f'release_regressions/{n}.py' for n in (
        'a1_fresh_boot', 'a1_fresh_supervise', 'a1_fresh_registry', 'fresh_policy_boot', 'independent_release_review',
        'host_release_readiness', 'launcher_policy_relay')},
    **{f'{n}.py': f'hosted_worker/source/c11_owned_modules/{n}.py' for n in (
        'binding', 'fresh_epoch_receipt', 'standing_release_receipt')},
    'exact_symbol.py': 'hosted_worker/source/c11_worker/exact_symbol.py',
}
SUPERVISOR_MODULES={name:name for name in (
    'runtime_support/__init__.py', 'runtime_support/paper/__init__.py',
    'runtime_support/paper/a1_supervisor_runtime.py',
    'runtime_support/paper/a1_supervisor_permit.py', 'runtime_support/paper/a1_supervisor_successor.py',
    'runtime_support/paper/a1_supervisor_overlay.py',
    'runtime_support/paper/a1_oci_scope.py', 'runtime_support/paper/oi20_publication_gate.py',
    'runtime_support/paper/a1_fresh_install_bridge.py', 'runtime_support/paper/a1_relay_socket_boot.py',
    'runtime_support/paper/a1_owner_enrollment_plan.py', 'runtime_support/paper/a1_owner_backup_exchange.py',
    'runtime_support/paper/a1_external_recovery_receiver.py',
    'runtime_support/paper/a1_independent_restore_review.py', 'runtime_support/paper/a1_owner_selected_preboot.py',
    'runtime_support/paper/a1_owner_public_signature.py', 'runtime_support/paper/a1_rollback_baseline.py',
    'runtime_support/paper/a1_owner_daemon_inventory.py', 'runtime_support/paper/a1_owner_selected_capsule.py',
    'runtime_support/paper/a1_same_epoch_transition.py',
    'runtime_support/paper/a1_ordinary_release_selection.py',
    'runtime_support/paper/a1_ordinary_owner_install.py',
    'runtime_support/paper/a1_ordinary_owner_enroll.py',
    'runtime_support/paper/a1_ordinary_external_restore.py',
    'runtime_support/paper/a1_ordinary_docker_access.py',
    'runtime_support/paper/a1_ordinary_owner_migration.py',
)}


def build(destination, supervisor=False):
    with ZipFile(destination, 'x') as artifact:
        entry = 'a1_fresh_supervise' if supervisor else 'a1_fresh_boot'
        wrapper = f'from {entry} import main\nraise SystemExit(main())\n'
        if supervisor:
            wrapper = ('import sys\n'
                       'if sys.argv[1:2] == ["--native-supervisor-start"]:\n'
                       '    from runtime_support.paper.a1_supervisor_runtime import main\n'
                       '    from runtime_support.paper.a1_ordinary_release_selection import guarded_entry\n'
                       '    raise SystemExit(guarded_entry(main, sys.argv[2:], refusal="PAPER_SUPERVISOR_REFUSED"))\n'
                       'if sys.argv[1:2] == ["--prepare-native-epoch"]:\n'
                       '    from runtime_support.paper.a1_fresh_install_bridge import main\n'
                       '    from runtime_support.paper.a1_ordinary_release_selection import guarded_entry\n'
                       '    raise SystemExit(guarded_entry(main, sys.argv[2:], refusal="C11_A1_INSTALL_BRIDGE_REFUSED"))\n'
                       'if sys.argv[1:2] == ["--enroll-ordinary-owner-entry"]:\n'
                       '    from runtime_support.paper.a1_ordinary_owner_enroll import main\n'
                       '    raise SystemExit(main(sys.argv[2:]))\n'
                       'if sys.argv[1:2] == ["--upgrade-ordinary-owner-entry"]:\n'
                       '    from runtime_support.paper.a1_ordinary_owner_migration import main\n'
                       '    raise SystemExit(main(sys.argv[2:]))\n'
                       'if sys.argv[1:2] == ["--archive-ordinary-retired"]:\n'
                       '    from runtime_support.paper.a1_ordinary_owner_install import archive_main\n'
                       '    raise SystemExit(archive_main(sys.argv[2:]))\n'
                       'if sys.argv[1:2] == ["--install-ordinary-release"]:\n'
                       '    from runtime_support.paper.a1_ordinary_owner_install import main\n'
                       '    raise SystemExit(main(sys.argv[2:]))\n'
                       'if sys.argv[1:2] == ["--bind-public-broker"]:\n'
                       '    from runtime_support.paper.a1_relay_socket_boot import main\n'
                       '    raise SystemExit(main(sys.argv[2:]))\n'
                       'if sys.argv[1:2] == ["--registry-tool"]:\n'
                       '    del sys.argv[1]\n'
                       '    from a1_fresh_registry import main\n'
                       '    raise SystemExit(main())\n') + wrapper
        artifact.writestr(ZipInfo('__main__.py'), wrapper)

        for module, source in sorted((MODULES | (SUPERVISOR_MODULES if supervisor else {})).items()):
            artifact.writestr(ZipInfo(module), (ROOT/source).read_bytes())


if __name__ == '__main__':
    p = ArgumentParser()
    p.add_argument('destination', type=Path)
    p.add_argument('--supervisor', action='store_true')
    args=p.parse_args()
    build(args.destination,args.supervisor)
