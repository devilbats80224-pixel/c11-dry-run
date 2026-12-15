"""Review a paper-only Docker handoff without minting a per-release Mac ticket.

This module has no CLI and no Docker start, signing, or state-writing capability.
Only the trusted host caller supplies the original scope, the approved paper
authorization, and actual independent verification results.
"""
from copy import deepcopy

from host_release_readiness import plan_paper_launch, require


def verified_handoff(ci, backup, current, rollback, offline, *, read_scope, authorizes):
    """Bind an inspected image to offline startup and same-account handoff."""
    ci, backup, current, offline = map(deepcopy, (ci, backup, current, offline))
    plan = plan_paper_launch(ci, backup, current, rollback)
    require(ci.get('attestation') == 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED',
            'C11_DOCKER_HANDOFF_PROVENANCE_REQUIRED')
    require(all(doc.get('state') == 'EXACT_READONLY_RESTORE' for doc in (backup, current)),
            'C11_DOCKER_HANDOFF_RESTORE_REQUIRED')
    observed = deepcopy(read_scope())
    require(type(observed) is dict and bool(observed) and type(offline) is dict
            and offline.get('state') == 'NATIVE_OFFLINE_STARTUP_VERIFIED'
            and offline.get('dry_run') is True and offline.get('image') == plan['image']
            and offline.get('scope') == observed,
            'C11_DOCKER_HANDOFF_OFFLINE_PAPER_BINDING')
    request = dict(merged=plan['merged'], image=plan['image'], scope=observed,
                   ledger=current['ledger_binding'], dry_run=True)
    require(authorizes(deepcopy(request)) is True,
            'C11_DOCKER_HANDOFF_OWNER_AUTHORITY_REQUIRED')
    require(read_scope() == observed, 'C11_DOCKER_HANDOFF_SCOPE_CHANGED')
    return dict(plan, state='PAPER_DOCKER_HANDOFF_PLAN_NOT_STARTED')



