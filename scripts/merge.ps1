#Requires -Version 5.1

<#
.SYNOPSIS
    Run-normalized, overflow-aware Alpha/Beta PGO averaging for GCC 16.2.

.DESCRIPTION
    QUICK USAGE:
        .\merge.ps1 -Target Alpha
        .\merge.ps1 -Target Beta
        .\merge.ps1 -Target Alpha -Ratio '0.5:0.5'
        .\merge.ps1 -Target Beta  -Ratio '1:3'

    Ratio is ALWAYS Alpha:Beta, regardless of Target. It is a weighting of
    the two per-run means, not a multiplication of the raw profile counters.
    Integer and decimal forms are equivalent when their proportions match.

        Ratio       Alpha influence   Beta influence
        1:1         50%               50%  (default; no addition inflation)
        0.5:0.5     50%               50%
        2:1         66.667%           33.333%
        1:2         33.333%           66.667%
        3:1         75%               25%
        0.25:0.75   25%               75%

    Both values must be positive, at most 2147483647, with up to 6 digits
    after a decimal POINT. There is no WeightMode parameter.

    MATH (additive counters; A/B = input counts, rA/rB = source runs):
        output = round((wA*A/rA + wB*B/rB) / (wA+wB))
    All files use runs=1. Tor and library profiles are merged using
    the same compatibility rules. Unmatched functions
    use their target per-run mean. Positive ARC means rounding to zero
    are retained as 1; this may introduce small flow inconsistencies.

    OVERFLOW PROTECTION:
    ARC counters remain signed 64-bit. The GCDA sum_max field is uint32;
    saturate the inferred summary at UINT32_MAX, explicitly logging saturation.
    No global counter scaling. This preserves frequencies but does not
    repair GCC's limited summary representation or guarantee LTO behavior.

    MERGE AND VALIDATION:
    - Direct, version-specific GCDA record processing; no gcov-tool merge
      or rewrite calls, so their TOP-N scaling crashes are bypassed.
    - Match functions only within the same relative GCDA path, using unique
      identical function ID + line checksum + CFG checksum and compatible
      counter types/layout. Differences in function order/count are allowed.
    - Incompatible/unmatched functions retain normalized target data.
      Other-only files/functions are never inserted into the target tree.
    - TOP-N / indirect call counters: weighted frequencies with preserved
      value IDs, valid tuple counts, bounded totals, and incomplete marker;
      at most 32 candidates. This is a deterministic offline approximation
      of the bounded GCC value histogram, not its native merge algorithm.
    - OR counters preserve bit sets; time counters use min nonzero on matches.
    - Exact integer arithmetic, nearest rounding (ties away from zero).
    - Reject unsupported GCDA formats/records and invalid data; validate
      output paths, function identity, round-trip counters, and summaries.
    - Re-read every output GCDA with gcov-dump-16 before publishing output.
    - Original profiles are read-only; publish only after validation.

    LIMITATIONS:
    This is a custom GCC 16.2 offline approximation. A GCDA record check
    does not establish semantic equivalence to a native training run or
    guarantee a successful PGO/LTO compilation. Rounding can affect very
    cold paths and CFG count consistency; validate a real profile-use build
    (GCC -fprofile-correction can help with inconsistent flow counts).
    Use original training profiles as inputs, not previously merged trees.
    Run only when the source profile directories are no longer being written.

.PARAMETER Target
    Required. Alpha or Beta. Determines target layout, source of unmatched
    functions, and the separate output directory.

.PARAMETER WorkDir
    Optional. Workspace root (default C:\Work). Contains Alpha\pgo and Beta\pgo.

.PARAMETER Ratio
    Optional. Default 1:1. Positive integer or decimal proportions Alpha:Beta.
    Weights are normalized to a weighted per-run mean, not a raw sum.

.EXAMPLE
    .\merge.ps1 -Target Alpha -Ratio '0.5:0.5'
    Create the Alpha-target tree with equal per-run source weights.

.EXAMPLE
    .\merge.ps1 -Target Beta -Ratio '1:3'
    Create the Beta-target tree with 75% weight on Beta per-run counts.

.EXAMPLE
    .\merge.ps1 -Target Alpha
    .\merge.ps1 -Target Beta
    Create both target-specific trees in separate runs.

