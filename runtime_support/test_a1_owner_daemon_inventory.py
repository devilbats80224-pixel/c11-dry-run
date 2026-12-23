import tempfile
from pathlib import Path
import unittest

from runtime_support.paper.a1_owner_daemon_inventory import _container_mounts, _volumes, _path_components, check_scope


class Fixture:
    def __init__(self,value):
        self.value=value
        self.paths=[]

    def get(self,path):
        self.paths.append(path)
        return self.value


class DaemonReadProjection(unittest.TestCase):
    def test_container_summary_only_and_duplicate_refused(self):
        value=dict(Id='a'*64,State='running',Config={'Env':['synthetic-private-ignored']},
                   Mounts=[dict(Type='volume',Source='/fixture/source',Destination='/c11-paper',RW=True,Name='named')])
        a=Fixture([value])
        self.assertEqual(_container_mounts(a),{'a'*64:('running',(('volume','/fixture/source','/c11-paper',True,'named'),))})
        self.assertEqual(a.paths,['/containers/json?all=1'])
        with self.assertRaises(PermissionError):
            _container_mounts(Fixture([value,value]))
        with self.assertRaises(PermissionError):
            _container_mounts(Fixture([value|{'Id':'../../invalid'}]))

    def test_volume_explicit_overlay_inputs_preserve_alias_evidence(self):
        item=dict(Name='fixture',Driver='local',Mountpoint='/fixture/volume',
                  Options=dict(type='overlay',device='overlay',o='lowerdir=/fixture/lower,upperdir=/fixture/upper'))
        a=Fixture(dict(Volumes=[item],Warnings=None))
        self.assertEqual(_volumes(a)['fixture'][2][1],('o',item['Options']['o']))
        self.assertEqual(a.paths,['/volumes'])
        for records in (dict(Volumes=[item],Warnings=['partial']),
                        dict(Volumes=[item|dict(Options={'opaque_plugin':'unverified'})])):
            with self.assertRaises(PermissionError):
                _volumes(Fixture(records))


    def test_ancestor_foreign_mount_and_overlay_alias_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            state=root/'parent'/'account';state.mkdir(parents=True)
            other=root/'separate';other.mkdir()
            for name in ('writer','ledger','intent'):
                (state/name).touch()
            def rel(p):return '/'+str(p.relative_to(root))
            state_name=rel(state)
            parents=_path_components(root,state_name)
            protected=frozenset([parents[-1],*[_path_components(root,state_name+'/'+n)[-1] for n in ('writer','ledger','intent')]])
            a,b,c='a'*64,'b'*64,'c'*64
            scoped=('local',state_name,(('device',state_name),('o','bind'),('type','none')))
            exact=('volume',state_name,'/c11-paper',True,'account')
            current={1:{'containers':{a:('exited',(exact,)),b:('created',(exact,))},'volumes':{'account':scoped}},
                     2:{'containers':{},'volumes':{}}}
            params=dict(namespace_roots={1:root,2:root},state_ancestor_chain=parents,
                        protected=protected,scoped_daemon=1,scoped_volume='account',predecessor=a,successor=b)
            self.assertTrue(check_scope(current,**params))
            retained=current|{1:current[1]|{'containers':current[1]['containers']|{c:('exited',(exact,))}}}
            self.assertTrue(check_scope(retained,**(params|{'retired':(c,)})))
            with self.assertRaises(PermissionError):
                check_scope(retained,**params)
            with self.assertRaises(PermissionError):
                check_scope(retained|{1:retained[1]|{'containers':retained[1]['containers']|{c:('running',(exact,))}}},
                            **(params|{'retired':(c,)}))
            stub=root/'empty-volume-stub';stub.mkdir()
            stub_name=rel(stub)
            changed=('volume',stub_name,'/c11-paper',True,'account')
            local=(scoped[0],stub_name,scoped[2])
            dormant={1:{'containers':{a:('exited',(changed,)),b:('created',(changed,))},
                        'volumes':{'account':local},'mount_points':('/',)},
                     2:{'containers':{},'volumes':{},'mount_points':('/',)}}
            self.assertTrue(check_scope(dormant,**params))
            for points in ((),('/',stub_name),('/',stub_name+'/unexpected')):
                with self.assertRaises(PermissionError):
                    check_scope(dormant|{1:dormant[1]|{'mount_points':points}},**params)
            (stub/'foreign-child').touch()
            with self.assertRaises(PermissionError):
                check_scope(dormant,**params)

            for alias in (('bind',rel(state.parent),'/foreign',False,None),
                          ('bind',rel(state/'ledger'),'/foreign',True,None),
                          ('bind',state_name,'/foreign',True,None)):
                with self.assertRaises(PermissionError):
                    check_scope(current|{2:{'containers':{c:('exited',(alias,))},'volumes':{}}},**params)
            overlay=('local',rel(other),(('device','overlay'),('o','lowerdir='+state_name+',upperdir='+rel(other)+
                ',workdir='+rel(other)),('type','overlay')))
            with self.assertRaises(PermissionError):
                check_scope(current|{2:{'containers':{},'volumes':{'shadow':overlay}}},**params)