def reconcile_shutdown_mark_only(*, before, stopped, before_book, stopped_book, accepted_quotes):
    """Validate one final stopped book, without changing either book or granting launch.

    Caller holds the host cutover lock, proves zero writers and independently
    restores the stopped snapshot. The quote attestation must come from original
    market observations scoped to each retained trade (not from the changed
    max_rate itself). Both SQLite readers expose the backed-up native contents.
    """
    from decimal import Decimal, InvalidOperation
    from hashlib import sha256
    import re
    import sqlite3
    from host_release_readiness import compare_paper_snapshot

    compare_paper_snapshot(before, before)
    compare_paper_snapshot(stopped, stopped)
    reason = 'C11_STOPPED_BOOK_NON_MARK_CHANGE'
    hashes = 'restored_full_logical_hashes'
    names = ('trades.c11.paper.sqlite', 'intents.sqlite')
    require(all(before[k] == stopped[k] for k in
                ('ledger_binding', 'open', 'held_position_fingerprint'))
            and before[hashes][names[1]] == stopped[hashes][names[1]], reason)
    held = before.get('held_risk')
    require(type(held) is list and held == stopped.get('held_risk')
            and len(held) == before['open'], 'C11_STOPPED_NATIVE_RISK_CHANGED')
    held_ids = []
    for r in held:
        require(type(r) is list and len(r) == 4
                and all(type(k) is int and k > 0 for k in r[:3])
                and type(r[3]) is str and re.fullmatch('[a-f0-9]{64}',r[3]),
                'C11_STOPPED_NATIVE_RISK_CHANGED')
        held_ids.append(r[0])
    require(len(held_ids) == len(set(held_ids)), 'C11_STOPPED_NATIVE_RISK_CHANGED')
    require(type(accepted_quotes) is dict, 'C11_STOPPED_MARK_UNATTESTED')

    def digest(book):
        h = sha256()
        for row in book.iterdump():
            h.update(row.encode() + b'\n')
        return h.hexdigest()

    def schema(book):
        return list(book.execute('SELECT type,name,sql FROM sqlite_schema ORDER BY 1,2'))

    def sql_ident(name):
        return '"' + name.replace('"','""') + '"'

    def val(x):
        try:
            d = Decimal(str(x))
        except (InvalidOperation, ValueError):
            return None
        return d if d.is_finite() and d > 0 else None

    try:
        require(digest(before_book) == before[hashes][names[0]] and
                digest(stopped_book) == stopped[hashes][names[0]],
                'C11_STOPPED_BOOK_RECEIPT_MISMATCH')
        structure = schema(before_book)
        require(structure == schema(stopped_book), reason)
        changes = []
        seen_open = []
        for kind,name,_ in structure:
            if kind != 'table':
                continue
            qualified = sql_ident(name)
            left = before_book.execute('SELECT * FROM ' + qualified + ' ORDER BY rowid')
            right = stopped_book.execute('SELECT * FROM ' + qualified + ' ORDER BY rowid')
            if name == 'trades':
                columns = tuple(d[0] for d in left.description)
                require({'id','pair','is_open','max_rate'} <= set(columns), reason)
                idx, pair, open_, mark = (columns.index(k) for k in ('id','pair','is_open','max_rate'))
            try:
                for old, new in zip(left,right,strict=True):
                    if name == 'trades' and old[open_] == 1:
                        seen_open.append(old[idx])
                    if old == new:
                        continue
                    require(name == 'trades' and old[open_] == 1 and old[idx] in held_ids
                            and old[:mark]+old[mark+1:] == new[:mark]+new[mark+1:], reason)
                    a,b = val(old[mark]),val(new[mark])
                    offers = accepted_quotes.get((old[idx],old[pair]), ())
                    require(type(offers) in (list,tuple) and a is not None and b is not None
                            and a < b and b in {val(x) for x in offers},
                            'C11_STOPPED_MARK_UNATTESTED')
                    changes.append(old[idx])
            except ValueError as e:
                # zip length mismatch; keep custom ReadinessError intact.
                from host_release_readiness import ReadinessError
                if isinstance(e,ReadinessError):
                    raise
                raise ReadinessError(reason) from e
        require(sorted(seen_open) == sorted(held_ids) and
                digest(before_book) == before[hashes][names[0]] and
                digest(stopped_book) == stopped[hashes][names[0]], reason)
        return tuple(sorted(changes))
    except sqlite3.Error as e:
        from host_release_readiness import ReadinessError
        raise ReadinessError('C11_STOPPED_BOOK_NOT_READABLE') from e


def prepare_seal(ci, backup, current, rollback, offline, *, read_scope, authorizes,
                 verified_runtime, verified_catalog, now_ms, destination_profile=None):
    """Render bytes for a small read-only image layer after holder approval.

    The Docker operator must recheck the same verified image and authenticated
    authority before using any returned bytes. The artifact is not an OS
    authorization or a substitute for isolated final-image verification.
    """
    import hashlib
    import json
    import re
    import secrets

    held_scope = deepcopy(read_scope())
    plan = verified_handoff(ci,backup,current,rollback,offline,
                            read_scope=read_scope,authorizes=authorizes)
    require(type(held_scope) is dict and set(held_scope)=={'runtime_scope','history_quarantine'}
            and type(held_scope['runtime_scope']) is dict and bool(held_scope['runtime_scope'])
            and type(held_scope['history_quarantine']) is list
            and all(type(s) is str and s for s in held_scope['history_quarantine'])
            and len(set(held_scope['history_quarantine']))==len(held_scope['history_quarantine'])
            and held_scope==offline['scope']==read_scope(),
            'C11_DOCKER_HANDOFF_SCOPE_CHANGED')
    require(all(type(v) is str and re.fullmatch('[a-f0-9]{64}',v)
                for v in (verified_runtime,verified_catalog))
            and (verified_runtime,verified_catalog)==(offline.get('candidate_runtime'),offline.get('catalog_digest'))
            and type(now_ms) is int and now_ms>0,
            'C11_DOCKER_HANDOFF_BUILD_OR_CLOCK_MISMATCH')
    def canonical(value):
        return json.dumps(value,allow_nan=False,sort_keys=True,separators=(',',':')).encode('ascii')
    scope_hash=hashlib.sha256(canonical(held_scope)).hexdigest()
    proof=dict(schema='C11_DOCKER_PAPER_HANDOFF_V1',dry_run=True,
               candidate_runtime=verified_runtime,catalog_digest=verified_catalog,
               scope_digest=scope_hash,ledger_digest=current['ledger_binding'],
               nonce=secrets.token_hex(32),expires_ms=now_ms+120_000)
    envelope=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V1',paper_record=proof,
                  history_quarantine=held_scope['history_quarantine'])
    if destination_profile is not None:
        profile=deepcopy(destination_profile)
        reason='C11_DOCKER_HANDOFF_DESTINATION_SCOPE_MISMATCH'
        require(type(profile) is dict and set(profile)=={'publication_mount','generation_floor'},reason)
        mount,floor=profile['publication_mount'],profile['generation_floor']
        require(type(mount) is list and len(mount)==4
                and all(type(n) is int and 0<n<2**64 for n in mount)
                and type(floor) is int and 0<floor<2**53,reason)
        query='ef5fea69e4bea1b579e2857dcf8dcc65f7516edecad0e0310a7b3a2ff377b815'
        binding=hashlib.sha256(canonical(['docker-oi20-v1',query,*mount])).hexdigest()
        require(held_scope['runtime_scope'].get('publication_binding')==binding
                and held_scope['runtime_scope'].get('generation_floor')==floor,reason)
        envelope.update(schema='C11_DOCKER_PAPER_ENVELOPE_V2',destination_profile=profile)
    record=canonical(envelope)
    require(len(record)<=8192 and len(canonical(proof))<=2048,'C11_DOCKER_HANDOFF_SEAL_TOO_BIG')
    return plan,record,hashlib.sha256(record).hexdigest()