.NOTES
    Windows PowerShell 5.1+; Docker Linux containers; network access to
    debian:sid-slim and Debian repositories. Installs gcc-16 and python3.
    This version accepts little-endian GCC 16.2 B62* GCDA files only.

    Default inputs (read-only): C:\Work\Alpha\pgo, C:\Work\Beta\pgo
    Default outputs: C:\Work\PGO-Merged\Alpha, C:\Work\PGO-Merged\Beta
    Staging and backup are kept separate from the current successful tree.
    No modification of source profiles. Do not run two merges for the same
    target simultaneously. Use Get-Help .\merge.ps1 -Full for this help.

    GCC references (release 16.2.0):
      gcc/gcov-counter.def, gcc/gcov-io.cc, gcc/lto-cgraph.cc
      libgcc/libgcov-merge.c, libgcc/libgcov-driver.c, libgcc/libgcov-util.c
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidatePattern('^\s*[0-9]+(?:\.[0-9]{1,6})?\s*:\s*[0-9]+(?:\.[0-9]{1,6})?\s*$')]
    [string]$Ratio = '1:1',

    [Parameter(Mandatory = $true)]
    [ValidateSet('Alpha', 'Beta')]
    [string]$Target,

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$WorkDir = 'C:\Work'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Target = if ($Target -eq 'Alpha') { 'Alpha' } else { 'Beta' }
$RatioParts = $Ratio -split ':'
$AlphaText = $RatioParts[0].Trim()
$BetaText = $RatioParts[1].Trim()
$InvariantCulture = [System.Globalization.CultureInfo]::InvariantCulture
[decimal]$AlphaWeight = 0
[decimal]$BetaWeight = 0
$NumberStyle = [System.Globalization.NumberStyles]::AllowDecimalPoint
if (-not [decimal]::TryParse($AlphaText, $NumberStyle, $InvariantCulture, [ref]$AlphaWeight) -or
    -not [decimal]::TryParse($BetaText, $NumberStyle, $InvariantCulture, [ref]$BetaWeight) -or
    $AlphaWeight -le 0 -or $BetaWeight -le 0 -or
    $AlphaWeight -gt [int]::MaxValue -or $BetaWeight -gt [int]::MaxValue) {
    throw 'Ratio values must be positive and <= 2147483647, with at most six decimal places.'
}
$Ratio = '{0}:{1}' -f $AlphaText, $BetaText

