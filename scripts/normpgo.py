#!/usr/bin/env python3
import os, struct, sys, shutil, tempfile, argparse, datetime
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
    trailing: int = 0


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
    return Profile(data[:16],*summary,funcs,maxarc,len(data)-pos)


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


def transform(a,b,an,bn,den):
    # All counts are transformed exactly once; b=None means target-only.
    out={}
    for k,av in a.records.items():
        bv=b.records[k] if b is not None else av
        if k in ADD:
            vals=tuple(checked(round_int(an*x+bn*y,den)) for x,y in zip(av,bv))
            if k==0:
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


def summaries(profiles,label):
    # A summary is shared by the objects of a training run. Group by its
    # recorded (runs,sum_max); recover the smallest congruent value that is
    # >= the observed maximum ARC count. Extra unseen wraps cannot be known.
    bounds=defaultdict(int); sizes=Counter()
    for p in profiles.values():
        key=p.runs,p.summary
        bounds[key]=max(bounds[key],p.max_arc)
        sizes[key]+=1
    result={}
    for (r,s),mx in sorted(bounds.items()):
        wraps=max(0,(mx-s+U32)//(U32+1))
        corrected=s+wraps*(U32+1)
        result[r,s]=corrected
        if wraps: print(f'SUMMARY LOWER BOUND {label}: runs={r} stored={s} max_arc={mx} inferred={corrected} wraps>={wraps} files={sizes[r,s]}',flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description="Normalize local GCC 16.2 PGO to one run; no merge.")
    parser.add_argument('--test', action='store_true', help='Test normalization without writing; default writes changes')
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--instance', choices=('alpha', 'beta'), help='PGO directory under the workspace: <instance>/pgo (current directory or parent when named scripts)')
    target.add_argument('--targetdir', type=Path, help='Explicit PGO directory; relative paths resolve against the current directory')
    args = parser.parse_args()
    if args.targetdir is not None:
        root = args.targetdir.expanduser().resolve()
    else:
        workspace = Path.cwd()
        if workspace.name.lower() == 'scripts':
            workspace = workspace.parent
        root = workspace / args.instance / 'pgo'
    normalize(root, not args.test)


def normalize(root, apply=False):
    require(root.is_dir(), 'PGO directory not found: '+str(root))
    profiles = read_tree(root)
    # Separate independent training programs (libraries versus Tor).
    corrected = {}
    def scope(rel):
        return 'build-glibc/math' if rel.startswith('build-glibc/math/') else rel.split('/')[0]
    for group_name in sorted({scope(k) for k in profiles}):
        group = {k:p for k,p in profiles.items() if scope(k)==group_name}
        corrected[group_name] = summaries(group,group_name)
    changes = {}; report = defaultdict(Counter)
    for rel,p in profiles.items():
        module = rel.split('/')[0]; stats = report[module]; stats['files'] += 1
        if p.runs == 1:
            stats['already_one'] += 1
            continue
        functions = [transform(f,None,1,0,p.runs) if f.key else f for f in p.functions]
        mx = max((max(f.records.get(0,()),default=0) for f in functions),default=0)
        sm = max(mx,round_int(corrected[scope(rel)][p.runs,p.summary],p.runs))
        stats['saturated'] += int(sm>U32)
        result = Profile(p.header,1,min(sm,U32),functions,mx)
        payload = encode(result); check = parse(payload)
        require(check == result, rel+': serialization mismatch')
        changes[rel] = payload; stats['changed'] += 1
    print('Module                Files Changed Already-1 Saturated')
    for m in MODS:
        c=report[m]; print(f"{m:20} {c['files']:5} {c['changed']:7} {c['already_one']:9} {c['saturated']:9}")
    print(f'{root}: {len(profiles)} GCDA; {len(changes)} to normalize')
    if not apply or not changes:
        print('DRY RUN: no writes' if not apply else 'Nothing to change'); return
    # Backup beside this script; preserve ownership and mode of original files.
    backup = Path(__file__).resolve().parent / ('pgo-backup-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir(mode=0o700)
    for rel in changes:
        src=root/rel; dst=backup/rel; dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,dst); st=src.stat(); os.chown(dst,st.st_uid,st.st_gid)
    print('Backup:',backup,flush=True)
    done=[]
    try:
        for rel,payload in changes.items():
            src=root/rel; st=src.stat()
            require(src.read_bytes()==(backup/rel).read_bytes(),rel+': source changed during normalization')
            replace_file(src,payload,st); done.append(rel)
        require(all(p.runs==1 for p in read_tree(root).values()),'final runs validation failed')
    except BaseException:
        for rel in reversed(done):
            old=backup/rel; replace_file(root/rel,old.read_bytes(),old.stat())
        raise
    print('OK: all GCDA runs=1; no merge performed')


def replace_file(path,payload,st):
    fd,tmp=tempfile.mkstemp(prefix='.normalize-',dir=str(path.parent))
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(payload); f.flush(); os.fchown(f.fileno(),st.st_uid,st.st_gid); os.fchmod(f.fileno(),st.st_mode & 0o7777); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


if __name__ == '__main__':
    try: main()
    except Exception as e:
        print('ERROR:',e,file=sys.stderr); sys.exit(1)