def overlay_files(observed_config, verified_config, local_alias, stage_source, envelope, pin):
    """Produce a two-file seal for an already inspected local OCI base."""
    import hashlib
    import json
    import re
    from pin_postmerge_parent import _load_stage_pins

    reason='C11_DOCKER_HANDOFF_SEAL_NOT_VERIFIED'
    require(type(verified_config) is str and re.fullmatch('sha256:[0-9a-f]{64}',verified_config)
            and observed_config==verified_config and type(local_alias) is str
            and re.fullmatch('c11-reviewed-overlay:'+verified_config[7:19]+'-[0-9a-f]{16}',local_alias)
            and type(stage_source) is bytes and 0<len(stage_source)<=8192
            and type(envelope) is bytes and 0<len(envelope)<=8192
            and type(pin) is str and hashlib.sha256(envelope).hexdigest()==pin,reason)
    pins=_load_stage_pins(stage_source.decode('ascii'))
    data=json.loads(envelope)
    require(type(data) is dict and data.get('schema')=='C11_DOCKER_PAPER_ENVELOPE_V1'
            and type(data.get('paper_record')) is dict,reason)
    proof=data['paper_record']
    require(proof.get('dry_run') is True and 'AUTH_SHA' in pins and pins['AUTH_SHA'] is None
            and not {'STANDING_ENTRY_REQUIRED','STANDING_TRUST_SHA','DOCKER_PAPER_HANDOFF_SHA'}&pins.keys()
            and all(type(pins.get(k)) is str and re.fullmatch('[0-9a-f]{64}',pins[k])
                    for k in ('RUNTIME_SHA','CATALOG_SHA'))
            and (pins['RUNTIME_SHA'],pins['CATALOG_SHA'])==
                (proof.get('candidate_runtime'),proof.get('catalog_digest')),reason)
    pins['DOCKER_PAPER_HANDOFF_SHA']=pin
    rendered=''.join(f'{k}={v!r}\n' for k,v in pins.items()).encode('ascii')
    dockerfile=(f'FROM {local_alias}\n'
                'COPY --chown=0:0 --chmod=0444 stage_pin.py /opt/c11_owned_modules/stage_pin.py\n'
                'COPY --chown=0:0 --chmod=0444 docker_paper_handoff.json /opt/c11_owned_modules/docker_paper_handoff.json\n')
    return {'Dockerfile':dockerfile.encode('ascii'),'stage_pin.py':rendered,
            'docker_paper_handoff.json':envelope}


HOST_INPUT_MOUNT = '/run/c11-paper-handoff'


