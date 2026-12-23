"""Fixed installed-owner pre-stop checkpoint; never stops or starts a worker."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import time

from .a1_owner_enrollment_plan import _read_fixed_owner_record, _canonical
from .a1_owner_public_signature import pinned_keys, check_signature, verify_role_signature
from .a1_owner_daemon_inventory import installed_snapshot, check_scope, _path_components

DENIED='PAPER_OWNER_SELECTED_PREBOOT_REFUSED'
DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-PREBOOT/V1\x00'
HEX=re.compile(r'[a-f0-9]{64}')


def require(ok):
    if not ok:
        raise PermissionError(DENIED)


def _document(directory, epoch):
    trust=_read_fixed_owner_record(directory,'verified-standing-public-trust.json')
    expected=_read_fixed_owner_record(directory,'approved-selected-preboot-pin.json')
    envelope=_read_fixed_owner_record(directory,'verified-selected-preboot.json',limit=16384)
    require(set(expected)=={'schema','epoch','trust_pin','boot_plan_sha'}
            and expected['schema']=='C11_OWNER_SELECTED_PREBOOT_APPROVAL_V1' and expected['epoch']==epoch
            and set(envelope)=={'body','release_sig','owner_sig'}
            and type(envelope['body']) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',envelope['body']))
    body=bytes.fromhex(envelope['body'])
    require(sha256(body).hexdigest()==expected['boot_plan_sha'])
    release,owner=pinned_keys(trust,expected['trust_pin'],_canonical)
    check_signature(release,envelope['release_sig'],DOMAIN+body)
    check_signature(owner,envelope['owner_sig'],DOMAIN+body)
    row=json.loads(body)
    fields={'schema','epoch','incumbent_cid','incumbent_image','incumbent_profile','incumbent_source',
            'candidate_image','candidate_bootproof','candidate_role','rollback_image','rollback_bootproof',
            'rollback_role','rollback_baseline','control','state','writer','ledger','journal','until_ms',
            'candidate_cid','selected_daemon','state_volume','daemon_identities','census_sha','incumbent_source_receipt','network_id'}
    require(type(row) is dict and set(row)==fields and _canonical(row)==body
            and row['schema']=='C11_OWNER_SELECTED_PREBOOT_V1' and row['epoch']==epoch
            and type(row['until_ms']) is int and 0<row['until_ms']-time.time_ns()//1_000_000<=600000
            and all(type(row[k]) is str and HEX.fullmatch(row[k]) for k in
                    fields-{'schema','epoch','until_ms','control','state','writer','ledger','journal','incumbent_source',
                            'selected_daemon','state_volume','daemon_identities'})
            and type(row['incumbent_source']) is str and re.fullmatch(r'[a-f0-9]{40}',row['incumbent_source'])
            and all(type(row[k]) is list and len(row[k])==2 and all(type(n) is int and n>0 for n in row[k])
                    for k in ('control','state','writer','ledger','journal')))
    incumbent=_read_fixed_owner_record(directory,'verified-installed-incumbent-source.json')
    require(type(incumbent) is dict and set(incumbent)=={'schema','epoch','cid','image','source','profile','state','writer',
                                                        'ledger','journal','native_outcome_sha'}
            and incumbent['schema']=='C11_OWNER_VERIFIED_INSTALLED_SOURCE_V1'
            and incumbent['epoch']==epoch and incumbent['cid']==row['incumbent_cid']
            and incumbent['image']==row['incumbent_image'] and incumbent['source']==row['incumbent_source']
            and incumbent['profile']==row['incumbent_profile']
            and all(incumbent[k]==row[k] for k in ('state','writer','ledger','journal'))
            and type(incumbent['native_outcome_sha']) is str and HEX.fullmatch(incumbent['native_outcome_sha'])
            and sha256(_canonical(incumbent)).hexdigest()==row['incumbent_source_receipt'])
    for use in ('candidate','rollback'):
        role_envelope=_read_fixed_owner_record(directory,'verified-selected-'+use+'-role.json')
        role_bytes=verify_role_signature(role_envelope,release,owner)
        role=json.loads(role_bytes)
        require(type(role) is dict and set(role)=={'schema','epoch','role','install_sha','reservation_sha','runtime','catalog',
                                                   'scope_digest','old_image','state','ledger','journal','writer','control'}
                and _canonical(role)==role_bytes and sha256(role_bytes).hexdigest()==row[use+'_role']
                and role['schema']=='C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1' and role['epoch']==epoch
                and role['role']==use and role['old_image']==row['incumbent_image']
                and all(role[k]==row[k] for k in ('control','state','writer','ledger','journal')))
        proof=_read_fixed_owner_record(directory,'verified-selected-'+use+'-bootproof.json')
        require(type(proof) is dict and set(proof)=={'schema','epoch','role','image','source','runtime','offline_native_ack',
                                                   'unconfirmed_intents','rollback_baseline'}
                and proof['schema']=='C11_OWNER_SELECTED_OFFLINE_NATIVE_BOOTPROOF_V1'
                and proof['epoch']==epoch and proof['role']==use and proof['image']==row[use+'_image']
                and proof['runtime']==role['runtime'] and proof['offline_native_ack'] is True
                and type(proof['unconfirmed_intents']) is int and proof['unconfirmed_intents']==0
                and sha256(_canonical(proof)).hexdigest()==row[use+'_bootproof']
                and (use!='rollback' or (proof['source']==row['incumbent_source']
                                         and proof['rollback_baseline']==row['rollback_baseline'])))
    return row


def verify_running_preboot(epoch):
    require(os.geteuid()==0 and type(epoch) is str and re.fullmatch(r'[a-f0-9]{32}',epoch))
    from contextlib import ExitStack
    from .a1_fresh_install_bridge import EPOCHS
    from .a1_rollback_baseline import OLD_IMAGE,OLD_SOURCE
    from .a1_supervisor_runtime import (INSTALL_PATH,DIR_FLAGS,_read_installed,_call,_listing,
                                        _capture_operational_peer,_unique_writer_pid)
    with ExitStack() as scopes:
        def opened(p,parent=None):
            fd=os.open(p,DIR_FLAGS,dir_fd=parent)
            scopes.callback(os.close,fd)
            return fd
        install_root=opened(INSTALL_PATH)
        owner_root=opened('operational-owner-reviews',install_root)
        review=opened(epoch,owner_root)
        row=_document(review,epoch)
        install=_read_installed()
        require(install.worker_image=='sha256:'+row['incumbent_image']
                and (install.worker_image!=OLD_IMAGE or row['incumbent_source']==OLD_SOURCE)
                and install.profile_sha256==row['incumbent_profile']
                and sha256(install.profile_json).hexdigest()==install.profile_sha256
                and json.loads(install.profile_json)['paper_only'] is True)
        selected=row['incumbent_cid']
        d=_listing(_call(('inspect','--type','container',selected)),DENIED)
        require(d['Id']==selected and d['Image']==install.worker_image and d['State']['Running'] is True
                and type(d['State']['Pid']) is int and d['State']['Pid']>1
                and d['HostConfig']['RestartPolicy']['Name']=='no' and d['Config']['User']=='1000:2000')
        pid=d['State']['Pid']
        proc_fd=os.pidfd_open(pid)
        scopes.callback(os.close,proc_fd)
        first=_capture_operational_peer(selected,pid,proc_fd)
        def ident(s):return [s.st_dev,s.st_ino]
        location=EPOCHS/epoch
        for key,path in (('control',location/'control'),('state',location/'state'),
                         ('writer',location/'state'/'c11-paper.writer.lock'),('ledger',location/'state'/'trades.c11.paper.sqlite'),
                         ('journal',location/'state'/'intents.sqlite')):
            record=path.lstat()
            require(ident(record)==row[key] and not stat.S_ISLNK(record.st_mode))
        require(list(first['ledger'])==row['ledger'] and list(first['writer'])==row['writer'])
        require(ident((Path('/proc')/str(pid)/'root/c11-paper').stat())==row['state']
                and ident((Path('/proc')/str(pid)/'root/run/c11-paper-supervisor').stat())==row['control'])
        _unique_writer_pid(Path('/proc/locks').read_text(),(location/'state'/'c11-paper.writer.lock').lstat(),pid)
        ids=row['daemon_identities']
        require(type(ids) is dict and all(type(k) is str and re.fullmatch(r'[1-9][0-9]{0,9}',k)
                                          and type(v) is list for k,v in ids.items()))
        pins={int(k):tuple(v) for k,v in ids.items()}
        roots={known:Path('/proc')/str(known)/'root' for known in pins}
        daemon=row['selected_daemon']
        require(type(daemon) is int and daemon in pins)
        observed=installed_snapshot(pins)
        require(sha256(_canonical(observed)).hexdigest()==row['census_sha'])
        parents=_path_components(roots[daemon],str(location/'state'))
        protected=frozenset(tuple(row[k]) for k in ('state','writer','ledger','journal'))
        require(len(protected)==4 and parents[-1]==tuple(row['state']))
        check_scope(observed,namespace_roots=roots,state_ancestor_chain=parents,protected=protected,
                    scoped_daemon=daemon,scoped_volume=row['state_volume'],
                    predecessor=selected,successor=row['candidate_cid'],predecessor_running=True)
        from .a1_oci_scope import verify_created_envelope,verify_selected_named_network,verify_selected_mount_declaration
        from .a1_fresh_install_bridge import outbound_disabled_network
        outbound_disabled_network()
        net=_listing(_call(('network','inspect',install.public_network)),DENIED)
        verify_selected_named_network(d,net,installed_name=install.public_network,
                                      expected_id=row['network_id'],running=True)
        candidate=_listing(_call(('inspect','--type','container',row['candidate_cid'])),DENIED)
        verify_created_envelope(candidate,installed_image='sha256:'+row['candidate_image'],
                                public_network=install.public_network,
                                installed_environment_sha256=install.environment_sha256)
        verify_selected_named_network(candidate,net,installed_name=install.public_network,
                                      expected_id=row['network_id'],running=False)
        verify_selected_mount_declaration(candidate,state_volume=row['state_volume'],publisher_volume=install.publisher_volume)
        require(candidate['Id']==row['candidate_cid'] and candidate['Image']=='sha256:'+row['candidate_image']
                and candidate['State']['Status']=='created' and candidate['State']['Pid']==0
                and candidate['State']['Running'] is False and candidate['Config']['User']=='1000:2000'
                and candidate['HostConfig']['RestartPolicy']['Name']=='no'
                and candidate['HostConfig']['ReadonlyRootfs'] is True)
        for key in ('candidate_image','rollback_image'):
            image='sha256:'+row[key]
            result=_call(('image','inspect','--format','{{.Id}} {{.Os}} {{.Architecture}}',image))
            require(result.decode('ascii').strip()==image+' linux arm64')
        require(_document(review,epoch)==row and _read_installed()==install
                and _capture_operational_peer(selected,pid,proc_fd)==first
                and installed_snapshot(pins)==observed)
        return dict(status='PAPER_OWNER_SELECTED_PREBOOT_VERIFIED_ONLY',activation_authorized=False)
