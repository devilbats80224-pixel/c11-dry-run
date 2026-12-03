"""Exercise the real entry router with isolated typed grant data, not authority."""
from pathlib import Path
from unittest import mock
import sys
import types

source = Path(__file__).resolve().parent / "source/c11_owned_modules"
if source.exists():
    sys.path.insert(0, str(source))
    sys.path.insert(0, str(source.parent / "c11_worker"))
    sys.modules["stage_pin"] = types.SimpleNamespace(RUNTIME_SHA="a"*64, CATALOG_SHA="b"*64, AUTH_SHA=None)
else:
    sys.path.insert(0, '/opt/c11_owned_modules')
from release_stage import dispatch_entry

seen = []
def legacy():
    seen.append('legacy')
    return 9
def standing(**grant):
    seen.append(grant)
    return 8

with mock.patch('release_stage._standing_entry_inputs', side_effect=FileNotFoundError):
    assert dispatch_entry([], legacy, standing, standing_required=False) == 9
    assert dispatch_entry([], legacy, standing, standing_required=True) == 2
# A corrupt or absent configured record must never use old authorization.
with mock.patch('release_stage._standing_entry_inputs', side_effect=PermissionError):
    assert dispatch_entry([], legacy, standing, standing_required=True) == 2
assert seen == ['legacy']
provisioned = dict(ticket=b'signed-test-envelope', signature=b'12345678',
                   release_public_key=b'a'*32, expected={}, policy_public_key=b'b'*32,
                   inherited_history_quarantine=('fixture',), reply_fd=0, request_fd=1)
with mock.patch('release_stage._standing_entry_inputs', return_value=provisioned):
    assert dispatch_entry([], legacy, standing, standing_required=True) == 8
    assert dispatch_entry(['--replace-policy', '/tmp/fixture'], legacy, standing,
                          standing_required=True) == 2
assert seen == ['legacy', provisioned]
print('C11_STANDING_DEFAULT_ENTRY_ROUTES_WITHOUT_LEGACY_FALLBACK_PASS')
