#!/usr/bin/env python3
"""GCC 16.2 little-endian GCDA weighted, run-normalized merge.
References: GCC 16.2.0 gcc/gcov-counter.def, gcc/gcov-io.cc,
libgcc/libgcov-merge.c, gcc/lto-cgraph.cc (merge_profile_summaries).
This is an offline approximation, not GCC's native merge algorithm.
"""
import os, re, struct, sys, shutil, subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

REQUIRED_MODS = ('build-openssl','build-libevent','build-zlib','build-xz','build-zstd','build-tcmalloc','build-tor')
MODS = REQUIRED_MODS + ('build-glibc',)
MAGIC = b'adcg*26B' # GCC 16.2, little-endian x86; 4-byte magic + 4-byte version
FUNC, SUMMARY, BASE = 0x01000000, 0xa1000000, 0x01a10000
U32 = (1 << 32)-1
I64 = (1 << 63)-1
ADD = {0,1,2,5}
TOP = {3,4}
MASK = {6,8,9}
TIME = 7
MAX_TOP = 32

@dataclass
class Function:
    key: bytes
    records: dict

@dataclass
class Profile:
    header: bytes
    runs: int
    summary: int
    functions: list
    max_arc: int


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def top_sites(values):
    sites = []
    i = 0
    while i < len(values):
        require(i+2 <= len(values), 'truncated TOP-N site')
        total, n = values[i:i+2]
        require(0 <= n <= MAX_TOP and i+2+2*n <= len(values), 'invalid TOP-N tuple count')
        require(total != -(1<<63), 'TOP-N total overflow')
        pairs = dict(zip(values[i+2:i+2+2*n:2], values[i+3:i+2+2*n:2]))
        require(len(pairs)==n and all(v>=0 for v in pairs.values()), 'invalid TOP-N pairs')
        require(sum(pairs.values()) <= abs(total), 'TOP-N candidate counts exceed total')
        sites.append((total, pairs))
        i += 2+2*n
    return sites


