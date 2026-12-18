#!/usr/bin/env python3
import os, struct, sys, shutil, tempfile, argparse, datetime
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

MODS = ('build-openssl','build-libevent','build-zlib','build-xz','build-zstd','build-tcmalloc','build-tor','build-glibc')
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



# Keep ARC and indirect-call target IDs/counts. Time order is optional.
def main():
    import zipfile
    from pathlib import PurePosixPath
    ap=argparse.ArgumentParser(description='Sanitize GCC 16.2 GCDA ZIP for publication (Tor and supported libraries)')
    ap.add_argument('input',type=Path)
    ap.add_argument('output',type=Path)
    ap.add_argument('--keep-time',action='store_true',help='Retain function first-execution order')
    a=ap.parse_args()
    require(a.input.resolve()!=a.output.resolve(),'input and output must differ')
    keep={0,4,7} if a.keep_time else {0,4}
    files=[]; seen=set(); changed=Counter()
    with zipfile.ZipFile(a.input) as z:
        for entry in z.infolist():
            if entry.is_dir(): continue
            name=entry.filename; path=PurePosixPath(name)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in name and name.endswith('.gcda') and len(path.parts)>=2 and path.parts[0] in MODS,'unexpected archive entry: '+name)
            require(name not in seen,'duplicate entry'); seen.add(name)
            p=parse(z.read(entry)); original=parse(z.read(entry))
            for f in p.functions:
                for k,v in f.records.items():
                    if k in keep: continue
                    changed[k]+=bool(any(v))
                    f.records[k]=tuple(0 for _ in range(2*len(top_sites(v)))) if k in TOP else (0,)*len(v)
            data=encode(p); q=parse(data)
            require(q.trailing==0 and q.header==original.header and (q.runs,q.summary)==(original.runs,original.summary),'header verification failed')
            require(len(q.functions)==len(original.functions),'function count changed')
            for old,new in zip(original.functions,q.functions):
                require(old.key==new.key and old.records.keys()==new.records.keys(),'function structure changed')
                for k,v in new.records.items():
                    require(v==old.records[k] if k in keep else not any(v),'counter verification failed')
                    if k in TOP: require(len(top_sites(v))==len(top_sites(old.records[k])),'site count changed')
                    else: require(len(v)==len(old.records[k]),'counter count changed')
            files.append((name,data))
    require(bool(files),'no profiles found')
    with zipfile.ZipFile(a.output,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(files):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,data)
    print('Verified files:',len(files),'cleared active records:',dict(sorted(changed.items())))
if __name__=='__main__': main()