def _detached_mount(volume, forbidden):
    import re
    require(type(volume) is str and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]+', volume)
            and volume not in forbidden, 'C11_DOCKER_HANDOFF_HOST_INPUT_NOT_INDEPENDENT')
    return HOST_INPUT_MOUNT, 'volume', volume, False


def plan_created_paper_container(predecessor, *, verified_predecessor_image, final_image,
                                 host_input_volume=None):
    """Render numeric, paper-only create arguments; never start a container."""
    from decimal import Decimal
    import re
    from check_effective_launch import launch, startup_environment
    reason='C11_DOCKER_HANDOFF_PREDECESSOR_NOT_PINNED'
    try:
        old_image, _, _, mounts=launch(predecessor)
        host=predecessor['HostConfig']
        config=predecessor['Config']
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise ValueError(reason) from exc
    require(old_image==verified_predecessor_image and type(final_image) is str
            and re.fullmatch('sha256:[0-9a-f]{64}',final_image) and final_image!=old_image
            and type(host) is dict and type(config) is dict and config.get('User')=='1000:2000'
            and startup_environment(config.get('Env'))=='pinned',reason)
    old_input=[m for m in mounts if m[0]==HOST_INPUT_MOUNT]
    if old_input:
        require(len(old_input)==1 and old_input[0]==_detached_mount(old_input[0][2], ())
                and host_input_volume is not None, 'C11_DOCKER_HANDOFF_PREDECESSOR_MOUNTS')
    mounts=[m for m in mounts if m[0]!=HOST_INPUT_MOUNT]
    require([(d,t,rw) for d,t,_,rw in mounts]==[
        ('/c11-paper','volume',True),('/oi20-docker-publication','volume',False)]
        and all(re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]+',name) for _,_,name,_ in mounts),
        'C11_DOCKER_HANDOFF_PREDECESSOR_MOUNTS')
    network=host.get('NetworkMode')
    require(type(network) is str and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]+',network)
            and network not in {'host','default','bridge'},'C11_DOCKER_HANDOFF_PREDECESSOR_NETWORK')
    require(host.get('ReadonlyRootfs') is True and host.get('Privileged') is False
            and not host.get('CapAdd') and host.get('CapDrop')==['ALL']
            and host.get('SecurityOpt')==['no-new-privileges']
            and not any(host.get(k) for k in ('Devices','DeviceRequests','DeviceCgroupRules',
                                             'CpuQuota','CpuPeriod','CpusetCpus','OomKillDisable')),
            'C11_DOCKER_HANDOFF_PREDECESSOR_SANDBOX')
    dimensions=('Memory','MemorySwap','NanoCpus','PidsLimit')
    require(all(type(host.get(k)) is int and host[k]>0 for k in dimensions)
            and host['MemorySwap']>=host['Memory'] and host.get('CgroupnsMode')=='private',
            'C11_DOCKER_HANDOFF_PREDECESSOR_SANDBOX')
    tmpfs=host.get('Tmpfs')
    require(type(tmpfs) is dict and set(tmpfs)=={'/tmp'} and type(tmpfs['/tmp']) is str
            and re.fullmatch('[a-zA-Z0-9,=]+',tmpfs['/tmp'])
            and {'rw','nosuid','nodev','noexec'}<=set(tmpfs['/tmp'].split(',')),
            'C11_DOCKER_HANDOFF_PREDECESSOR_SANDBOX')
    args=('docker','create','--pull=never','--read-only','--user=1000:2000',
          '--cap-drop=ALL','--security-opt=no-new-privileges','--restart=no',
          '--cgroupns=private','--network='+network,
          f"--memory={host['Memory']}",f"--memory-swap={host['MemorySwap']}",
          f"--cpus={Decimal(host['NanoCpus']) / Decimal(1000000000):f}",
          f"--pids-limit={host['PidsLimit']}",'--tmpfs=/tmp:'+tmpfs['/tmp'])
    if host_input_volume is not None:
        mounts.append(_detached_mount(host_input_volume, {m[2] for m in mounts+old_input}))
    for dest,_,name,writable in mounts:
        args+=(f'--mount=type=volume,src={name},dst={dest}'+('' if writable else ',readonly'),)
    return args+(final_image,)