def parse(data):
    require(len(data)>=20 and data[:8]==MAGIC, 'expected little-endian GCC 16.2 GCDA (B62*)')
    pos=16; summary=None; funcs=[]; maxarc=0
    while True:
        require(pos+4<=len(data),'missing GCDA end marker')
        tag=struct.unpack_from('<I',data,pos)[0]; pos+=4
        if tag==0:
            break  # Runtime GCDA rewrites can leave obsolete bytes after logical EOF.
        require(pos+4<=len(data),'truncated record length')
        length=struct.unpack_from('<i',data,pos)[0];pos+=4
        require(pos+max(0,length)<=len(data),'truncated record body')
        body=data[pos:pos+max(0,length)];pos+=max(0,length)
        if tag==SUMMARY:
            require(summary is None and not funcs and length==8,'invalid/duplicate summary')
            summary=struct.unpack('<II',body)
            require(0<summary[0]<=214748,'unsupported run count')
        elif tag==FUNC:
            require(summary is not None and length in (0,12),'invalid function record')
            funcs.append(Function(body,{}))
        else:
            kind,rem=divmod(tag-BASE,0x20000)
            require(rem==0 and 0<=kind<=9,'unknown GCDA tag 0x%x'%tag)
            require(funcs and funcs[-1].key and kind not in funcs[-1].records,'invalid counter location/duplicate')
            require(abs(length)%8==0,'unaligned counter record')
            vals=(0,)*(abs(length)//8) if length<0 else tuple(v[0] for v in struct.iter_unpack('<q',body))
            if kind in TOP:
                top_sites(vals)
            elif kind in {0,1,2,7}:
                require(all(x>=0 for x in vals),'negative frequency/time counter')
            if kind==5:
                require(len(vals)%2==0 and all(x>=0 for x in vals[1::2]),'invalid average counter')
            if kind==0:
                maxarc=max(maxarc,max(vals,default=0))
            funcs[-1].records[kind]=vals
    require(summary is not None and funcs,'missing summary or functions')
    return Profile(data[:16],*summary,funcs,maxarc)


def encode(p):
    b=bytearray(p.header)
    b+=struct.pack('<IiII',SUMMARY,8,p.runs,p.summary)
    for f in p.functions:
        b+=struct.pack('<Ii',FUNC,len(f.key))+f.key
        for k,vals in f.records.items():
            l=len(vals)*8
            if k not in TOP and l and not any(vals):
                b+=struct.pack('<Ii',BASE+0x20000*k,-l)
            else:
                b+=struct.pack('<Ii',BASE+0x20000*k,l)
                for v in vals:
                    b+=struct.pack('<q',v)
    b+=b'\0'*4
    return bytes(b)


def round_int(n,d):
    # Symmetric nearest integer; ties away from zero. No floating point.
    return (1 if n>=0 else -1)*((2*abs(n)+d)//(2*d))


def checked(n):
    require(-(1<<63)<=n<=I64,'signed 64-bit counter overflow')
    return n


def compatible(a,b):
    if a.records.keys()!=b.records.keys(): return False
    for k,av in a.records.items():
        bv=b.records[k]
        if k in TOP:
            if len(top_sites(av))!=len(top_sites(bv)):return False
        elif len(av)!=len(bv):return False
    return True


def weighted_top(av,bv,an,bn,den):
    result=[]
    for (at,ap),(bt,bp) in zip(top_sites(av),top_sites(bv)):
        total=round_int(an*abs(at)+bn*abs(bt),den)
        require(total<=I64,'TOP-N total overflow')
        scores={v:an*ap.get(v,0)+bn*bp.get(v,0) for v in ap.keys()|bp.keys()}
        ranked=sorted((v for v in scores if scores[v]),key=lambda v:(-scores[v],v))
        dropped=bool((an and at<0) or (bn and bt<0) or len(ranked)>MAX_TOP)
        ranked=ranked[:MAX_TOP]
        # Largest-remainder allocation, bounded by total. IDs and tuple counts
        # are not scaled. The untracked part of total is not reassigned.
        counts={v:scores[v]//den for v in ranked}
        budget=min(total,round_int(sum(scores[v] for v in ranked),den))-sum(counts.values())
        for v in sorted(ranked,key=lambda v:(-(scores[v]%den),v))[:max(0,budget)]:
            counts[v]+=1
        pairs=[(v,counts[v]) for v in ranked if counts[v]>0]
        pairs.sort(key=lambda t:(-t[1],t[0]))
        require(sum(c for _,c in pairs)<=total,'internal TOP-N count mismatch')
        result.extend((-total if dropped else total,len(pairs)))
        for v,c in pairs:result.extend((v,c))
    return tuple(result)


def transform(a,b,an,bn,den,allow_zero_arcs=False):
    # All counts are transformed exactly once; b=None means target-only.
    out={}
    for k,av in a.records.items():
        bv=b.records[k] if b is not None else av
        if k in ADD:
            vals=tuple(checked(round_int(an*x+bn*y,den)) for x,y in zip(av,bv))
            if k==0 and not allow_zero_arcs:
                vals=tuple(max(1,v) if an*x+bn*y>0 else v for v,x,y in zip(vals,av,bv))
            if k==5:
                # No measured values -> no accumulated sum.
                vals=tuple(0 if i%2==0 and vals[i+1]==0 else x for i,x in enumerate(vals))
            out[k]=vals
        elif k in TOP:
            out[k]=weighted_top(av,bv,an,bn,den)
        elif k in MASK:
            out[k]=tuple(x|y for x,y in zip(av,bv)) if bn else av
        elif k==TIME:
            out[k]=tuple(min(x,y) if x and y else x or y for x,y in zip(av,bv)) if bn else av
        else:raise AssertionError(k)
    return Function(a.key,out)


def read_tree(root):
    profiles={}
    for path in sorted(p for m in MODS for p in (root / m).rglob('*.gcda')):
        rel=path.relative_to(root).as_posix()
        require(rel.split('/')[0] in MODS,'unknown module: '+rel)
        try: profiles[rel]=parse(path.read_bytes())
        except Exception as e:raise ValueError(f'{root}/{rel}: {e}') from e
    require(all(any(k.startswith(m+'/') for k in profiles) for m in REQUIRED_MODS),f'missing profile module in {root}')
    return profiles


def summary_key(rel,p):
    # glibc shared-library profiling has independent libgcov roots.
    scope = ('glibc-math' if rel.startswith('build-glibc/math/') else
             'glibc-libc' if rel.startswith('build-glibc/') else 'tor-stack')
    return scope,p.runs,p.summary


def summaries(profiles,label):
    # A summary is shared by the objects of a training run. Group by its
    # recorded (runs,sum_max); recover the smallest congruent value that is
    # >= the observed maximum ARC count. Extra unseen wraps cannot be known.
    bounds=defaultdict(int); sizes=Counter()
    for rel,p in profiles.items():
        key=summary_key(rel,p)
        bounds[key]=max(bounds[key],p.max_arc)
        sizes[key]+=1
    result={}
    for (scope,r,s),mx in sorted(bounds.items()):
        wraps=max(0,(mx-s+U32)//(U32+1))
        corrected=s+wraps*(U32+1)
        result[scope,r,s]=corrected
        if wraps: print(f'SUMMARY LOWER BOUND {label}: runs={r} stored={s} max_arc={mx} inferred={corrected} wraps>={wraps} files={sizes[scope,r,s]} scope={scope}',flush=True)
    return result


def weights(target,other,wa,wb):
    # wa/wb refer here to target/source.
    # Weighted per-run average on a single-run basis.
    an=wa*other.runs; bn=wb*target.runs
    den=(wa+wb)*other.runs*target.runs
    return an,bn,den


def unique_map(functions):
    counts=Counter(f.key for f in functions if f.key)
    return {f.key:f for f in functions if f.key and counts[f.key]==1}


def plan_file(t,o,wa,wb,st,so):
    if o is None: return {},Fraction(st,t.runs)
    tm=unique_map(t.functions); om=unique_map(o.functions)
    matches={k:om[k] for k in tm.keys()&om.keys() if compatible(tm[k],om[k])}
    if not matches:return {},Fraction(st,t.runs)
    an,bn,den=weights(t,o,wa,wb)
    combined=Fraction(an*st+bn*so,den)
    # A partially merged object still contains normalized target functions.
    if len(matches)<sum(bool(f.key) for f in t.functions):combined=max(combined,Fraction(st,t.runs))
    return matches,combined


def gcov_validate(paths,tool):
    for i in range(0,len(paths),64):
        batch=paths[i:i+64]
        proc=subprocess.run([tool,'-l',*map(str,batch)],capture_output=True,text=True,errors='replace')
        require(proc.returncode==0 and not proc.stderr.strip(),f'{tool} failed: {proc.stderr[-2000:]}')
        seen=set()
        for line in proc.stdout.splitlines():
            path,sep,body=line.partition(':')
            if not sep:continue
            if 'data:magic' in body and "version `B62*'" in body:seen.add(path)
            if ('warning:' in body or 'record size mismatch' in body or 'read error' in body or 'counter overflow' in body):
                raise ValueError(f'{tool}: {line}')
        require(seen==set(map(str,batch)),f'{tool} did not confirm all GCDA headers')


def merge_tree(source,target,output,ratio,tool,allow_zero_arcs=False,
               source_name="source",target_name="target"):
    require(re.fullmatch(r'\s*\d+(?:\.\d{1,6})?\s*:\s*\d+(?:\.\d{1,6})?\s*',ratio),'invalid ratio')
    ra,rb=(Fraction(x.strip()) for x in ratio.split(':'))
    require(0<ra<=2147483647 and 0<rb<=2147483647,'ratio values out of range')
    frac=ra/(ra+rb); source_weight,target_weight=frac.numerator,frac.denominator-frac.numerator
    print(f'Normalized source:target = {source_weight}:{target_weight}; weighted per-run mean',flush=True)
    o=read_tree(source);t=read_tree(target)
    osum=summaries(o,source_name);ts=summaries(t,target_name)
    wa,wb=target_weight,source_weight
    print('Tor and library merging enabled; all files normalized to runs=1',flush=True)
    print('ARC rounding: '+('allow zero' if allow_zero_arcs else 'preserve positive counts'),flush=True)
    plans={}; group_summary=defaultdict(Fraction)
    for rel,p in t.items():
        q=o.get(rel)
        st=ts[summary_key(rel,p)]
        so=osum[summary_key(rel,q)] if q else 0
        matches,estimate=plan_file(p,q,wa,wb,st,so)
        plans[rel]=(q,matches)
        key=summary_key(rel,p)
        group_summary[key]=max(group_summary[key],estimate)
    require(output.is_dir() and not any(output.iterdir()),'output must be an empty staging directory')
    report=defaultdict(Counter); paths=[]
    for rel,p in t.items():
        q,matches=plans[rel]; module=rel.split('/')[0]; stats=report[module]
        functions=[]; actual_max=0
        an,bn,den=weights(p,q,wa,wb) if q else (1,0,1)
        for f in p.functions:
            if not f.key: functions.append(f);continue
            g=matches.get(f.key)
            if g is not None:
                nf=transform(f,g,an,bn,den,allow_zero_arcs=allow_zero_arcs);stats['merged_functions']+=1
            else:
                nf=transform(f,None,1,0,p.runs,allow_zero_arcs=allow_zero_arcs)
                stats['target_functions']+=1
            actual_max=max(actual_max,max(nf.records.get(0,()),default=0));functions.append(nf)
        if matches:
            stats['merged_files']+=1
            if len(matches)<sum(bool(f.key) for f in p.functions):stats['partial_files']+=1
        else:stats['target_files']+=1
        stats['files']+=1
        estimate=group_summary[summary_key(rel,p)]
        sm=round_int(estimate.numerator,estimate.denominator)
        sm=max(actual_max,sm)
        if sm>U32: stats['saturated_summaries']+=1
        sm=min(sm,U32)
        result=Profile(p.header,1,sm,functions,actual_max)
        dest=output/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        payload=encode(result);dest.write_bytes(payload)
        # Verify the serialized target identity/layout and every counter value.
        reread=parse(dest.read_bytes())
        require((reread.header,reread.runs,reread.summary,reread.functions,reread.max_arc)==(result.header,result.runs,result.summary,result.functions,result.max_arc),f'{rel}: serialization mismatch')
        require([f.key for f in reread.functions]==[f.key for f in p.functions],f'{rel}: target layout changed')
        paths.append(dest)
    require({p.relative_to(output).as_posix() for p in output.rglob('*.gcda')}==set(t),'output path set mismatch')
    if tool:
        gcov_validate(paths,tool)
        print(f'{tool}: validated {len(paths)} output files',flush=True)
    print('Module                Files   Merged Partial Target-only   Merged-fn   Target-fn')
    for m in MODS:
        s=report[m];print(f"{m:20} {s['files']:5} {s['merged_files']:8} {s['partial_files']:7} {s['target_files']:11} {s['merged_functions']:11} {s['target_functions']:11}")
    print('Saturated uint32 summaries in all files: '+str(sum(x['saturated_summaries'] for x in report.values())),flush=True)
    print(f'SUCCESS: {target_name}; {len(paths)} GCDA; all runs=1; Tor and library merging enabled',flush=True)
    return report

# Cross-platform host launcher.
import argparse
import csv
import io
import json
import tempfile
import uuid
from contextlib import contextmanager


@contextmanager
def target_lock(path):
    # Keep the lock file: deleting it can let two processes lock different inodes.
    require(not path.is_symlink(), f'Lock path is a symlink: {path}')
    with path.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            if path.stat().st_size == 0:
                handle.write(b'\0'); handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as e:
                raise RuntimeError(f'Cannot acquire target lock: {path}') from e
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                raise RuntimeError(f'Cannot acquire target lock: {path}') from e
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def default_workdir():
    root = Path.cwd()
    return root.parent if root.name.lower() == "scripts" else root


def instance_name(value):
    # Instance names are portable single directory names, not paths or globs.
    name = value.lower()
    if (not re.fullmatch(r'[a-z0-9][a-z0-9._-]*', name, re.ASCII)
            or name.endswith('.')
            or re.fullmatch(r'con|prn|aux|nul|com[0-9]|lpt[0-9]', name.split('.')[0])
            or name in ('pgo-merged', 'pgo-merged.__staging')):
        raise argparse.ArgumentTypeError(f'Invalid instance name: {value}')
    return name


def profile_dir(root, name):
    candidates = sorted(p/'pgo' for p in root.iterdir()
                        if p.name.lower() == name and (p/'pgo').is_dir())
    require(candidates, f'{name} PGO directory not found under {root}')
    require(all(candidates[0].samefile(p) for p in candidates[1:]),
            f'Ambiguous {name} PGO directories: {candidates}')
    return candidates[0].resolve(strict=True)


def workspace_dir(path):
    require(not path.is_symlink(), f'Workspace path is a symlink: {path}')
    path.mkdir(exist_ok=True)
    require(path.is_dir() and path.resolve() == path, f'Unsafe workspace path: {path}')
    return path


def bind(source, target, readonly=False):
    # Docker --mount uses CSV fields; quoting preserves commas in paths.
    fields = ['type=bind', 'source='+str(source), 'target='+target]
    if readonly:
        fields.append('readonly')
    require(not any('\n' in field or '\r' in field for field in fields), 'Newline in mount path')
    stream = io.StringIO(newline='')
    csv.writer(stream, lineterminator='\n').writerow(fields)
    return ['--mount', stream.getvalue().rstrip('\n')]


def container_identity(docker):
    if os.name == 'nt' or os.getuid() == 0:
        return []
    # In a rootless daemon, container root maps to the daemon's host user.
    # Otherwise drop privileges after package installation, so staging output
    # belongs to the invoking user. Do not guess remapped UID/GID mappings.
    raw = subprocess.check_output([docker, 'info', '--format', '{{json .SecurityOptions}}'], text=True)
    options = json.loads(raw) or []
    if any('name=rootless' in option for option in options):
        return []
    require(not any('name=userns' in option for option in options),
            'Docker userns-remap requires a separately configured writable staging mount')
    return ['-e', f'MERGE_UID={os.getuid()}', '-e', f'MERGE_GID={os.getgid()}']


CONTAINER_SCRIPT = '''set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export LC_ALL=C
export PYTHONIOENCODING=utf-8
apt-get update -qq --error-on=any
apt-get install -y --no-install-recommends gcc-16 python3 >/dev/null
python3 /run/pgo-merge.py --_worker
'''


def worker():
    tool='gcov-dump-16'
    version=subprocess.check_output([tool,'--version'],text=True).splitlines()[0]
    require(re.search(r'\b16\.2(?:\.\d+)?\b',version),f'GCC 16.2 required, got {version}')
    source=instance_name(os.environ['SOURCE']);target=instance_name(os.environ['TARGET'])
    require(source != target, 'Source and target must differ')
    uid, gid = os.environ.get('MERGE_UID'), os.environ.get('MERGE_GID')
    require((uid is None) == (gid is None), 'Incomplete worker identity')
    if uid is not None:
        os.setgroups([])
        os.setgid(int(gid))
        os.setuid(int(uid))
    merge_tree(Path('/source'),Path('/target'),Path('/merged'),os.environ['RATIO'],tool,
               allow_zero_arcs=os.environ.get('ALLOW_ZERO_ARCS','0')=='1',
               source_name=source,target_name=target)


def remove_staging(path):
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f'WARNING: cannot remove {path}: {e}', file=sys.stderr)


def publish(stage, output, backup):
    require(not output.is_symlink() and (not output.exists() or output.is_dir()),
            f'Unsafe output path: {output}')
    require(not backup.exists() and not backup.is_symlink(), f'Backup already exists: {backup}')
    previous = output.exists()
    if previous:
        output.rename(backup)
    try:
        stage.rename(output)
    except BaseException:
        if previous and backup.exists() and not output.exists():
            backup.rename(output)
        raise
    if previous:
        remove_staging(backup)


def host_main(argv=None):
    parser = argparse.ArgumentParser(description='Run-normalized source/target PGO averaging for GCC 16.2 (Windows/Linux).',
        epilog='Ratio is always source:target. Use original training profiles; stop profile writers first. Docker validates every output with GCC 16.2. Previous successful output is replaced only after validation.')
    parser.add_argument('--source', required=True, type=instance_name, help='Source instance directory containing pgo.')
    parser.add_argument('--target', required=True, type=instance_name, help='Target instance directory containing pgo; determines output layout.')
    parser.add_argument('--ratio', default='1:1', help='Positive source:target weights, default 1:1; up to six decimal places.')
    parser.add_argument('--workdir', type=Path, default=default_workdir(), help='Workspace containing <source>/pgo and <target>/pgo (case-insensitive instance names); default current directory (parent when named scripts).')
    parser.add_argument('--allow-zero-arcs', action='store_true', help='Allow positive ARC counts below 0.5 to round to zero; default preserves them at 1.')
    args = parser.parse_args(argv)
    require(re.fullmatch(r'\s*[0-9]+(?:\.[0-9]{1,6})?\s*:\s*[0-9]+(?:\.[0-9]{1,6})?\s*',args.ratio),'invalid ratio')
    ratio = ':'.join(x.strip() for x in args.ratio.split(':'))
    ra, rb = (Fraction(x) for x in ratio.split(':'))
    require(0<ra<=2147483647 and 0<rb<=2147483647,'ratio values out of range')
    root = args.workdir.expanduser().resolve(strict=True)
    require(root.is_dir(), f'Working directory not found: {root}')
    require(args.source != args.target, 'Source and target must differ')
    source_dir, target_dir = profile_dir(root,args.source), profile_dir(root,args.target)
    require(source_dir != target_dir and source_dir not in target_dir.parents and target_dir not in source_dir.parents, 'Input trees overlap')
    docker = shutil.which('docker')
    require(docker, 'docker was not found in PATH')
    identity = container_identity(docker)
    output_root = workspace_dir(root/'PGO-Merged')
    staging_root = workspace_dir(root/'PGO-Merged.__staging')
    for src in (source_dir,target_dir):
        for dest in (output_root,staging_root):
            require(src != dest and src not in dest.parents and dest not in src.parents, 'Input and output trees overlap')
    target = args.target
    output = output_root/target
    with target_lock(output_root/f'.{target}.merge.lock'):
        require(not output.is_symlink() and (not output.exists() or output.is_dir()), f'Unsafe output path: {output}')
        # A previous interrupted publication may have left a backup. Never
        # silently overwrite or remove it: make the operator recover it first.
        require(output.exists() or not any(any(output_root.glob(f'.{name}.backup-*')) for name in (target, target.capitalize())),
                f'Previous backup exists without current output; recover it first: {output_root}')
        stage = Path(tempfile.mkdtemp(prefix=f'{target}-', dir=staging_root))
        # mkdtemp uses 0700, which is writable by the worker's mapped UID.
        token = uuid.uuid4().hex
        backup = output_root/f'.{target}.backup-{token}'
        name = f'webtunnel-pgo-merge-{token}'
        print('========== RUN-NORMALIZED SOURCE / TARGET PGO MERGE ==========')
        print(f'Requested source:target : {ratio}\nSource                  : {args.source}\nTarget                  : {target}\nOutput directory        : {output}')
        print('Weighted per-run mean; target layout preserved.')
        print('No gcov-tool merge or rewrite. Source GCDA trees are mounted read-only.', flush=True)
        command = [docker,'run','--rm',*(['--network=host'] if sys.platform.startswith('linux') else []),'--name',name,'-e',f'RATIO={ratio}','-e',f'SOURCE={args.source}','-e',f'TARGET={target}','-e',f'ALLOW_ZERO_ARCS={int(args.allow_zero_arcs)}',*identity,
                   *bind(source_dir,'/source',True),*bind(target_dir,'/target',True),*bind(stage,'/merged'),
                   *bind(Path(__file__).resolve(),'/run/pgo-merge.py',True),
                   'debian:sid-slim','bash','-c',CONTAINER_SCRIPT]
        clean_stage = True
        try:
            try:
                subprocess.run(command,check=True)
            except BaseException:
                # Preserve staging on an uncertain Docker/interrupt failure;
                # a container may still have the mount open. Unique staging
                # paths cannot overwrite another merge or the current output.
                clean_stage = False
                print(f'WARNING: merge failed; staging preserved at {stage}. Previous output unchanged.',file=sys.stderr)
                raise
            require(any(stage.rglob('*.gcda')), 'Container returned success but staging contains no GCDA files')
            publish(stage,output,backup)
            print('\n=== OUTPUT ===')
            for module in sorted(output.iterdir()):
                if module.is_dir():
                    print(f'{module.name:20} {sum(1 for _ in module.rglob("*.gcda"))}')
            print(f'\nDONE: target {target}; source:target mean weights {ratio}; output: {output}')
        finally:
            if clean_stage:
                remove_staging(stage)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--_worker']:
            worker()
        else:
            host_main()
    except KeyboardInterrupt:
        print('ERROR: interrupted',file=sys.stderr)
        sys.exit(130)
    except Exception as e:
        print(f'ERROR: {e}',file=sys.stderr)
        sys.exit(1)
