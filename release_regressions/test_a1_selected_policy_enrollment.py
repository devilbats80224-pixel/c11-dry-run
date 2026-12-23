"""Plan-only regressions: no Vault, tokens, network, or host effects."""
import os
import unittest
from a1_selected_policy_enrollment import preflight


class Enrollment(unittest.TestCase):
    def facts(self):
        return dict(
            release_pin='11'*32, policy_pin='22'*32,
            policy_key=dict(type='ed25519', name='c11-a1-selected-policy',
                            exportable=False, allow_plaintext_backup=False,
                            deletion_allowed=False, latest_version=1, min_encryption_version=1),
            principal_capabilities={
                'transit/sign/c11-a1-selected-policy': ['update'],
                'transit/sign/c11-a1-selected-release': ['deny'],
                'transit/keys/c11-a1-selected-policy': ['deny'],
                'transit/export/signing-key/c11-a1-selected-policy': ['deny'],
                'transit/backup/c11-a1-selected-policy': ['deny'],
            })

    def test_only_exact_policy_role_nonactivating(self):
        result = preflight(**self.facts())
        self.assertTrue(result['enrollment_plan_valid'])
        self.assertFalse(result['enrollment_performed'])
        self.assertFalse(result['activation_authorized'])

    def test_rejects_role_reuse_secret_export_and_extra_capabilities(self):
        for edit in (
            lambda d: d.update(policy_pin=d['release_pin']),
            lambda d: d['policy_key'].update(exportable=True),
            lambda d: d['policy_key'].update(allow_plaintext_backup=True),
            lambda d: d['policy_key'].update(deletion_allowed=True),
            lambda d: d['policy_key'].update(latest_version=True),
            lambda d: d['policy_key'].update(name='c11-a1-paper-policy'),
            lambda d: d['principal_capabilities'].update({'transit/sign/+':['update']}),
            lambda d: d['principal_capabilities'].update({'transit/keys/c11-a1-selected-policy':['read']}),
        ):
            d=self.facts()
            edit(d)
            with self.assertRaisesRegex(PermissionError, 'C11_A1_SELECTED_POLICY_PLAN_REFUSED'):
                preflight(**d)

    def test_no_shape_only_or_alias_as_independent_release(self):
        from a1_selected_policy_enrollment import check_independent_release
        for release, policy, signature in (
            (None, bytes.fromhex('22'*32), bytes(64)),
            (bytes.fromhex('22'*32), bytes.fromhex('22'*32), bytes(64)),
            (bytes.fromhex('11'*32), bytes.fromhex('22'*32), b'not-proof'),
        ):
            with self.assertRaisesRegex(PermissionError, 'C11_A1_SELECTED_POLICY_PLAN_REFUSED'):
                check_independent_release(release_pin=release, policy_pin=policy,
                                          wire=b'owned-same-epoch', signature=signature,
                                          approved_sha='0'*64, grant_wire=b'', grant_signature=b'',
                                          expected={}, host_cgroup='', now_ms=1)

    def test_distinct_external_release_proof_required_for_two_rollouts(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ModuleNotFoundError:
            if os.getenv('GITHUB_ACTIONS') == 'true':
                raise
            self.skipTest('real signing dependency is in the existing hosted signer sandbox')
        from a1_selected_policy_enrollment import check_independent_release
        from hashlib import sha256
        from binding import canonical
        import operational_selected_grant as native
        release, policy = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        pins = dict(release_pin=release.public_key().public_bytes_raw(),
                    policy_pin=policy.public_key().public_bytes_raw())
        grant = {key: sha256(key.encode()).hexdigest() for key in native.HASH_FIELDS}
        grant.update({key: [1, i] for i, key in enumerate(native.ID_FIELDS, 1)})
        grant.update(schema=native.SCHEMA, epoch='a'*32, role='candidate', wallet_usdt=1000,
                     dry_run=True, held_count=1, issued_ms=1000, expires_ms=2000,
                     publication=[2,3,4,5], generation_floor=1)
        bound = {'epoch','role','install_sha','reservation_sha','runtime','catalog',
                 'scope_digest','state','ledger','journal','writer','control','old_image'}
        def wire(g):
            return canonical({k:g[k] for k in bound} | {'schema':'C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'})
        def grant_args(g):
            data = canonical(g)
            return dict(grant_wire=data, grant_signature=release.sign(native.DOMAIN+data),
                        expected={k:g[k] for k in ('install_sha','reservation_sha','runtime','catalog','role','scope_digest')},
                        host_cgroup='0::/docker/'+g['cid']+'\n', now_ms=1500)
        def prove(g, data, *, issuer=release, domain=native.ENROLLMENT_DOMAIN):
            return check_independent_release(**pins, wire=data, approved_sha=sha256(data).hexdigest(),
                                             signature=issuer.sign(domain+data), **grant_args(g))
        forward = grant | {'runtime': 'b'*64}
        for g in (grant, forward):
            data = wire(g)
            self.assertTrue(prove(g, data))
            self.assertEqual(native.verify_role(
                data, release.sign(native.ENROLLMENT_DOMAIN+data),
                public_key=pins['release_pin'], policy_key=pins['policy_pin'],
                policy_signature=policy.sign(native.POLICY_ENROLLMENT_DOMAIN+data),
                approved_sha=sha256(data).hexdigest(), grant=g)['runtime'],g['runtime'])
        for g, wrong_wire, signer, domain in (
            (forward, wire(grant), release, native.ENROLLMENT_DOMAIN),
            (grant | {'epoch': 'b'*32}, wire(grant), release, native.ENROLLMENT_DOMAIN),
            (grant | {'role': 'rollback'}, wire(grant), release, native.ENROLLMENT_DOMAIN),
            (grant, wire(grant | {'state': [True, grant['state'][1]]}), release, native.ENROLLMENT_DOMAIN),
            (grant, wire(grant | {'state': [1.0, grant['state'][1]]}), release, native.ENROLLMENT_DOMAIN),
            (grant, wire(grant), policy, native.ENROLLMENT_DOMAIN),
            (grant, wire(grant), release, native.POLICY_ENROLLMENT_DOMAIN),
        ):
            with self.assertRaises(PermissionError):
                prove(g, wrong_wire, issuer=signer, domain=domain)
        data = wire(grant)
        with self.assertRaises(PermissionError):
            check_independent_release(**pins, wire=data, approved_sha='f'*64,
                                      signature=release.sign(native.ENROLLMENT_DOMAIN+data), **grant_args(grant))
        for bad_grant in (grant_args(grant) | {'grant_signature': bytes(64)},
                          grant_args(grant) | {'host_cgroup':'0::/\n'},
                          grant_args(grant | {'state':[True,grant['state'][1]]}),
                          grant_args(grant) | {'now_ms':2000}):
            with self.assertRaises(PermissionError):
                check_independent_release(**pins, wire=data, approved_sha=sha256(data).hexdigest(),
                                          signature=release.sign(native.ENROLLMENT_DOMAIN+data), **bad_grant)

    def test_witness_broker_checks_live_claim_and_no_arbitrary_wire(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ModuleNotFoundError:
            if os.getenv('GITHUB_ACTIONS') == 'true':
                raise
            self.skipTest('real signing dependency is in the existing hosted signer sandbox')
        from dataclasses import replace
        from hashlib import sha256
        from unittest.mock import Mock
        from binding import canonical
        import operational_selected_grant as n
        from a1_selected_policy_witness import SelectedInstanceObservation, SelectedWitnessBroker
        release, policy = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        g = {k:sha256(k.encode()).hexdigest() for k in n.HASH_FIELDS}
        g.update({k:[1,i] for i,k in enumerate(n.ID_FIELDS,1)})
        g.update(schema=n.SCHEMA,epoch='a'*32,role='candidate',wallet_usdt=1000,dry_run=True,
                 held_count=1,issued_ms=1000,expires_ms=20_000,publication=[1,2,3,4],generation_floor=1)
        grant = canonical(g)
        role_fields={'epoch','role','install_sha','reservation_sha','runtime','catalog','scope_digest',
                     'state','ledger','journal','writer','control','old_image'}
        role=canonical({k:g[k] for k in role_fields}|{'schema':'C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'})
        boot=canonical({k:g[k] for k in n.BOOT_FIELDS}|{
            'schema':'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1','grant_sha':sha256(grant).hexdigest()})
        observation=SelectedInstanceObservation('3'*64,1450,'0::/docker/'+g['cid']+'\n',
                                                (2,3),(4,5),(4,6),(4,7),99)
        base=dict(release_pin=release.public_key().public_bytes_raw(),
                  policy_pin=policy.public_key().public_bytes_raw(), grant_wire=grant,
                  grant_signature=release.sign(n.DOMAIN+grant),
                  expected={k:g[k] for k in ('install_sha','reservation_sha','runtime','catalog','role','scope_digest')},
                  role_wire=role, release_role_signature=release.sign(n.ENROLLMENT_DOMAIN+role),
                  policy_role_signature=policy.sign(n.POLICY_ENROLLMENT_DOMAIN+role),
                  role_sha=sha256(role).hexdigest(), boot_wire=boot, boot_signature=policy.sign(n.BOOT_DOMAIN+boot),
                  expected_host=observation.host,expected_daemon=observation.daemon,appraise=lambda _:observation,
                  clock_ms=lambda:1500)
        seen=set()
        def claim(key):
            if key in seen:return False
            seen.add(key)
            return True
        sign = Mock(side_effect=policy.sign)
        broker=lambda **d:SelectedWitnessBroker(**(base | dict(durable_claim=claim,sign_owner_instance=sign) | d))
        b=broker()
        payload, signature=b.issue('f'*64)
        self.assertTrue(payload and signature)
        sign.assert_called_once_with(n.INSTANCE_DOMAIN+payload)
        bad_boot=canonical({k:g[k] for k in n.BOOT_FIELDS}|{
            'schema':'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1','grant_sha':sha256(grant).hexdigest(),
            'state':[True,g['state'][1]]})
        for instance,challenge in (
            (b,'e'*64),
            (broker(boot_wire=bad_boot,boot_signature=policy.sign(n.BOOT_DOMAIN+bad_boot)),'d'*64), (broker(),'e'*64),
            (broker(grant_signature=bytes(64)),'d'*64),
            (broker(boot_signature=bytes(64)),'d'*64),
            (broker(appraise=lambda _:replace(observation,host_pid=True)),'d'*64),
            (broker(appraise=lambda _:replace(observation,daemon=(2,99))),'d'*64),
            (broker(appraise=Mock(side_effect=[observation,replace(observation,start_ticks=100)])),'d'*64),
            (broker(clock_ms=lambda:20_000),'d'*64),
            (broker(),b'caller-controlled'),
        ):
            with self.assertRaises(PermissionError):instance.issue(challenge)
        sign.assert_called_once()
        no_sign = Mock(side_effect=AssertionError('expired or changed observation reached signer'))
        for alias in (replace(observation,pid_namespace=(4.0,5)),
                      replace(observation,daemon=(2.0,3))):
            scoped_claim=Mock(return_value=True)
            app=Mock(side_effect=[observation,observation,alias])
            with self.assertRaises(PermissionError):
                broker(appraise=app,durable_claim=scoped_claim,sign_owner_instance=no_sign).issue('b'*64)
            scoped_claim.assert_called_once()
            self.assertEqual(app.call_count,3)
        delayed_clock=[1500]
        calls=[]
        def delayed(challenge):
            calls.append(challenge)
            if len(calls)==3:
                delayed_clock[0]=20_000
            return observation
        scoped_claim=Mock(return_value=True)
        with self.assertRaises(PermissionError):
            broker(appraise=delayed,durable_claim=scoped_claim,sign_owner_instance=no_sign,
                   clock_ms=lambda:delayed_clock[0]).issue('b'*64)
        scoped_claim.assert_called_once()
        self.assertEqual(len(calls),3)
        no_sign.assert_not_called()