def verify_created_paper_container(inspect, *, final_image, original_volume, publication_volume,
                                   existing_public_network, verified_predecessor_hostconfig, host_input_volume=None):
    """Inspect the exact stopped container before authorizing docker start."""
    from check_effective_launch import launch, startup_environment
    reason='C11_DOCKER_HANDOFF_EFFECTIVE_CONFIG_REFUSED'
    require(type(inspect) is dict,reason)
    config, host, state=(inspect.get(k) for k in ('Config','HostConfig','State'))
    require(all(type(x) is dict for x in (config,host,state)),reason)
    try:
        profile=launch(inspect)
    except (ValueError,TypeError,KeyError) as exc:
        raise ValueError(reason) from exc
    # Inherit measured limits from the verified previous runtime, not
    # defaults or the test fixture. Exact equality is deliberate: a new
    # release cannot quietly expand or shrink its established sandbox.
    limit_keys=('Memory','MemorySwap','NanoCpus','PidsLimit',
                'CpuQuota','CpuPeriod','CpusetCpus','CgroupnsMode','Tmpfs')
    previous=verified_predecessor_hostconfig
    require(type(previous) is dict and
            all(type(previous.get(k)) is int and previous[k]>0
                for k in ('Memory','NanoCpus','PidsLimit')) and
            previous.get('CgroupnsMode')=='private' and
            all(x.get('OomKillDisable') is None or x['OomKillDisable'] is False
                for x in (previous,host)) and
            all(type(previous.get(k)) is type(host.get(k)) and previous.get(k)==host.get(k)
                for k in limit_keys) and
            not any(host.get(k) for k in ('Devices','DeviceRequests','DeviceCgroupRules')),
            'C11_DOCKER_HANDOFF_INHERITED_SANDBOX_MISMATCH')
    tmpfs=host.get('Tmpfs')
    require(type(tmpfs) is dict and set(tmpfs)=={'/tmp'} and type(tmpfs['/tmp']) is str
            and {'rw','nosuid','nodev','noexec'}<=set(tmpfs['/tmp'].split(',')),
            'C11_DOCKER_HANDOFF_INHERITED_SANDBOX_MISMATCH')
    expected=[
        ('/c11-paper','volume',original_volume,True),
        ('/oi20-docker-publication','volume',publication_volume,False),
    ]
    if host_input_volume is not None:
        expected.append(_detached_mount(host_input_volume,{original_volume,publication_volume}))
    expected.sort()
    require(profile==(final_image,'python',('-B','/opt/c11_owned_modules/release_stage.py'),expected)
            and state.get('Status')=='created' and state.get('Running') is False
            and config.get('User')=='1000:2000' and config.get('Tty') is False
            and startup_environment(config.get('Env'))=='pinned'
            and host.get('Privileged') is False and host.get('ReadonlyRootfs') is True
            and host.get('NetworkMode')==existing_public_network
            and host.get('CapDrop')==['ALL'] and not host.get('CapAdd')
            and host.get('SecurityOpt')==['no-new-privileges']
            and host.get('RestartPolicy',{}).get('Name')=='no'
            and host.get('PublishAllPorts') is False and not host.get('PortBindings'),reason)
    return 'C11_DOCKER_PRESTART_CONFIG_VERIFIED_NOT_STARTED'