$WorkItem = Get-Item -LiteralPath $WorkDir -ErrorAction Stop
if (-not ($WorkItem -is [System.IO.DirectoryInfo])) {
    throw "Working directory must be a filesystem directory: $WorkDir"
}
$WorkRoot = $WorkItem.FullName
$AlphaPath = Join-Path $WorkRoot 'Alpha\pgo'
$BetaPath = Join-Path $WorkRoot 'Beta\pgo'
$OutputRoot = Join-Path $WorkRoot 'PGO-Merged'
$OutputPath = Join-Path $OutputRoot $Target
$StagingRoot = Join-Path $WorkRoot 'PGO-Merged.__staging'
$Timestamp = (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-' + [guid]::NewGuid().ToString('N')
$StagingOutputPath = Join-Path $StagingRoot ("{0}-{1}" -f $Target, $Timestamp)
$BackupPath = Join-Path $OutputRoot (".{0}.backup-{1}" -f $Target, $Timestamp)

if (-not (Test-Path -LiteralPath $WorkRoot -PathType Container)) {
    throw "Working directory not found: $WorkRoot"
}
if (-not (Test-Path -LiteralPath $AlphaPath -PathType Container)) {
    throw "Alpha PGO directory not found: $AlphaPath"
}
if (-not (Test-Path -LiteralPath $BetaPath -PathType Container)) {
    throw "Beta PGO directory not found: $BetaPath"
}
$DockerCommand = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($null -eq $DockerCommand) {
    throw 'docker.exe was not found in PATH.'
}
$DockerExe = $DockerCommand.Definition


Write-Host '========== RUN-NORMALIZED ALPHA / BETA PGO MERGE =========='
Write-Host ("Requested Alpha:Beta : {0}" -f $Ratio)
Write-Host ("Target              : {0}" -f $Target)
Write-Host ("Output directory    : {0}" -f $OutputPath)
Write-Host 'Weighted per-run mean; target layout preserved; common overflow protection.'
Write-Host 'No gcov-tool merge or rewrite. Source GCDA trees are mounted read-only.'

New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null
$LockPath = Join-Path $OutputRoot (".{0}.merge.lock" -f $Target)
$LockHandle = $null
try {
    # The lock file can remain on disk; the open handle, not the file, is the lock.
    $LockHandle = [System.IO.File]::Open($LockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    New-Item -ItemType Directory -Path $StagingOutputPath -Force | Out-Null

$PythonScript = @'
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


def weights(target,other,wa,wb,divisor):
    # wa/wb refer here to target/other (not necessarily Alpha/Beta).
    # Weighted per-run average on a single-run basis.
    an=wa*other.runs; bn=wb*target.runs
    den=(wa+wb)*other.runs*target.runs*divisor
    return an,bn,den


def unique_map(functions):
    counts=Counter(f.key for f in functions if f.key)
    return {f.key:f for f in functions if f.key and counts[f.key]==1}


def plan_file(t,o,wa,wb,st,so):
    if o is None: return {},Fraction(st,t.runs)
    tm=unique_map(t.functions); om=unique_map(o.functions)
    matches={k:om[k] for k in tm.keys()&om.keys() if compatible(tm[k],om[k])}
    if not matches:return {},Fraction(st,t.runs)
    an,bn,den=weights(t,o,wa,wb,1)
    combined=Fraction(an*st+bn*so,den)
    # A partially merged object still contains normalized target functions.
    if len(matches)<sum(bool(f.key) for f in t.functions):combined=max(combined,Fraction(st,t.runs))
    return matches,combined


def gcov_validate(paths,tool,allow_version_warning=False):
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
                if allow_version_warning and 'warning:current version is' in body:continue
                raise ValueError(f'{tool}: {line}')
        require(seen==set(map(str,batch)),f'{tool} did not confirm all GCDA headers')


def merge_tree(a,b,target,output,ratio,tool,allow_old_dump=False):
    require(re.fullmatch(r'\s*\d+(?:\.\d{1,6})?\s*:\s*\d+(?:\.\d{1,6})?\s*',ratio),'invalid ratio')
    ra,rb=(Fraction(x.strip()) for x in ratio.split(':'))
    require(0<ra<=2147483647 and 0<rb<=2147483647,'ratio values out of range')
    frac=ra/(ra+rb); alpha_weight,beta_weight=frac.numerator,frac.denominator-frac.numerator
    print(f'Normalized Alpha:Beta = {alpha_weight}:{beta_weight}; weighted per-run mean',flush=True)
    ap=read_tree(a);bp=read_tree(b)
    sa=summaries(ap,'Alpha');sb=summaries(bp,'Beta')
    t,o,ts,osum,wa,wb=(ap,bp,sa,sb,alpha_weight,beta_weight) if target=='Alpha' else (bp,ap,sb,sa,beta_weight,alpha_weight)
    divisor=1
    print('Global counter scaling: disabled; Tor and library merging enabled; all files normalized to runs=1',flush=True)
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
        functions=[]; used=set(); actual_max=0
        an,bn,den=weights(p,q,wa,wb,divisor) if q else (1,0,divisor)
        for f in p.functions:
            if not f.key: functions.append(f);continue
            g=matches.get(f.key)
            if g is not None:
                require(f.key not in used,'ambiguous function ID');used.add(f.key)
                nf=transform(f,g,an,bn,den);stats['merged_functions']+=1
            else:
                nf=transform(f,None,1,0,p.runs)
                stats['target_functions']+=1
            actual_max=max(actual_max,max(nf.records.get(0,()),default=0));functions.append(nf)
        if matches:
            stats['merged_files']+=1
            if len(matches)<sum(bool(f.key) for f in p.functions):stats['partial_files']+=1
        else:stats['target_files']+=1
        stats['files']+=1
        estimate=group_summary[summary_key(rel,p)]/divisor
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
        gcov_validate(paths,tool,allow_version_warning=allow_old_dump)
        print(f'{tool}: validated {len(paths)} output files',flush=True)
    print('Module                Files   Merged Partial Target-only   Merged-fn   Target-fn')
    for m in MODS:
        s=report[m];print(f"{m:20} {s['files']:5} {s['merged_files']:8} {s['partial_files']:7} {s['target_files']:11} {s['merged_functions']:11} {s['target_functions']:11}")
    print('Saturated uint32 summaries in all files: '+str(sum(x['saturated_summaries'] for x in report.values())),flush=True)
    print(f'SUCCESS: {target}; {len(paths)} GCDA; common divisor={divisor}; all runs=1; Tor and library merging enabled',flush=True)
    return report,divisor


def main():
    tool='gcov-dump-16'
    version=subprocess.check_output([tool,'--version'],text=True).splitlines()[0]
    require(re.search(r'\b16\.2(?:\.\d+)?\b',version),f'GCC 16.2 required, got {version}')
    target=os.environ['TARGET'];require(target in ('Alpha','Beta'),'invalid target')
    merge_tree(Path('/alpha'),Path('/beta'),target,Path('/merged'),os.environ['RATIO'],tool)

if __name__=='__main__':
    try:main()
    except Exception as e:
        print(f'ERROR: {e}',file=sys.stderr);sys.exit(1)
'@

# Run the analyzer as a separate mounted Python file. Avoid a Bash heredoc:
# PowerShell here-strings do not guarantee the extra newline needed to keep
# the heredoc terminator on its own line after string concatenation.
$ContainerScript = @'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export LC_ALL=C
export PYTHONIOENCODING=utf-8

apt-get update -qq
apt-get install -y --no-install-recommends gcc-16 python3 >/dev/null

python3 /run/pgo-merge.py
'@
$ContainerScript = $ContainerScript -replace "`r`n?", "`n"
$PythonScript = $PythonScript -replace "`r`n?", "`n"
$ContainerScriptPath = Join-Path $WorkRoot (".pgo-merge-container-{0}.sh" -f $Timestamp)
$PythonScriptPath = Join-Path $WorkRoot (".pgo-merge-python-{0}.py" -f $Timestamp)
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ContainerScriptPath, $ContainerScript, $Utf8NoBom)
[System.IO.File]::WriteAllText($PythonScriptPath, $PythonScript, $Utf8NoBom)

Push-Location $WorkRoot
try {
    & $DockerExe run --rm `
        -e "RATIO=$Ratio" `
        -e "TARGET=$Target" `
        -v "${AlphaPath}:/alpha:ro" `
        -v "${BetaPath}:/beta:ro" `
        -v "${StagingOutputPath}:/merged" `
        -v "${ContainerScriptPath}:/run-pgo-merge.sh:ro" `
        -v "${PythonScriptPath}:/run/pgo-merge.py:ro" `
        debian:sid-slim `
        bash /run-pgo-merge.sh

    $DockerExitCode = $LASTEXITCODE
    if ($DockerExitCode -ne 0) {
        throw "Dynamic PGO merge failed (Docker exit code $DockerExitCode). Previous PGO-Merged output was not changed."
    }
}
catch {
    if (Test-Path -LiteralPath $StagingOutputPath) {
        Remove-Item -LiteralPath $StagingOutputPath -Recurse -Force -ErrorAction SilentlyContinue
    }
    throw
}
finally {
    Pop-Location
    if (Test-Path -LiteralPath $ContainerScriptPath) {
        Remove-Item -LiteralPath $ContainerScriptPath -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $PythonScriptPath) {
        Remove-Item -LiteralPath $PythonScriptPath -Force -ErrorAction SilentlyContinue
    }
}

$StagingGcda = @(Get-ChildItem -LiteralPath $StagingOutputPath -Recurse -Filter '*.gcda' -File)
if ($StagingGcda.Count -eq 0) {
    Remove-Item -LiteralPath $StagingOutputPath -Recurse -Force -ErrorAction SilentlyContinue
    throw 'Container returned success but the staging output contains no GCDA files.'
}

# Commit only the selected target. A successful Alpha run leaves PGO-Merged\Beta intact, and vice versa.
$HadPreviousOutput = Test-Path -LiteralPath $OutputPath
if ($HadPreviousOutput) {
    Move-Item -LiteralPath $OutputPath -Destination $BackupPath
}
try {
    Move-Item -LiteralPath $StagingOutputPath -Destination $OutputPath
}
catch {
    if ($HadPreviousOutput -and (Test-Path -LiteralPath $BackupPath) -and
        -not (Test-Path -LiteralPath $OutputPath)) {
        Move-Item -LiteralPath $BackupPath -Destination $OutputPath
    }
    throw
}

if (Test-Path -LiteralPath $BackupPath) {
    Remove-Item -LiteralPath $BackupPath -Recurse -Force
}

Write-Host ''
Write-Host '=== WINDOWS OUTPUT ==='
Get-ChildItem -LiteralPath $OutputPath -Directory | Sort-Object Name | ForEach-Object {
    $Count = @(Get-ChildItem -LiteralPath $_.FullName -Recurse -Filter '*.gcda' -File).Count
    Write-Host ("{0,-20} {1}" -f $_.Name, $Count)
}
Write-Host ''
Write-Host ("DONE: target {0}; Alpha:Beta mean weights {1}; output: {2}" -f `
    $Target, $Ratio, $OutputPath)

}
finally {
    if ($null -ne $LockHandle) {
        if (Test-Path -LiteralPath $StagingOutputPath) {
            Remove-Item -LiteralPath $StagingOutputPath -Recurse -Force -ErrorAction SilentlyContinue
        }
        $LockHandle.Dispose()
    }
}
