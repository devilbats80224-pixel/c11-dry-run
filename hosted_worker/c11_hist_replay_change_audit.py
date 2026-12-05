"""Read-only archive case impact inventory. Never treats an audit as CI evidence."""
import ast
from collections import defaultdict, deque
from pathlib import PurePosixPath
import json
import subprocess
import sys

TARGETS = ('nov_sixteen_day_native_primary', 'nov_modeled_nw5_sweep',
           'test_nov_modeled_route_trace', 'test_standing_native_consume')
DYNAMIC = {'__import__', 'exec', 'eval', 'import_module', 'spec_from_file_location',
           'SourceFileLoader', 'run_module', 'run_path'}


def local_graph(sources, entry):
    choices=defaultdict(list)
    for path, raw in sources.items():
        choices[PurePosixPath(path).stem].append((path,raw))
    if len(choices.get(entry,()))!=1:
        raise ValueError('C11_ARCHIVE_AUDIT_NO_UNIQUE_ENTRY')
    visited=set()
    touched=set()
    unresolved=set()
    todo=deque([entry])
    while todo:
        name=todo.popleft()
        if name in visited:
            continue
        visited.add(name)
        if len(choices[name])!=1:
            unresolved.add('ambiguous:'+name)
        for path, raw in choices[name]:
            touched.add(path)
            for node in ast.walk(ast.parse(raw,filename=path)):
                if isinstance(node,ast.Import):
                    deps=[x.name.partition('.')[0] for x in node.names]
                elif isinstance(node,ast.ImportFrom):
                    if node.level:
                        unresolved.add('relative:'+path)
                    deps=[node.module.partition('.')[0]] if node.module else []
                else:
                    deps=[]
                if isinstance(node,ast.Call):
                    fn=node.func
                    call=fn.id if isinstance(fn,ast.Name) else fn.attr if isinstance(fn,ast.Attribute) else ''
                    if call in DYNAMIC:
                        unresolved.add('dynamic:'+path)
                todo.extend(n for n in deps if n in choices and n not in visited)
    return touched, unresolved


def describe(before, after, target):
    old, old_unknown=local_graph(before,target)
    new, new_unknown=local_graph(after,target)
    affected=sorted(p for p in old|new if before.get(p)!=after.get(p))
    return {'changed_direct_or_transitive_sources':affected,
            'reachable_counts':[len(old),len(new)],'unresolved':sorted(old_unknown|new_unknown),
            'authorizes_history_reuse':False,'authorizes_launch':False}


def git(command):
    return subprocess.check_output(['git',*command],timeout=15)


def checkout(revision):
    tree=git(['ls-tree','-r','--name-only','-z',revision,'--','hosted_worker'])
    return {p.decode():git(['show',revision+':'+p.decode()])
            for p in tree.split(b'\x00') if p.endswith(b'.py')}


if __name__=='__main__':
    if len(sys.argv)!=3:
        raise SystemExit(64)
    base,head=(git(['rev-parse','--verify',x+'^{commit}']).decode().strip() for x in sys.argv[1:])
    a,b=checkout(base),checkout(head)
    print(json.dumps(dict(base=base,head=head,case={n:describe(a,b,n) for n in TARGETS}),sort_keys=True))