def stage_verified_paper_container(predecessor, *, verified_predecessor_image, final_image,
                                   read_verified_configuration, verified_ledger,
                                   read_verified_ledger, list_writers, create_container,
                                   inspect_container, host_input_volume=None):
    """Stage a stopped candidate through the same boundary for every release.

    Callbacks come from the trusted host operator, not the image. No start,
    stop, signing or ledger writes are performed by this staging transaction.
    """
    import re
    from check_effective_launch import launch

    before = deepcopy(predecessor)
    ledger = deepcopy(verified_ledger)
    require(type(ledger) is dict and ledger.get('state') == 'EXACT_READONLY_RESTORE'
            and ledger.get('source_db_versions_stable') is True
            and type(ledger.get('orders_open')) is int and ledger['orders_open'] == 0
            and type(ledger.get('unconfirmed')) is int and ledger['unconfirmed'] == 0
            and type(ledger.get('ledger_binding')) is str
            and re.fullmatch('[a-f0-9]{64}', ledger['ledger_binding']),
            'C11_DOCKER_STAGE_LEDGER_NOT_VERIFIED')
    argv = plan_created_paper_container(before, verified_predecessor_image=verified_predecessor_image,
                                        final_image=final_image,host_input_volume=host_input_volume)
    _, _, _, mounts = launch(before)
    paper, publication = (mount[2] for mount in mounts if mount[0]!=HOST_INPUT_MOUNT)

    def recheck():
        require(list_writers() == (), 'C11_DOCKER_STAGE_ACTIVE_WRITER')
        require(read_verified_configuration() == before, 'C11_DOCKER_STAGE_CONFIGURATION_CHANGED')
        require(read_verified_ledger() == ledger, 'C11_DOCKER_STAGE_LEDGER_CHANGED')

    recheck()
    cid = create_container(argv)
    require(type(cid) is str and re.fullmatch('[a-f0-9]{64}', cid),
            'C11_DOCKER_STAGE_CONTAINER_ID_NOT_PINNED')
    observed = inspect_container(cid)
    require(type(observed) is dict and observed.get('Id') == cid,
            'C11_DOCKER_STAGE_CONTAINER_ID_CHANGED')
    verify_created_paper_container(observed, final_image=final_image, original_volume=paper,
                                   publication_volume=publication,
                                   existing_public_network=before['HostConfig']['NetworkMode'],
                                   verified_predecessor_hostconfig=before['HostConfig'],host_input_volume=host_input_volume)
    recheck()
    return {'state': 'PAPER_DOCKER_STAGED_NOT_STARTED', 'container': cid, 'image': final_image}


def verify_final_image_proofs(image, scope_digest, canonical_ledger, isolated, incumbent):
    """Compare trusted host readbacks without treating either as authorization.

    The authorized host obtains the two readbacks independently: a native
    decision on a restored disposable ledger, then a readonly check against
    the locked-down incumbent. Both must refer to the unchanged OCI image.
    """
    import re
    require(type(image) is str and re.fullmatch(r'sha256:[a-f0-9]{64}', image)
            and all(type(v) is str and re.fullmatch(r'[a-f0-9]{64}', v)
                    for v in (scope_digest, canonical_ledger)), 'C11_PAPER_FINAL_ID_INVALID')
    isolated, incumbent = deepcopy(isolated), deepcopy(incumbent)
    for observed in (isolated, incumbent):
        require(type(observed) is dict and observed.get('image') == image
                and observed.get('scope_digest') == scope_digest
                and observed.get('dry_run') is True, 'C11_PAPER_FINAL_PROOFS_NOT_SAME_IMAGE_SCOPE')
    other = isolated.get('ledger_binding')
    require(isolated.get('state') == 'NATIVE_ISOLATED_ORIGINAL_DECISION'
            and type(other) is str and re.fullmatch(r'[a-f0-9]{64}', other)
            and other != canonical_ledger and type(isolated.get('decision_count')) is int
            and isolated['decision_count'] > 0, 'C11_PAPER_FINAL_DISPOSABLE_DECISION_REQUIRED')
    require(incumbent.get('state') == 'NATIVE_CANONICAL_READONLY'
            and incumbent.get('ledger_binding') == canonical_ledger
            and all(type(incumbent.get(k)) is int and incumbent[k] == 0
                    for k in ('orders_open', 'unconfirmed')),
            'C11_PAPER_FINAL_CANONICAL_READONLY_REQUIRED')
    return {'state':'PAPER_FINAL_IMAGE_PROOFS_MATCH_NOT_STARTED',
            'image':image,'scope_digest':scope_digest,'ledger_binding':canonical_ledger}


