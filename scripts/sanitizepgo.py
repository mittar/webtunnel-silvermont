#!/usr/bin/env python3
import os, struct, sys, shutil, tempfile, argparse, datetime
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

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



# pprof Profile protobuf (google/pprof/proto/profile.proto).
# Preserve original wire bytes for all fields used by Go PGO; no third-party
# protobuf package or Go installation is required by the sanitizer.
def read_varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        require(pos < len(data), 'truncated pprof varint')
        byte = data[pos]; pos += 1
        require(shift < 63 or byte <= 1, 'pprof varint overflow')
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError('invalid pprof varint')


def varint(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128); value >>= 7
    out.append(value)
    return bytes(out)


def fields(data):
    pos = 0
    while pos < len(data):
        start = pos
        key, pos = read_varint(data, pos)
        num, wire = key >> 3, key & 7
        require(0 < num < (1 << 29), 'invalid pprof field number')
        if wire == 0:
            value, pos = read_varint(data, pos)
        elif wire == 2:
            length, pos = read_varint(data, pos)
            require(length <= len(data)-pos, 'truncated pprof field')
            value = data[pos:pos+length]; pos += length
        else:
            raise ValueError('unsupported pprof wire type %d' % wire)
        yield num, wire, value, data[start:pos]


def message(num, value):
    return varint((num << 3) | 2) + varint(len(value)) + value


def sanitize_pprof(data):
    import gzip
    raw = gzip.decompress(data) if data.startswith(b'\x1f\x8b') else data
    entries = list(fields(raw))
    strings = [v for n,w,v,_ in entries if n == 6 and w == 2]
    require(strings and strings[0] == b'', 'invalid pprof string table')
    for value in strings:
        value.decode('utf-8')
    used = {0}
    removed = Counter()

    def ref(value):
        require(0 <= value < len(strings), 'invalid pprof string index')
        used.add(value)

    def checked(data, schema):
        for n,w,v,b in fields(data):
            require(n in schema and w in schema[n], 'unknown/invalid pprof field %d' % n)
            yield n,w,v,b

    def value_type(data):
        for n,w,v,b in checked(data, {1:(0,), 2:(0,)}):
            ref(v)

    def clean_sample(data):
        out = []
        for n,w,v,b in checked(data, {1:(0,2), 2:(0,2), 3:(2,)}):
            if n == 3:
                removed['sample_labels'] += 1
            else:
                out.append(b)
        return b''.join(out)

    def clean_mapping(data):
        out = []
        for n,w,v,b in checked(data, {i:(0,) for i in range(1,11)}):
            if n == 6:
                require(v < len(strings), 'invalid pprof build ID index')
                removed['build_ids'] += bool(v)
            else:
                if n == 5: ref(v)
                out.append(b)
        return b''.join(out)

    top_schema = {i:(2,) for i in (1,2,3,4,5,6,11)}
    top_schema.update({i:(0,) for i in (7,8,9,10,12,14,15)})
    top_schema[13] = (0,2)
    out = []
    counts = Counter()
    for n,w,v,b in checked(raw, top_schema):
        counts[n] += 1
        if n in (9,10,13,15):
            removed[{9:'time',10:'duration',13:'comments',15:'doc_url'}[n]] += 1
            continue
        if n in (1,11): value_type(v)
        elif n == 2: b = message(n, clean_sample(v))
        elif n == 3: b = message(n, clean_mapping(v))
        elif n == 4:
            for k,kw,kv,kb in checked(v, {1:(0,),2:(0,),3:(0,),4:(2,),5:(0,)}):
                if k == 4:
                    list(checked(kv, {1:(0,),2:(0,),3:(0,)}))
        elif n == 5:
            for k,kw,kv,kb in checked(v, {i:(0,) for i in range(1,6)}):
                if k in (2,3,4): ref(kv)
        elif n in (7,8,14): ref(v)
        out.append((n,b))
    require(counts[1] and counts[2] and counts[4] and counts[5], 'not a symbolized pprof profile')
    # Blank unreferenced strings without renumbering indices (otherwise removed
    # build IDs, labels and comments could remain in the serialized string table).
    idx = 0; result = []
    for n,b in out:
        if n == 6:
            if idx not in used and strings[idx]:
                b = message(6,b''); removed['unused_strings'] += 1
            idx += 1
        result.append(b)
    sanitized = b''.join(result)
    # Verify the retained wire fields, stack IDs, weights, functions, locations,
    # mappings (except build IDs) and referenced strings have not changed.
    def projection(blob):
        items = []
        si = 0
        for n,w,v,b in fields(blob):
            if n in (9,10,13,15): continue
            if n == 2:
                b = message(n,b''.join(f[3] for f in fields(v) if f[0] != 3))
            elif n == 3:
                b = message(n,b''.join(f[3] for f in fields(v) if f[0] != 6))
            elif n == 6:
                if si not in used: b = message(6,b'')
                si += 1
            items.append(b)
        return items
    require(projection(raw) == projection(sanitized), 'pprof profile data changed')
    result = gzip.compress(sanitized, mtime=0)
    require(gzip.decompress(result) == sanitized, 'pprof gzip verification failed')
    return result, removed


# Keep ARC and indirect-call target IDs/counts. Time order is optional.
def main():
    import zipfile
    from pathlib import PurePosixPath
    ap=argparse.ArgumentParser(description='Sanitize GCC 16.2 GCDA and Go pprof ZIP for publication')
    ap.add_argument('input',type=Path)
    ap.add_argument('output',type=Path)
    ap.add_argument('--keep-time',action='store_true',help='Retain function first-execution order')
    a=ap.parse_args()
    require(a.input.resolve()!=a.output.resolve(),'input and output must differ')
    keep={0,4,7} if a.keep_time else {0,4}
    files=[]; seen=set(); changed=Counter(); pprof_changed=Counter(); counts=Counter()
    with zipfile.ZipFile(a.input) as z:
        for entry in z.infolist():
            name=entry.filename; path=PurePosixPath(name)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in name and ':' not in name and str(path)==name.rstrip('/'),'unexpected archive entry: '+name)
            require(name not in seen,'duplicate entry'); seen.add(name)
            if entry.is_dir():
                files.append((entry,b'')); continue
            if name.lower().endswith('.pprof'):
                data, metadata = sanitize_pprof(z.read(entry))
                pprof_changed.update(metadata); counts['pprof'] += 1
                files.append((entry,data)); continue
            # Sanitize profiles regardless of their location; copy other files unchanged.
            if not name.lower().endswith('.gcda'):
                files.append((entry,z.read(entry)))
                counts['other'] += 1
                continue
            counts['gcda'] += 1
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
            files.append((entry,data))
    require(counts['gcda']+counts['pprof']>0,'no profiles found')
    with zipfile.ZipFile(a.output,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for entry,data in files:
            info=zipfile.ZipInfo(entry.filename,date_time=(1980,1,1,0,0,0))
            info.create_system=entry.create_system
            info.external_attr=entry.external_attr or (0x10 if entry.is_dir() else 0x20)
            info.compress_type=zipfile.ZIP_STORED if entry.is_dir() else zipfile.ZIP_DEFLATED
            z.writestr(info,data)
    print('Verified profiles:',counts['gcda']+counts['pprof'],'GCDA:',counts['gcda'],'pprof:',counts['pprof'])
    print('Other files copied without sanitization:',counts['other'])
    print('Cleared active GCDA records:',dict(sorted(changed.items())))
    print('Removed pprof metadata:',dict(sorted(pprof_changed.items())))
if __name__=='__main__': main()