def plan_created_fresh_paper_container(predecessor,*,verified_predecessor_image,final_image,
                                       fresh_volume,host_input_volume,expected,read_fresh_volume):
    """Render stopped fresh Docker plan; never run Docker or modify a volume."""
    import re
    from check_effective_launch import launch
    from independent_release_review import digest
    reason='C11_FRESH_CONTAINER_TARGET_NOT_INDEPENDENT'
    require(type(host_input_volume) is str and bool(host_input_volume),reason)
    _,_,_,mounts=launch(predecessor)
    names={name for _,_,name,_ in mounts}
    require(type(fresh_volume) is str and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]+',fresh_volume)
            and fresh_volume not in names|{host_input_volume},reason)
    scope=expected['scope']
    proof=read_fresh_volume(fresh_volume)
    wanted=dict(state='FRESH_NATIVE_EMPTY_READONLY',name=fresh_volume,
                volume_identity=scope['new_volume_identity'],proof_sha=scope['native_row_zero_proof_sha'],
                trades=0,orders=0,pending=0,held=0)
    require(scope['mode']=='FRESH_PAPER_EPOCH_V1' and scope['dry_run'] is True
            and type(proof) is dict and proof==wanted
            and all(type(proof[k]) is int for k in ('trades','orders','pending','held')),reason)
    old=[m for m in mounts if m[0]=='/c11-paper']
    require(len(old)==1 and old[0][1:] == ('volume',old[0][2],True),reason)
    args=plan_created_paper_container(predecessor,verified_predecessor_image=verified_predecessor_image,
                                       final_image=final_image,host_input_volume=host_input_volume)
    original=f'--mount=type=volume,src={old[0][2]},dst=/c11-paper'
    target=f'--mount=type=volume,src={fresh_volume},dst=/c11-paper'
    require(args.count(original)==1 and digest(read_fresh_volume(fresh_volume))==digest(wanted),reason)
    return args[:2]+('--interactive',)+tuple(target if arg==original else arg for arg in args[2:])


def prepare_fresh_detached_input(signed,*,backup,publication_mount,trust,verify_ticket,now_ms):
    """Render immutable host-input bytes only from verified fresh handoff evidence."""
    from hashlib import sha256
    import json
    import re
    from independent_release_review import digest
    reason='C11_FRESH_HOST_INPUT_NOT_VERIFIED'
    encode=lambda d:json.dumps(d,sort_keys=True,separators=(',',':')).encode('ascii')
    try:
        expected=signed['expected']
        scope=expected['scope']
        raw=bytes.fromhex(signed['ticket'])
        signature=bytes.fromhex(signed['signature'])
        release=bytes.fromhex(trust['release_public_key'])
        ticket=json.loads(raw)
        require(type(signed) is dict and signed['state']=='FRESH_PAPER_SIGNED_NOT_STARTED'
            and signed['enrolled_trust_sha']==digest(trust)
            and trust['schema']=='C11_FRESH_DETACHED_TRUST_V1'
            and type(scope) is dict and scope['mode']=='FRESH_PAPER_EPOCH_V1' and scope['dry_run'] is True
            and ticket['schema']=='C11_PAPER_FRESH_EPOCH_RELEASE_V1' and ticket['operation']=='paper_only_fresh_epoch'
            and ticket['scope_digest']==digest(scope) and ticket['issuer']==sha256(release).hexdigest()
            and ticket['issued_ms']<=now_ms<ticket['expires_ms'] and 8<=len(signature)<=72
            and type(backup) is dict and digest(backup)==scope['old_snapshot_receipt_sha']
            and type(publication_mount) is tuple and len(publication_mount)==4
            and all(type(v) is int and 0<v<2**64 for v in publication_mount)
            and all(type(signed[k]) is str and re.fullmatch('(?:[a-f0-9]{2})+',signed[k])
                    for k in ('ticket','signature')),reason)
        query='ef5fea69e4bea1b579e2857dcf8dcc65f7516edecad0e0310a7b3a2ff377b815'
        binding=sha256(encode(['docker-oi20-v1',query,*publication_mount])).hexdigest()
        require(binding==scope['publication_binding']
                and verify_ticket(raw,signature,release,deepcopy(expected),now_ms) is True,reason)
    except (KeyError,TypeError,AttributeError,UnicodeError) as exc:
        raise ValueError(reason) from exc
    return encode(dict(schema='C11_DOCKER_FRESH_REVIEW_V1',expected=expected,ticket=signed['ticket'],
                       signature=signed['signature'],old_backup_receipt=backup,publication_mount=publication_mount))
