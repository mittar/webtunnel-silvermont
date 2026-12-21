#!/usr/bin/env python3
r"""Create PGO statistics for one profile-use build (ALPHA, BETA or SILVERMONT), no nopgo comparison.

Run from the repository root, scripts/ or another build-log directory.
    py -3 scripts/stats.py --instance alpha  # repository root
    py -3 stats.py --instance beta          # scripts/
    py -3 scripts/stats.py --instance silvermont  # repository root
    # --root selects another working directory; --test selects a specific ZIP.

Default input (root and matching variant subdirectory, per instance):
    alpha-test-build-logs.zip or beta-test-build-logs.zip
    silvermont-stable-build-logs.zip (or silvermont-test-build-logs.zip)
Select the variant or use --test, not both. The variant can also be inferred
from --gen. Explicit TEST and GEN variant names must agree.
Multiple TEST inputs require --test; multiple GEN inputs require --gen.
TEST and GEN inputs are ZIP files; GCDA inputs are directories or ZIP files.

Output:
    alpha_pgo_statistics.zip, beta_pgo_statistics.zip or silvermont_pgo_statistics.zip

The script analyzes every GCC/GCOV-PGO component in the test stack:
Tor, OpenSSL, libevent, tcmalloc, zlib-ng, XZ and zstd, plus selective glibc PGO when present.

The matching TEST Dockerfiles can save -fsave-optimization-record data.
Available optimizer records are analyzed; missing records are reported as
unavailable, not as zero optimizations. Production TEST logs are supported.

It also reads the exact .gcda profile counts and captured compiler diagnostics
from that test build. Per-component LTRANS records are explicitly separated into build probes and
helper executable links; they are not reported as the production static
libraries' final LTO. The final whole-program Tor link is analyzed separately,
with LTRANS remarks attributed to Tor/OpenSSL/libevent/tcmalloc/zlib/XZ/zstd
source paths. Raw WPA/LTRANS IPA dumps are preserved. No nopgo build is read. GCOV analysis reads GEN notes and the supplied GCDA input.

Optional GEN/TEST build audit evidence is preserved and compared separately.
Older build logs without audit remain supported. Generated labels, CSV headers,
summaries and diagnostics are in English. Original compiler and audit evidence
is preserved without translation. CSV header and category names have changed
from the older Czech schema.

CPython 3.10+ is enough. orjson is used automatically when installed.
"""

from __future__ import annotations

import argparse
import struct
import hashlib
import io
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
import csv
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tarfile
import tempfile
import time
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

try:
    import orjson  # type: ignore
except ImportError:
    orjson = None


BASE_MODULES = ("tor", "openssl", "libevent", "tcmalloc", "zlib", "xz", "zstd")
PROFILE_ROOTS = {
    "tor": "build-tor",
    "openssl": "build-openssl",
    "libevent": "build-libevent",
    "tcmalloc": "build-tcmalloc",
    "zlib": "build-zlib",
    "xz": "build-xz",
    "zstd": "build-zstd",
    "glibc": "build-glibc",
}
BUILD_LOGS = {
    "tor": "tor-pgo-build.log",
    "openssl": "openssl-build.log",
    "libevent": "libevent-build.log",
    "tcmalloc": "tcmalloc-build.log",
    "zlib": "zlib-build.log",
    "xz": "xz-build.log",
    "zstd": "zstd-build.log",
    "glibc": "glibc-build.log",
}

OPT_HEADER = (
    "Module", "Phase", "Outcome", "File", "Line", "Function",
    "Category", "Quality", "Message",
)
FINAL_OPT_HEADER = (
    "Module", "ModuleByLocation", "Phase", "Outcome", "File", "Line",
    "Function", "Category", "Quality", "Message",
)

SPACE = re.compile(r"\s+")
LTO = re.compile(r"\.ltrans[0-9]*\.")
BUILD_PREFIX = re.compile(r"^/build-[^/]+/")

# Per-component archives are produced while building static libraries. Any
# .ltrans records inside them belong to helper executables or build probes
# (for example minigzip/xz or CMake/Autoconf checks), not to the final Tor link.
COMPONENT_PHASES = ("compilation", "build-probe", "probe-LTO", "helper-LTO")
FINAL_LOCATION_MODULES = (
    "tor", "openssl", "libevent", "tcmalloc", "zlib", "xz", "zstd",
    "system/toolchain", "other/unknown",
)

# Same core groups as the previous Python comparison tool, but here they are
# descriptive statistics of one test build rather than PGO-vs-nopgo deltas.
CATEGORY = (
    (re.compile(r"indirect call|devirtual|ipa\.profile|profile count|hot call|cold call", re.I),
     "profile / indirect calls"),
    (re.compile(r"vectoriz", re.I), "vectorization"),
    (re.compile(r"unroll", re.I), "loop unrolling"),
    (re.compile(r"inlin", re.I), "inlining"),
    (re.compile(r"clon|constant propagat|specializ|ipa[-_. ]?cp", re.I), "specialization"),
)

PGO_DIAGNOSTIC_LINE = re.compile(
    r"Profile consistency report:|profile_estimate|"
    r"\[-Wcoverage-mismatch\]|\[-Wmissing-profile\]|"
    r"profile count data file not found|"
    r"PGO_MODE|fprofile-use|fprofile-dir|fprofile-correction|"
    r"-save-temps|-flto-report|-fdump-ipa-all|-fdump-ipa-inline-optimized-missed",
    re.I,
)

RAW_SUMMARY_FILES = (
    "pgo-input-summary.txt",
    "pgo-profile-map.log",
    "pgo-profile-input.log",
    "gcov-summary.txt",
    "runtime-validation.log",
    "glibc-pgo-configparms.txt",
    "glibc-pgo-smoke.log",
    "tor-lto-opt-record-summary.txt",
    "tor-lto-ipa-dumps-summary.txt",
)

# Final whole-program Tor link: these artifacts are separate from the
# per-component optimizer-record archives above. The JSON archive contains
# machine-readable LTRANS optimization remarks; the IPA archive preserves
# WPA and LTRANS pass dumps, including cross-module inlining decisions.
FINAL_LTO_OPT_ARCHIVE = "tor-lto-opt-records.tar.gz"
FINAL_LTO_OPT_SUMMARY = "tor-lto-opt-record-summary.txt"
FINAL_LTO_IPA_ARCHIVE = "tor-lto-ipa-dumps.tar.gz"
FINAL_LTO_IPA_SUMMARY = "tor-lto-ipa-dumps-summary.txt"
FINAL_LTO_ARTIFACTS = (
    FINAL_LTO_OPT_ARCHIVE,
    FINAL_LTO_OPT_SUMMARY,
    FINAL_LTO_IPA_ARCHIVE,
    FINAL_LTO_IPA_SUMMARY,
)


def jloads(data: bytes):
    if orjson is not None:
        return orjson.loads(data)
    return json.loads(data.decode("utf-8", errors="replace"))


def clean_text(value: object) -> str:
    return "" if value is None else str(value)


def read_zip_text(archive: ZipFile, name: str) -> str:
    try:
        raw = archive.read(name)
    except KeyError:
        return ""
    return raw.decode("utf-8-sig", errors="replace")


def optimizer_summary_count(archive: ZipFile, module: str) -> int:
    name = f"{module}-opt-record-summary.txt"
    text = read_zip_text(archive, name)
    hit = re.search(r"optimizer records:\s*(\d+)", text, re.I)
    if not hit:
        raise ValueError(f"Missing valid {name}.")
    return int(hit.group(1))


def normalize_source(path: str) -> str:
    path = path.replace("\\", "/")
    path = BUILD_PREFIX.sub("", path, count=1)
    if path.startswith("./"):
        path = path[2:]
    return path


def remark_message(remark: dict) -> str:
    parts: list[str] = []
    for part in remark.get("message") or ():
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict):
            for field in ("symtab_node", "expr", "text"):
                value = part.get(field)
                if value:
                    parts.append(clean_text(value))
                    break
    return SPACE.sub(" ", "".join(parts)).strip()


def classify(message: str) -> str | None:
    for pattern, name in CATEGORY:
        if pattern.search(message):
            return name
    return None


def classify_component_record_phase(member_name: str) -> str:
    """Classify records captured while building one component.

    Component opt-record archives can contain LTRANS records from helper
    executables and compiler/configure probes. They are not the final
    whole-program link of Tor and must never be reported as production
    library LTO decisions.
    """
    name = member_name.replace("\\", "/")
    base = Path(name).name
    lower = name.casefold()
    if LTO.search(base):
        # Generic a.ltrans files and CMake CompilerId targets are build probes.
        if "compilerid" in lower or re.search(r"(?:^|/)a\.ltrans", base, re.I):
            return "probe-LTO"
        return "helper-LTO"
    if "compilerid" in lower or re.search(r"(?:^|/)(?:a-)?conftest\.c(?:\.|$)", name, re.I):
        return "build-probe"
    return "compilation"


def component_lto_target(member_name: str) -> str:
    """Return the executable/probe name represented by an LTRANS record."""
    base = Path(member_name.replace("\\", "/")).name
    hit = re.match(r"(.+?)\.ltrans[0-9]*\.ltrans(?:\.opt-record\.json\.gz)?$", base, re.I)
    if not hit:
        return "(unknown)"
    target = hit.group(1)
    return "(build probe a)" if target == "a" else target


def classify_final_location_module(source: str) -> str:
    """Map a final-LTO source location back to the component source tree."""
    path = source.replace("\\", "/").casefold()
    rules = (
        ("openssl", r"(?:^|/)build-openssl/openssl/"),
        ("libevent", r"(?:^|/)build-libevent/libevent/"),
        ("tcmalloc", r"(?:^|/)build-tcmalloc/source/"),
        ("zlib", r"(?:^|/)(?:build-zlib/)?zlib-ng/"),
        ("xz", r"(?:^|/)build-xz/xz-source/|(?:^|/)xz-source/"),
        ("zstd", r"(?:^|/)zstd/"),
        ("tor", r"^(?:\./)?src/"),
        ("system/toolchain", r"(?:^|/)usr/include/"),
        ("system/toolchain", r"(?:^|/)usr/lib/"),
    )
    for module, pattern in rules:
        if re.search(pattern, path):
            return module
    return "other/unknown"


def progress_path(scratch: str, module: str) -> Path:
    return Path(scratch) / f"progress-{module}.txt"


def process_optimizer_records(
    archive_path: str,
    module: str,
    scratch: str,
    interval: int,
) -> dict:
    """Analyze per-component compile records and helper/probe LTO records."""
    output_dir = Path(scratch) / "optimizer"
    output_dir.mkdir(parents=True, exist_ok=True)
    detail_path = output_dir / f"{module}-optimizations.csv"

    phase_kind: Counter[tuple[str, str]] = Counter()
    category_count: Counter[tuple[str, str, str]] = Counter()
    quality_count: Counter[tuple[str, str]] = Counter()
    phase_target_files: Counter[tuple[str, str]] = Counter()
    phase_target_kind: Counter[tuple[str, str, str]] = Counter()
    seen: set[tuple[str, ...]] = set()

    files = 0
    remarks = 0
    detailed = 0
    entry_name = f"{module}-opt-records.tar.gz"

    with ZipFile(archive_path) as outer:
        if entry_name not in outer.namelist():
            raise ValueError(f"Missing from TEST ZIP: {entry_name}.")
        declared_files = optimizer_summary_count(outer, module)
        if declared_files < 1:
            raise ValueError(f"{module}: optimizer summary reports zero files.")

        with detail_path.open("w", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out, quoting=csv.QUOTE_ALL)
            writer.writerow(OPT_HEADER)

            with outer.open(entry_name) as tar_bytes:
                with tarfile.open(fileobj=tar_bytes, mode="r|gz") as archive:
                    for member in archive:
                        if not member.isfile() or not member.name.endswith(".opt-record.json.gz"):
                            continue
                        stream = archive.extractfile(member)
                        if stream is None:
                            continue
                        with stream, gzip.GzipFile(fileobj=stream) as inflated:
                            document = jloads(inflated.read())

                        files += 1
                        phase = classify_component_record_phase(member.name)
                        target = component_lto_target(member.name) if phase in ("probe-LTO", "helper-LTO") else ""
                        if target:
                            phase_target_files[(phase, target)] += 1

                        if isinstance(document, list) and len(document) >= 3 and isinstance(document[2], list):
                            for remark in document[2]:
                                if not isinstance(remark, dict):
                                    continue
                                remarks += 1
                                kind = clean_text(remark.get("kind")) or "(no kind)"
                                phase_kind[(phase, kind)] += 1
                                if target:
                                    phase_target_kind[(phase, target, kind)] += 1

                                count = remark.get("count")
                                quality = clean_text(count.get("quality")) if isinstance(count, dict) else ""
                                if quality:
                                    quality_count[(phase, quality)] += 1

                                if kind not in ("success", "failure"):
                                    continue
                                location = remark.get("location")
                                if not isinstance(location, dict):
                                    continue
                                message = remark_message(remark)
                                if not message:
                                    continue
                                category = classify(message)
                                if category is None:
                                    continue

                                source = normalize_source(clean_text(location.get("file")))
                                line = clean_text(location.get("line"))
                                function = clean_text(remark.get("function"))
                                message = message[:500]
                                key = (phase, kind, source, line, function, category, quality, message)
                                if key in seen:
                                    continue
                                seen.add(key)
                                detailed += 1
                                category_count[(phase, category, kind)] += 1
                                writer.writerow((
                                    module, phase, kind, source, line, function,
                                    category, quality, message,
                                ))

                        if files % interval == 0:
                            progress_path(scratch, module).write_text(str(files), encoding="ascii")

    progress_path(scratch, module).write_text(str(files), encoding="ascii")
    if files != declared_files:
        raise ValueError(
            f"{module}: summary reports {declared_files} opt-record files, "
            f"but archive contains {files}."
        )
    return {
        "module": module,
        "available": True,
        "declared_files": declared_files,
        "files": files,
        "remarks": remarks,
        "detailed": detailed,
        "phase_kind": {"\t".join(k): v for k, v in phase_kind.items()},
        "category_count": {"\t".join(k): v for k, v in category_count.items()},
        "quality_count": {"\t".join(k): v for k, v in quality_count.items()},
        "phase_target_files": {"\t".join(k): v for k, v in phase_target_files.items()},
        "phase_target_kind": {"\t".join(k): v for k, v in phase_target_kind.items()},
        "entry": entry_name,
    }


def process_final_lto_optimizer_records(archive_path: Path, result: Path) -> dict:
    """Analyze final Tor LTO and attribute its records to their source modules."""
    entry_name = FINAL_LTO_OPT_ARCHIVE
    output_dir = result / "optimizer"
    output_dir.mkdir(parents=True, exist_ok=True)
    lto_dir = result / "lto"
    lto_dir.mkdir(parents=True, exist_ok=True)
    detail_path = output_dir / "tor-final-lto-optimizations.csv"

    phase = "LTO-final"
    phase_kind: Counter[tuple[str, str]] = Counter()
    category_count: Counter[tuple[str, str, str]] = Counter()
    quality_count: Counter[tuple[str, str]] = Counter()
    raw_location_kind: Counter[tuple[str, str]] = Counter()
    unique_location_category_kind: Counter[tuple[str, str, str]] = Counter()
    unique_location_file_category_kind: Counter[tuple[str, str, str, str]] = Counter()
    location_files_by_module: dict[str, set[str]] = {}
    seen: set[tuple[str, ...]] = set()
    files = remarks = detailed = 0

    with ZipFile(archive_path) as outer:
        names = set(outer.namelist())
        if entry_name not in names:
            raise ValueError(f"Missing from TEST ZIP: {entry_name}.")
        with outer.open(entry_name) as src, (lto_dir / entry_name).open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        (lto_dir / FINAL_LTO_OPT_SUMMARY).write_text(
            read_zip_text(outer, FINAL_LTO_OPT_SUMMARY), encoding="utf-8"
        )
        summary = read_zip_text(outer, FINAL_LTO_OPT_SUMMARY)
        declared_hit = re.search(
            r"Tor LTO optimizer records \(LTRANS JSON\):\s*(\d+)", summary, re.I
        )
        if not declared_hit:
            raise ValueError(f"Missing valid LTRANS JSON count in {FINAL_LTO_OPT_SUMMARY}.")
        declared_files = int(declared_hit.group(1))
        if declared_files < 1:
            raise ValueError("Final Tor LTO summary reports zero LTRANS JSON records.")

        with detail_path.open("w", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out, quoting=csv.QUOTE_ALL)
            writer.writerow(FINAL_OPT_HEADER)
            with outer.open(entry_name) as tar_bytes:
                with tarfile.open(fileobj=tar_bytes, mode="r|gz") as archive:
                    for member in archive:
                        if not member.isfile() or not member.name.endswith(".opt-record.json.gz"):
                            continue
                        stream = archive.extractfile(member)
                        if stream is None:
                            continue
                        with stream, gzip.GzipFile(fileobj=stream) as inflated:
                            document = jloads(inflated.read())

                        files += 1
                        if not (isinstance(document, list) and len(document) >= 3
                                and isinstance(document[2], list)):
                            continue

                        for remark in document[2]:
                            if not isinstance(remark, dict):
                                continue
                            remarks += 1
                            kind = clean_text(remark.get("kind")) or "(no kind)"
                            phase_kind[(phase, kind)] += 1

                            count = remark.get("count")
                            quality = clean_text(count.get("quality")) if isinstance(count, dict) else ""
                            if quality:
                                quality_count[(phase, quality)] += 1

                            location = remark.get("location")
                            source = normalize_source(clean_text(location.get("file"))) if isinstance(location, dict) else ""
                            location_module = classify_final_location_module(source) if source else "other/unknown"
                            raw_location_kind[(location_module, kind)] += 1
                            if source:
                                location_files_by_module.setdefault(location_module, set()).add(source)

                            if kind not in ("success", "failure") or not isinstance(location, dict):
                                continue
                            message = remark_message(remark)
                            if not message:
                                continue
                            category = classify(message) or "other"
                            line = clean_text(location.get("line"))
                            function = clean_text(remark.get("function"))
                            message = message[:500]
                            key = (phase, kind, source, line, function, category, quality, message)
                            if key in seen:
                                continue
                            seen.add(key)
                            detailed += 1
                            category_count[(phase, category, kind)] += 1
                            unique_location_category_kind[(location_module, category, kind)] += 1
                            unique_location_file_category_kind[(location_module, source, category, kind)] += 1
                            writer.writerow((
                                "tor-final-link", location_module, phase, kind, source, line, function,
                                category, quality, message,
                            ))

    if files != declared_files:
        raise ValueError(
            f"Final Tor LTO: summary reports {declared_files} LTRANS JSON files, "
            f"but archive contains {files}."
        )

    data = {
        "module": "tor-final-link",
        "available": True,
        "declared_files": declared_files,
        "files": files,
        "remarks": remarks,
        "detailed": detailed,
        "phase_kind": {"\t".join(k): v for k, v in phase_kind.items()},
        "category_count": {"\t".join(k): v for k, v in category_count.items()},
        "quality_count": {"\t".join(k): v for k, v in quality_count.items()},
        "raw_location_kind": {"\t".join(k): v for k, v in raw_location_kind.items()},
        "unique_location_category_kind": {"\t".join(k): v for k, v in unique_location_category_kind.items()},
        "unique_location_file_category_kind": {"\t".join(k): v for k, v in unique_location_file_category_kind.items()},
        "location_files_by_module": {k: len(v) for k, v in location_files_by_module.items()},
        "entry": entry_name,
    }

    # Raw remark counts include every GCC remark (success/failure/note/other).
    # Unique decisions correspond exactly to deduplicated rows in the detailed CSV.
    # The grouping is by GCC location.file, which can be a system header; it is
    # not a claim that the named source tree owns every caller/callee involved.
    location_module_path = result / "final-lto-location-modules.csv"
    with location_module_path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow((
            "ModuleByLocation", "SourceFiles", "RawRemarks", "RawSuccess",
            "RawFailure", "RawNote", "UniqueDecisions", "UniqueSuccess", "UniqueFailure",
        ))
        for module in FINAL_LOCATION_MODULES:
            raw = {kind: count for (mod, kind), count in raw_location_kind.items() if mod == module}
            unique = { (category, kind): count for (mod, category, kind), count in unique_location_category_kind.items() if mod == module }
            success = sum(v for (cat, kind), v in unique.items() if kind == "success")
            failure = sum(v for (cat, kind), v in unique.items() if kind == "failure")
            writer.writerow((
                module, len(location_files_by_module.get(module, set())), sum(raw.values()),
                raw.get("success", 0), raw.get("failure", 0), raw.get("note", 0),
                success + failure, success, failure,
            ))

    source_decision_path = result / "final-lto-location-decisions.csv"
    with source_decision_path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("ModuleByLocation", "Category", "Outcome", "UniqueDecisions"))
        for (module, category, kind), count in sorted(unique_location_category_kind.items()):
            writer.writerow((module, category, kind, count))

    source_file_path = result / "final-lto-location-files.csv"
    with source_file_path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("ModuleByLocation", "File", "Category", "Outcome", "UniqueDecisions"))
        for (module, source, category, kind), count in sorted(unique_location_file_category_kind.items()):
            writer.writerow((module, source, category, kind, count))

    summary_path = result / "lto-final-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Phase", "JSONFiles", "TotalRemarks", "UniqueDecisions", "RawSuccess", "RawFailure", "RawNote"))
        pk = {tuple(k.split("\t", 1)): v for k, v in data["phase_kind"].items()}
        writer.writerow((
            phase, files, remarks, detailed,
            pk.get((phase, "success"), 0),
            pk.get((phase, "failure"), 0),
            pk.get((phase, "note"), 0),
        ))
    return data


def process_final_lto_ipa_dumps(archive_path: Path, result: Path) -> dict:
    """Preserve and inventory raw WPA/LTRANS IPA dumps from the final Tor link."""
    lto_dir = result / "lto"
    lto_dir.mkdir(parents=True, exist_ok=True)
    target_archive = lto_dir / FINAL_LTO_IPA_ARCHIVE
    target_summary = lto_dir / FINAL_LTO_IPA_SUMMARY

    stage_counts: Counter[str] = Counter()
    pass_counts: Counter[tuple[str, str]] = Counter()
    files = total_bytes = inline_files = 0
    inventory_path = lto_dir / "ipa-dump-inventory.csv"

    with ZipFile(archive_path) as outer:
        names = set(outer.namelist())
        if FINAL_LTO_IPA_ARCHIVE not in names:
            raise ValueError(f"Missing from TEST ZIP: {FINAL_LTO_IPA_ARCHIVE}.")
        if FINAL_LTO_IPA_SUMMARY not in names:
            raise ValueError(f"Missing from TEST ZIP: {FINAL_LTO_IPA_SUMMARY}.")
        summary_text = read_zip_text(outer, FINAL_LTO_IPA_SUMMARY)
        with outer.open(FINAL_LTO_IPA_ARCHIVE) as src, target_archive.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        target_summary.write_text(summary_text, encoding="utf-8")

        with inventory_path.open("w", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out, quoting=csv.QUOTE_ALL)
            writer.writerow(("Phase", "Pass", "File", "Bytes", "InlineDump"))
            with outer.open(FINAL_LTO_IPA_ARCHIVE) as tar_bytes:
                with tarfile.open(fileobj=tar_bytes, mode="r|gz") as archive:
                    for member in archive:
                        if not member.isfile():
                            continue
                        name = member.name.replace("\\", "/")
                        base = Path(name).name
                        if ".wpa." in base or ".wpa" in base:
                            stage = "WPA"
                        elif ".ltrans" in base or "ltrans" in base:
                            stage = "LTRANS"
                        else:
                            stage = "other"
                        pass_match = re.search(r"\.\d+[a-z]\.([^/]+)$", base)
                        pass_name = pass_match.group(1) if pass_match else "(unidentified)"
                        is_inline = "inline" in base.casefold()
                        files += 1
                        total_bytes += member.size
                        inline_files += int(is_inline)
                        stage_counts[stage] += 1
                        pass_counts[(stage, pass_name)] += 1
                        writer.writerow((stage, pass_name, name, member.size, "yes" if is_inline else "no"))

    declared_wpa = first_int(summary_text, r"WPA IPA dump files")
    declared_ltrans = first_int(summary_text, r"LTRANS IPA dump files")
    declared_total = first_int(summary_text, r"Total IPA dump files")
    if declared_wpa is not None and declared_wpa != stage_counts.get("WPA", 0):
        raise ValueError(
            f"Final Tor LTO IPA: summary reports {declared_wpa} WPA files, "
            f"archive contains {stage_counts.get('WPA', 0)}."
        )
    if declared_ltrans is not None and declared_ltrans != stage_counts.get("LTRANS", 0):
        raise ValueError(
            f"Final Tor LTO IPA: summary reports {declared_ltrans} LTRANS files, "
            f"archive contains {stage_counts.get('LTRANS', 0)}."
        )
    if declared_total is not None and declared_total != files:
        raise ValueError(
            f"Final Tor LTO IPA: summary reports {declared_total} dumps, archive contains {files}."
        )

    result_data = {
        "available": True,
        "files": files,
        "bytes": total_bytes,
        "inline_files": inline_files,
        "stage_counts": dict(stage_counts),
        "pass_counts": {"\t".join(k): v for k, v in pass_counts.items()},
        "archive": FINAL_LTO_IPA_ARCHIVE,
    }
    with (lto_dir / "ipa-dump-counts.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Phase", "Files"))
        for stage, count in sorted(stage_counts.items()):
            writer.writerow((stage, count))
        writer.writerow(("TOTAL", files))
        writer.writerow(("Inline dumps", inline_files))
        writer.writerow(("Uncompressed dump size (B)", total_bytes))
    return result_data

def parse_profile_counts(profile_summary: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in profile_summary.splitlines():
        hit = re.match(r"^\s*(build-[^:]+):\s*(\d+)\s+raw profiles\s*$", line, re.I)
        if hit:
            counts[hit.group(1).lower()] = int(hit.group(2))
    return counts


def first_int(text: str, label_pattern: str) -> int | None:
    hit = re.search(label_pattern + r"\s*:\s*(\d+)", text, re.I | re.M)
    return int(hit.group(1)) if hit else None


def diagnostics_from_log(text: str) -> dict[str, int]:
    return {
        "coverage_mismatch": len(re.findall(r"\[-Wcoverage-mismatch\]", text, re.I)),
        "missing_profile": len(re.findall(r"\[-Wmissing-profile\]", text, re.I)),
        "profile_not_found": len(re.findall(r"profile count data file not found", text, re.I)),
        "profile_consistency_reports": len(re.findall(r"Profile consistency report:", text, re.I)),
        "profile_estimate_lines": len(re.findall(r"profile_estimate", text, re.I)),
        "fprofile_use_mentions": len(re.findall(r"(?<![\w-])-fprofile-use(?:\b|=)", text, re.I)),
        "fprofile_dir_mentions": len(re.findall(r"(?<![\w-])-fprofile-dir(?:\b|=)", text, re.I)),
        "fprofile_correction_mentions": len(re.findall(r"(?<![\w-])-fprofile-correction\b", text, re.I)),
        "lto_save_temps_mentions": len(re.findall(r"(?<![\w-])-save-temps\b", text, re.I)),
        "lto_report_mentions": len(re.findall(r"(?<![\w-])-flto-report\b", text, re.I)),
        "lto_ipa_dump_mentions": len(re.findall(r"(?<![\w-])-fdump-ipa-(?:all|inline-optimized-missed)\b", text, re.I)),
    }


def write_build_diagnostics(archive_path: Path, result: Path, modules: tuple[str, ...]) -> dict[str, dict]:
    rows: list[dict] = []
    result_dir = result / "build-pgo"
    result_dir.mkdir(parents=True, exist_ok=True)
    by_module: dict[str, dict] = {}

    with ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        for module in modules:
            log_name = BUILD_LOGS[module]
            text = read_zip_text(archive, log_name)
            exists = log_name in names
            diag = diagnostics_from_log(text) if text else diagnostics_from_log("")
            diag["module"] = module
            diag["log"] = log_name
            diag["present"] = 1 if exists else 0
            by_module[module] = diag
            rows.append(diag)

            selected = [line for line in text.splitlines() if PGO_DIAGNOSTIC_LINE.search(line)]
            if selected:
                (result_dir / f"{module}.txt").write_text("\n".join(selected) + "\n", encoding="utf-8")

    path = result / "build-diagnostics.csv"
    fields = (
        "module", "log", "present", "coverage_mismatch", "missing_profile",
        "profile_not_found", "profile_consistency_reports", "profile_estimate_lines",
        "fprofile_use_mentions", "fprofile_dir_mentions", "fprofile_correction_mentions",
        "lto_save_temps_mentions", "lto_report_mentions", "lto_ipa_dump_mentions",
    )
    with path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})
    return by_module


def copy_raw_summaries(archive_path: Path, result: Path) -> dict[str, str]:
    texts: dict[str, str] = {}
    raw_dir = result / "test-summaries"
    raw_dir.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive_path) as archive:
        for name in RAW_SUMMARY_FILES:
            text = read_zip_text(archive, name)
            texts[name] = text
            if text:
                (raw_dir / name).write_text(text, encoding="utf-8")
    return texts


def write_profile_csv(result: Path, profile_summary: str, modules: tuple[str, ...]) -> dict[str, int]:
    counts = parse_profile_counts(profile_summary)
    with (result / "profiles.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Module", "ProfileRoot", "GCDADuringTestBuild"))
        for module in modules:
            root = PROFILE_ROOTS[module]
            writer.writerow((module, root, counts.get(root.lower(), "")))
    return counts


def write_optimizer_summaries(
    result: Path,
    optimizer_results: dict[str, dict],
    final_lto_result: dict | None = None,
    *, modules: tuple[str, ...],
) -> None:
    phases = (
        "compilation", "build-probe", "probe-LTO", "helper-LTO", "LTO-final",
    )
    kinds = ("success", "failure", "note")
    fields = ["Module", "RecordArchive", "OptRecordFiles", "TotalRemarks", "UniqueDecisions"]
    for phase in phases:
        prefix = {
            "compilation": "Compilation",
            "build-probe": "BuildProbe",
            "probe-LTO": "ProbeLTO",
            "helper-LTO": "HelperLTO",
            "LTO-final": "FinalLTO",
        }[phase]
        fields.extend(f"{prefix}Raw{kind.title()}" for kind in kinds)

    with (result / "optimizer-summary.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(fields)
        for module in modules:
            data = optimizer_results[module]
            pk = {tuple(k.split("\t", 1)): v for k, v in data["phase_kind"].items()}
            row = [module, data["entry"], data["files"], data["remarks"], data["detailed"]]
            for phase in phases:
                for kind in kinds:
                    row.append(pk.get((phase, kind), 0) if phase != "LTO-final" else 0)
            writer.writerow(row)
        if final_lto_result:
            pk = {tuple(k.split("\t", 1)): v for k, v in final_lto_result["phase_kind"].items()}
            row = [
                "tor-final-link", FINAL_LTO_OPT_ARCHIVE,
                final_lto_result["files"], final_lto_result["remarks"],
                final_lto_result["detailed"],
            ]
            for phase in phases:
                for kind in kinds:
                    row.append(pk.get((phase, kind), 0) if phase == "LTO-final" else 0)
            writer.writerow(row)

    with (result / "component-lto-inventory.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Module", "Phase", "LinkTarget", "OptRecordFiles", "RawSuccess", "RawFailure", "RawNote"))
        for module in modules:
            data = optimizer_results[module]
            files = {tuple(k.split("\t", 1)): v for k, v in data["phase_target_files"].items()}
            kinds_map = {tuple(k.split("\t", 2)): v for k, v in data["phase_target_kind"].items()}
            for (phase, target), file_count in sorted(files.items()):
                writer.writerow((
                    module, phase, target, file_count,
                    kinds_map.get((phase, target, "success"), 0),
                    kinds_map.get((phase, target, "failure"), 0),
                    kinds_map.get((phase, target, "note"), 0),
                ))

    with (result / "optimizer-counts.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Module", "Phase", "Category", "Outcome", "Count"))
        for module in modules:
            data = optimizer_results[module]
            decoded = []
            for key, value in data["category_count"].items():
                phase, category, outcome = key.split("\t", 2)
                decoded.append((phase, category, outcome, value))
            for phase, category, outcome, value in sorted(decoded, key=lambda x: (x[0].casefold(), x[1].casefold(), x[2])):
                writer.writerow((module, phase, category, outcome, value))
        if final_lto_result:
            decoded = []
            for key, value in final_lto_result["category_count"].items():
                phase, category, outcome = key.split("\t", 2)
                decoded.append((phase, category, outcome, value))
            for phase, category, outcome, value in sorted(decoded, key=lambda x: (x[0].casefold(), x[1].casefold(), x[2])):
                writer.writerow(("tor-final-link", phase, category, outcome, value))

    with (result / "quality-counts.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Module", "Phase", "Quality", "Count"))
        for module in modules:
            data = optimizer_results[module]
            decoded = []
            for key, value in data["quality_count"].items():
                phase, quality = key.split("\t", 1)
                decoded.append((phase, quality, value))
            for phase, quality, value in sorted(decoded, key=lambda x: (x[0].casefold(), -x[2], x[1].casefold())):
                writer.writerow((module, phase, quality, value))
        if final_lto_result:
            decoded = []
            for key, value in final_lto_result["quality_count"].items():
                phase, quality = key.split("\t", 1)
                decoded.append((phase, quality, value))
            for phase, quality, value in sorted(decoded, key=lambda x: (x[0].casefold(), -x[2], x[1].casefold())):
                writer.writerow(("tor-final-link", phase, quality, value))


def write_module_summary(
    result: Path,
    profiles: dict[str, int],
    optimizer_results: dict[str, dict],
    build_diag: dict[str, dict],
    *, modules: tuple[str, ...],
) -> None:
    """One row per GCC-PGO module, with unavailable optimizer counts left blank."""
    path = result / "pgo-module-summary.csv"
    fields = (
        "Module", "ProfileRoot", "GCDADuringTestBuild",
        "BuildLog", "BuildLogPresent", "CoverageMismatch", "MissingProfile",
        "ProfileNotFound", "FprofileUseMentions", "OptRecordArchive",
        "OptRecordFiles", "OptimizerRemarks", "SelectedDecisions",
    )
    with path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for module in modules:
            root = PROFILE_ROOTS[module]
            diag = build_diag[module]
            opt = optimizer_results.get(module)
            writer.writerow({
                "Module": module,
                "ProfileRoot": root,
                "GCDADuringTestBuild": profiles.get(root.lower(), ""),
                "BuildLog": diag["log"],
                "BuildLogPresent": "yes" if diag["present"] else "no",
                "CoverageMismatch": diag["coverage_mismatch"],
                "MissingProfile": diag["missing_profile"],
                "ProfileNotFound": diag["profile_not_found"],
                "FprofileUseMentions": diag["fprofile_use_mentions"],
                "OptRecordArchive": "yes" if opt is not None else "unavailable",
                "OptRecordFiles": opt["files"] if opt is not None else "",
                "OptimizerRemarks": opt["remarks"] if opt is not None else "",
                "SelectedDecisions": opt["detailed"] if opt is not None else "",
            })


def write_summary(
    result: Path,
    archive_path: Path,
    instance: str,
    profiles: dict[str, int],
    optimizer_results: dict[str, dict],
    build_diag: dict[str, dict],
    raw: dict[str, str],
    final_lto_result: dict | None = None,
    ipa_result: dict | None = None,
    *, modules: tuple[str, ...],
) -> None:
    map_summary = raw.get("pgo-profile-map.log", "")
    input_summary = raw.get("pgo-profile-input.log", "")
    gcov_summary = raw.get("gcov-summary.txt", "")
    runtime = raw.get("runtime-validation.log", "")

    raw_profiles = first_int(map_summary, r"Raw profiles")
    mapped_profiles = first_int(map_summary, r"Mapped profiles")
    test_gcda = first_int(input_summary, r"GCDA count")
    coverage = first_int(gcov_summary, r"coverage-mismatch diagnostics")
    missing = first_int(gcov_summary, r"missing-profile diagnostics")
    not_found = first_int(gcov_summary, r"not-found profile lines")
    runtime_ok = any(
        marker in runtime
        for marker in (
            "PRODUCTION RUNTIME VALIDATION COMPLETED SUCCESSFULLY",
            "PRODUCTION RUNTIME/LINKAGE VALIDATION PASSED",
        )
    )

    lines: list[str] = []
    lines.append(f"{instance.upper()} test - PGO statistics (no comparison with nopgo)")
    lines.append("")
    lines.append(f"Input: {archive_path.name}")
    lines.append("Available optimizer records are analyzed from this TEST build; GCOV input is recorded separately.")
    lines.append("GCOV analysis (when enabled) reads separate GEN and GCDA inputs; their identity with TEST must be ensured.")
    lines.append("")
    lines.append("PGO profiles used during the TEST build:")
    total_profiles = 0
    for module in modules:
        root = PROFILE_ROOTS[module]
        value = profiles.get(root.lower())
        if value is None:
            lines.append(f"  {module:9} : unknown")
        else:
            total_profiles += value
            lines.append(f"  {module:9} : {value:5} .gcda")
    if total_profiles:
        lines.append(f"  {'TOTAL':9} : {total_profiles:5} .gcda")
    lines.append("")
    lines.append(f"Profile mapping: raw={raw_profiles if raw_profiles is not None else 'unknown'}, mapped={mapped_profiles if mapped_profiles is not None else 'unknown'}")
    lines.append(f"test PGO input: GCDA={test_gcda if test_gcda is not None else 'unknown'}")
    lines.append(f"Tor coverage-mismatch: {coverage if coverage is not None else 'unknown'}")
    lines.append(f"Tor missing-profile: {missing if missing is not None else 'unknown'}")
    lines.append(f"Tor profile-not-found: {not_found if not_found is not None else 'unknown'}")
    lines.append(f"Runtime validation: {'OK' if runtime_ok else 'unverified'}")
    lines.append("")
    lines.append("GCC optimizer records by component:")
    lines.append("  Compilation = optimizer records without LTRANS; includes translation-unit and IPA phases during object compilation.")
    lines.append("  Build-probe = CMake CompilerId and Autoconf/configure probes.")
    lines.append("  Probe-LTO = LTO links of build probes (e.g. generic a.ltrans).")
    lines.append("  Helper-LTO = LTO links of auxiliary programs (e.g. minigzip, xz, xzdec).")
    lines.append("  These component LTRANS records are not the final LTO of static libraries in production Tor.")
    for module in modules:
        data = optimizer_results.get(module)
        if data is None:
            lines.append(f"  {module:9} : optimizer records unavailable")
            continue
        pk = {tuple(k.split("\t", 1)): v for k, v in data["phase_kind"].items()}
        target_files = {tuple(k.split("\t", 1)): v for k, v in data["phase_target_files"].items()}
        probe_lto_files = sum(v for (phase, _target), v in target_files.items() if phase == "probe-LTO")
        helper_lto_files = sum(v for (phase, _target), v in target_files.items() if phase == "helper-LTO")
        lines.append(
            f"  {module:9} : {data['files']:5} opt-record files, {data['remarks']:8} remarks; "
            f"compilation raw success/failure={pk.get(('compilation','success'),0)}/{pk.get(('compilation','failure'),0)}, "
            f"probe-LTO files={probe_lto_files}, helper-LTO files={helper_lto_files}"
        )
    lines.append("")
    lines.append("Final whole-program LTO (final Tor link):")
    if final_lto_result:
        pk = {tuple(k.split("\t", 1)): v for k, v in final_lto_result["phase_kind"].items()}
        lines.append(
            f"  LTRANS JSON: {final_lto_result['files']} files, "
            f"{final_lto_result['remarks']} remarks, {final_lto_result['detailed']} selected decisions"
        )
        lines.append(
            f"  success={pk.get(('LTO-final', 'success'), 0)}, "
            f"failure={pk.get(('LTO-final', 'failure'), 0)}, note={pk.get(('LTO-final', 'note'), 0)}"
        )
    else:
        lines.append("  Not available (missing or incomplete final-LTO archives).")
    if ipa_result:
        stages = ", ".join(f"{key}={value}" for key, value in sorted(ipa_result["stage_counts"].items()))
        lines.append(
            f"  IPA dumps: {ipa_result['files']} files ({stages}), "
            f"inline dumps={ipa_result['inline_files']}, "
            f"uncompressed size={ipa_result['bytes']} B"
        )
    if ipa_result:
        lines.append("  Raw WPA/LTRANS dumps are preserved in lto/tor-lto-ipa-dumps.tar.gz.")
    else:
        lines.append("  WPA/LTRANS dumps are not available in this input ZIP.")
    if final_lto_result:
        lines.append("  Final LTO grouping uses location.file in LTRANS JSON; this is the remark location, not necessarily the owner of the optimized function.")
        lines.append("  Inline/fortify/system header remarks are grouped under system/toolchain and are not automatically attributed to OpenSSL or Tor.")
        lines.append("  optimizer/tor-final-lto-optimizations.csv includes the ModuleByLocation column.")
        lines.append("  final-lto-location-modules.csv contains raw remarks and unique decisions grouped by source location.")
        lines.append("  final-lto-location-decisions.csv and final-lto-location-files.csv break down unique success/failure records by location.")
        lines.append("  System headers are separate; unknown sources are not automatically attributed to Tor.")
    lines.append("")
    lines.append("Unavailable optimizer records are not evidence of zero optimizations.")
    lines.append("")
    lines.append("Build diagnostics by module (counts from captured build logs):")
    for module in modules:
        d = build_diag[module]
        lines.append(
            f"  {module:9} : coverage-mismatch={d['coverage_mismatch']}, "
            f"missing-profile={d['missing_profile']}, not-found={d['profile_not_found']}, "
            f"-fprofile-use={d['fprofile_use_mentions']}"
        )
    lines.append("")
    lines.append("Files in the statistics ZIP:")
    if (result / "profiles").exists():
        lines.append("  profiles/* - raw GCNO/GCDA, function and arc counters, compatibility inventory")
    lines.append("  pgo-module-summary.csv    - main PGO overview for Tor and all PGO libraries")
    lines.append("  profiles.csv              - GCDA count for each PGO module during the TEST build")
    lines.append("  build-diagnostics.csv     - PGO warnings and profile-use options in build logs")
    lines.append("  optimizer-summary.csv     - separate compilation, build probes, helper LTO and final Tor LTO")
    lines.append("  component-lto-inventory.csv - individual helper/probe LTO targets within component builds")
    lines.append("  optimizer-counts.csv      - inlining/vectorization/unrolling/specialization/profile by phase and outcome")
    lines.append("  quality-counts.csv        - GCC count.quality distribution")
    lines.append("  optimizer/*-optimizations.csv - individual TEST compiler decisions")
    if final_lto_result:
        lines.append("  optimizer/tor-final-lto-optimizations.csv - LTRANS decisions from the final Tor link")
        lines.append("  lto/tor-lto-opt-records.tar.gz - original machine-readable LTRANS JSON")
        lines.append("  lto-final-summary.csv - summary of machine-readable final LTO records")
        lines.append("  final-lto-location-modules.csv - final WPA/LTRANS remarks and unique decisions by source location")
        lines.append("  final-lto-location-decisions.csv - final decisions by location group/category/outcome")
        lines.append("  final-lto-location-files.csv - final decisions by source file")
    if ipa_result:
        lines.append("  lto/tor-lto-ipa-dumps.tar.gz - complete WPA/LTRANS IPA dumps including cross-module decisions")
        lines.append("  lto/ipa-dump-inventory.csv - IPA dump inventory by phase and pass")
    lines.append("  build-pgo/*.txt           - filtered PGO diagnostic lines from build logs")
    lines.append("  test-summaries/*         - original PGO/runtime summaries from the TEST ZIP")
    lines.append("")
    lines.append("Note: optimizer remark counts are not benchmarks and do not by themselves establish speedups.")

    (result / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")



def gcov_records(data, offset, endian):
    while offset + 4 <= len(data):
        tag = struct.unpack_from(endian+'I', data, offset)[0]
        if not tag: break
        tag, length = struct.unpack_from(endian+'Ii', data, offset)
        offset += 8
        size = max(0, length)
        if offset + size > len(data): raise ValueError('Truncated GCOV record')
        yield tag, length, data[offset:offset+size]
        offset += size


def gcov_parse(data, notes):
    magic = b'oncg' if notes else b'adcg'
    endian = '<' if data[:4] == magic else '>' if data[:4] == magic[::-1] else None
    if endian is None: raise ValueError('Invalid GCOV magic')
    version = data[4:8]
    # GCC 12+ byte-length format; explicitly reject older formats.
    v = version[::-1] if endian == '<' else version
    if v[:1] not in (b'B', b'C') or v[1:3] < b'20': raise ValueError('Unsupported GCOV version: '+repr(v))
    def string(buf, pos):
        n = struct.unpack_from(endian+'I',buf,pos)[0]; pos += 4
        if pos+n > len(buf): raise ValueError('Truncated GCOV string')
        return buf[pos:pos+n].rstrip(b'\0').decode('utf-8','replace'),pos+n
    offset=16
    if notes:
        _,offset=string(data,offset); offset+=4
    funcs={}; current=None; runs=None
    for tag,length,b in gcov_records(data,offset,endian):
        if tag==0xa1000000 and len(b)>=8: runs=struct.unpack_from(endian+'I',b)[0]
        if tag==0x01000000:
            current=None
            if len(b)<12: continue
            key=struct.unpack_from(endian+'III',b); current={'key':key,'arcs':None,'edges':[]}; funcs[key]=current
            if notes:
                current['name'],pos=string(b,12); pos+=4
                current['source'],pos=string(b,pos)
                current['line']=struct.unpack_from(endian+'I',b,pos)[0]
        elif current is not None and notes and tag==0x01430000:
            vals=struct.unpack(endian+'I'*(len(b)//4),b)
            current['edges'].extend((vals[0],vals[i],vals[i+1]) for i in range(1,len(vals),2))
        elif current is not None and not notes and tag==0x01a10000:
            if abs(length)%8: raise ValueError('Invalid arc counter length')
            current['arcs']=[0]*(-length//8) if length<0 else list(struct.unpack(endian+'Q'*(length//8),b))
    return version,funcs,runs


def profile_key(name,module,notes=False):
    name=name.replace('\\','/').lstrip('./').replace('#','/').lstrip('/')
    root=PROFILE_ROOTS[module]+'/'
    # Zstd CMake object paths contain a second build-zstd/ inside the object name.
    # GCNO archives are relative to /build-zstd; preserve that embedded path.
    if module == "zstd" and notes and name.startswith("zstd/"):
        pass
    elif root in name:
        name=name.split(root,1)[1]
    return root+name.rsplit('.',1)[0]


def resolve_gen_path(root, instance, gen_path):
    if gen_path is not None:
        return gen_path
    name = f'{instance}-gen-build-logs.zip'
    candidates = [
        directory / name
        for directory in (root, root / instance)
        if (directory / name).is_file()
    ]
    if len(candidates) > 1:
        raise ValueError('Multiple GEN inputs found: ' + ', '.join(map(str, candidates)) + '. Specify --gen.')
    return candidates[0] if candidates else root / f'{instance}-gen-build-logs.zip'


def has_gcda_input(path: Path) -> bool:
    return (path.is_file() and path.suffix.lower() == '.zip') or (
        path.is_dir() and any(p.is_file() for p in path.rglob('*.gcda'))
    )


def resolve_pgo_path(root: Path, instance: str, pgo_path: Path | None) -> Path:
    if pgo_path is not None:
        return pgo_path
    directory = root / instance
    if root.name.lower() == instance and not directory.is_dir():
        directory = root
    pgo = directory / 'pgo'
    archive = directory / f'{instance}PGO.zip'
    if has_gcda_input(pgo):
        return pgo
    return archive if archive.is_file() else pgo


def profile_analysis(result,gen,pgo,expected,modules):
    notes={}; data={}; rawnotes={}
    def read_notes_zip(z):
        for module in modules:
            matches=[n for n in z.namelist() if n.rsplit('/',1)[-1]==module+'-gcno.tar.gz']
            if len(matches)!=1: raise ValueError(f'GCNO archive missing/ambiguous: {module}')
            blob=z.read(matches[0]); rawnotes[module]=blob
            with tarfile.open(fileobj=io.BytesIO(blob),mode='r:gz') as t:
                for m in t:
                    if m.isfile() and m.name.endswith('.gcno'):
                        key=profile_key(m.name,module,True)
                        if key in notes: raise ValueError('Duplicate GCNO: '+key)
                        notes[key]=t.extractfile(m).read()
    with ZipFile(gen) as z:
        gen_audit = read_build_audit(z, result, 'GEN')
        basenames = {n.rsplit('/',1)[-1] for n in z.namelist()}
        missing = [m+'-gcno.tar.gz' for m in modules if m+'-gcno.tar.gz' not in basenames]
        if missing:
            return gen_audit, 'skipped; missing GEN notes: ' + ', '.join(missing)
        read_notes_zip(z)
    dest=result/'profiles'; dest.mkdir()
    def add(name,b):
        normalized=name.replace('\\','/').replace('#','/')
        for module in modules:
            if PROFILE_ROOTS[module]+'/' in normalized:
                key=profile_key(normalized,module)
                if key in data: raise ValueError('Duplicate GCDA: '+key)
                data[key]=b; return
        raise ValueError('Unknown GCDA root: '+name)
    if pgo.is_dir():
        for f in pgo.rglob('*.gcda'): add(f.relative_to(pgo).as_posix(),f.read_bytes())
    elif pgo.suffix.lower()=='.zip':
        with ZipFile(pgo) as z:
            for n in z.namelist():
                if n.endswith('.gcda'): add(n,z.read(n))
    else:
        raise ValueError(f'GCDA input must be a directory or ZIP: {pgo}')
    if not data:
        raise ValueError(f'No GCDA files in {pgo}')
    for module,blob in rawnotes.items(): (dest/(module+'-gcno.tar.gz')).write_bytes(blob)
    with ZipFile(dest/'gcda.zip','w',ZIP_DEFLATED) as z:
        for key,b in sorted(data.items()): z.writestr(key+'.gcda',b)
    counts=Counter(); module_counts=Counter()
    with (dest/'profile-inventory.csv').open('w',newline='',encoding='utf-8-sig') as f, (dest/'function-counters.csv').open('w',newline='',encoding='utf-8-sig') as g, (dest/'arc-counters.csv').open('w',newline='',encoding='utf-8-sig') as h:
        w=csv.writer(f); q=csv.writer(g); a=csv.writer(h)
        w.writerow(['Object','Status','Runs','MatchedFunctions','UnmatchedFunctions','GCDA_SHA256','GCNO_SHA256'])
        q.writerow(['Object','Function','Source','Line','Ident','Runs','ArcCounters','NonzeroArcCounters','ArcSum','EntryCount','Status'])
        a.writerow(['Object','Function','Ident','CounterIndex','FromBlock','ToBlock','Count'])
        for key,b in sorted(data.items()):
            module=key.split('/')[0]; module_counts[module]+=1
            nv=notes.get(key); dv,df,runs=gcov_parse(b,False); nf={}; status='NO_GCNO'
            if nv is not None:
                ver,nf,_=gcov_parse(nv,True); status='MATCH' if ver==dv else 'VERSION_MISMATCH'
                if ver!=dv: nf={}
            matched=unmatched=0
            for ident,d in df.items():
                arcs=d['arcs']; n=nf.get(ident)
                if arcs is None: continue
                edges=[e for e in n['edges'] if not e[2]&1] if n else []
                ok=n is not None and len(edges)==len(arcs)
                if ok: matched+=1
                else: unmatched+=1
                name=n['name'] if ok else ''; entry=''
                if ok:
                    outgoing=[e for e in n['edges'] if e[0]==0]
                    if outgoing and all(not e[2]&1 for e in outgoing): entry=sum(c for e,c in zip(edges,arcs) if e[0]==0)
                q.writerow([key,name,n['source'] if ok else '',n['line'] if ok else '',ident[0],runs,len(arcs),sum(c!=0 for c in arcs),sum(arcs),entry,'MATCH' if ok else 'UNMATCHED'])
                for i,c in enumerate(arcs):
                    e=edges[i] if ok else ('','',0); a.writerow([key,name,ident[0],i,e[0],e[1],c])
            if status=='MATCH' and unmatched: status='PARTIAL'
            counts[status]+=1
            w.writerow([key,status,runs,matched,unmatched,hashlib.sha256(b).hexdigest(),hashlib.sha256(nv).hexdigest() if nv else ''])
        for key in sorted(notes.keys()-data.keys()): w.writerow([key,'NO_GCDA','','','', '',hashlib.sha256(notes[key]).hexdigest()])
    lines=[f'GEN: {gen}',f'GCDA: {pgo}',f'GCNO objects: {len(notes)}',f'GCDA objects: {len(data)}',str(dict(counts)),'GCDA identity with TEST is not proven by counts alone; use the exact saved TEST input.','Function matching: version + ident + line checksum + CFG checksum + arc count. Stamp intentionally not required for merged profiles.','ArcSum is not function calls. EntryCount only where all entry arcs are directly counted; blank otherwise.','NO_GCDA notes may belong to unused code or helper programs.']
    for module in modules:
        k=PROFILE_ROOTS[module]; lines.append(f'{module}: GCDA={module_counts[k]}, TEST expected={expected.get(k)}')
        if module_counts[k]!=expected.get(k): lines.append('WARNING: input count differs from TEST')
    (dest/'profile-validation.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('GCOV profile analysis:',dict(counts),flush=True)
    return gen_audit, 'completed'


# Audit schemas are produced by the GEN/FINAL Dockerfiles. Keep evidence sources
# separate: compile-db is a plan, verbose-log is an observed command line.
AUDIT_COMPONENTS = (*BASE_MODULES, 'glibc')
AUDIT_FLAGS = ('Optimization', 'March', 'Mtune', 'LTO', 'PGO_last_seen',
               'ProfileDir', 'ProfileUpdate', 'StackProtector', 'StackClash',
               'CFProtection', 'AutoVarInit', 'Fortify', 'Export')
AUDIT_COMMAND_KEY = ('Component', 'Evidence', 'Kind', 'Scope', 'Source', 'Output')
AUDIT_SCHEMAS = {
    'compiler-flags.tsv': ('Component', 'Evidence', 'Location', 'Kind', 'Scope', 'Source', 'Output', *AUDIT_FLAGS),
    'compiler-commands.tsv': ('Component', 'Evidence', 'Location', 'Kind', 'Scope', 'Source', 'Output', 'Command'),
    'flag-conflicts.txt': ('Component', 'Location', 'Finding', 'Group', 'Evidence'),
    'compiler-summary.tsv': ('Component', 'CompileCommands', 'LinkCommands', 'Evidence', 'Status'),
    'linked-libraries.tsv': ('Library', 'ExpectedPath', 'Status', 'ObservedPaths'),
    'linker-inputs.tsv': ('Path', 'MapLoad', 'MemberReference'),
}
AUDIT_OPTIONAL_SCHEMAS = {
    'compiler-extra-flags.tsv': ('Component', 'Evidence', 'Location', 'Kind', 'Scope', 'Source', 'Output', 'Group', 'OrderedValues'),
    'zlib-config.tsv': ('Option', 'Type', 'Value', 'Status'),
}
AUDIT_RAW = ('audit-summary.txt', 'tor-link.map', 'tor-link-trace.log',
             'zlib-compile-commands.json', 'zstd-compile-commands.json', *AUDIT_SCHEMAS, *AUDIT_OPTIONAL_SCHEMAS)


def audit_csv(path, header, rows):
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerow(header)
        writer.writerows(rows)


# Source identities are recorded by the build logs themselves. Requested
# revisions alone are not substituted for missing checkout evidence.
SOURCE_LOGS = {**BUILD_LOGS, 'tor': 'tor-source.log',
               'glibc': 'glibc-build.log', 'webtunnel': 'webtunnel-source.log'}


def audit_source_revisions(archive):
    out = {}
    for component, name in SOURCE_LOGS.items():
        log = read_zip_text(archive, name)
        candidates = []
        # Actual checkout, explicitly recorded COMMIT / BUILD-INFO, or the
        # WebTunnel commit block. Do not infer identity from a fetch request.
        patterns = [r'(?im)^[ \t]*(?:Actual commit|(?:[A-Z]+_)?COMMIT)[ \t]*(?::|=|[ \t])[ \t]*([0-9a-f]{40})[ \t]*$',
                    r'(?im)^WebTunnel commit:[ \t]*(?:\r?\n[ \t]*)?([0-9a-f]{40})[ \t]*$']
        for pattern in patterns:
            for m in re.finditer(pattern, log):
                candidates.append((m.group(1).lower(), name + ':' + str(log.count('\n', 0, m.start()) + 1)))
        hashes = sorted({h for h, _ in candidates})
        refs = sorted(set(re.findall(r'(?im)^(?:Ref|Requested ref|Requested commit/branch)\s*[:=]\s*(\S+)[ \t]*$', log)))
        if component == 'tcmalloc':
            refs.extend(re.findall(r'(?m)^REF[ \t]+(\S+)[ \t]*$', log))
        out[component] = (','.join(hashes), 'OBSERVED' if len(hashes) == 1 else 'CONFLICTING_EVIDENCE' if hashes else 'NOT_OBSERVED',
                          ','.join(sorted(set(refs))), '; '.join(sorted({loc for _, loc in candidates})))
    return out


def read_build_audit(archive, result, phase):
    """Preserve the producer's evidence, never turn missing data into a PASS."""
    dest = result / 'audit' / phase.lower()
    entries = {}
    for item in archive.infolist():
        name = item.filename.removeprefix('./')
        if name.startswith('audit/') and not item.is_dir():
            base = name.removeprefix('audit/')
            if base in AUDIT_RAW:
                if base in entries:
                    raise ValueError(f'{phase}: duplicate audit entry {base}')
                entries[base] = item
    data = {'phase': phase, 'status': 'ABSENT', 'tables': {}, 'issues': [], 'inventory': []}
    if entries:
        dest.mkdir(parents=True, exist_ok=True)
    extension_summary = archive.read(entries['audit-summary.txt']).decode('utf-8', errors='replace') if 'audit-summary.txt' in entries else ''
    extensions_expected = bool(re.search(r'^Audit extensions: (?:2|3)$', extension_summary, re.M))
    schemas = {**AUDIT_SCHEMAS, **AUDIT_OPTIONAL_SCHEMAS}
    for name in AUDIT_RAW:
        item = entries.get(name)
        if item is None:
            legacy_optional = name in AUDIT_OPTIONAL_SCHEMAS and not extensions_expected
            data['inventory'].append((phase, name, 'NOT_AVAILABLE_LEGACY' if legacy_optional and entries else 'MISSING', ''))
            if entries and not legacy_optional: data['issues'].append(f'missing: {name}')
            continue
        with archive.open(item) as src, (dest / name).open('wb') as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        status = 'PRESENT' if item.file_size else 'EMPTY'
        if name in schemas:
            try:
                with (dest / name).open(encoding='utf-8-sig', newline='') as f:
                    reader = csv.DictReader(f, delimiter='\t', strict=True)
                    if tuple(reader.fieldnames or ()) != schemas[name]:
                        raise ValueError('unexpected header')
                    rows = list(reader)
                    if any(None in row or None in row.values() for row in rows):
                        raise ValueError('invalid column count')
                data['tables'][name] = rows
                status = 'PARSED'
                if not rows and name != 'flag-conflicts.txt':
                    status = 'NO_ROWS'
            except (ValueError, csv.Error, UnicodeError) as exc:
                status = 'INVALID'
                data['issues'].append(f'{name}: {exc}')
        elif name.endswith('.json') and item.file_size:
            try:
                doc = jloads((dest / name).read_bytes())
                if not isinstance(doc, list) or not all(isinstance(r, dict) for r in doc):
                    raise ValueError('expected CMake command array')
                status = 'PARSED' if doc else 'NO_ROWS'
            except (ValueError, UnicodeError) as exc:
                status = 'INVALID'
                data['issues'].append(f'{name}: {exc}')
        if status in ('EMPTY', 'NO_ROWS'):
            data['issues'].append(f'{name}: {status}')
        data['inventory'].append((phase, name, status, item.file_size))
    summary = ''
    if entries:
        summary = (dest / 'audit-summary.txt').read_text(errors='replace') if 'audit-summary.txt' in entries else ''
        if not re.search(r'^Phase:\s*' + ('FINAL' if phase == 'TEST' else 'GEN') + r'\s*$', summary, re.M):
            data['issues'].append('missing or unexpected producer phase')
        if 'audit parser failed' in summary.lower():
            data['issues'].append('producer audit parser failed')
        data['status'] = 'PARTIAL' if data['issues'] else 'PRESENT'
    data['producer'], data['component_coverage'] = audit_producer_info(summary, bool(entries))
    if data['producer'] == 'UNSUPPORTED_FORMAT':
        data['issues'].append('unsupported audit format')
        data['status'] = 'UNSUPPORTED_FORMAT'
    # Refine historical scope from captured commands; never rewrite raw TSVs.
    scope_by_key = {}
    for r in data['tables'].get('compiler-commands.tsv', []):
        if r['Component'] != 'glibc':
            continue
        command = r['Command']
        scope = ('probe/test' if re.search(r'(?<!\S)-D(?:\s+)?MODULE_NAME=testsuite(?:_internal)?(?!\S)', command)
                 else 'auxiliary' if r['Scope'] != 'probe/test' and re.search(r'(?:^|/)support/', r['Output'])
                 and re.search(r'(?<!\S)-D(?:\s+)?MODULE_NAME=libsupport(?!\S)', command)
                 else None)
        if scope:
            key = (r['Component'], r['Evidence'], r['Location'], r['Kind'], r['Source'], r['Output'])
            scope_by_key[key] = scope
    for table_name in ('compiler-flags.tsv', 'compiler-commands.tsv', 'compiler-extra-flags.tsv'):
        for r in data['tables'].get(table_name, []):
            key = (r['Component'], r['Evidence'], r['Location'], r['Kind'], r['Source'], r['Output'])
            if key in scope_by_key:
                r['Scope'] = scope_by_key[key]
    data['runtime_text'] = read_zip_text(archive, 'runtime-validation.log')
    data['zlib_text'] = read_zip_text(archive, 'zlib-build.log')
    data['source_revisions'] = audit_source_revisions(archive)
    return data



def audit_scope(row):
    """Keep the original producer scope, with narrow test-name refinements."""
    scope = row['Scope']
    if scope != 'build':
        return scope
    paths = (row['Source'], row['Output'])
    if row['Component'] == 'glibc' and any(
        re.search(r'(?:^|/)tst-[^/]+', path) for path in paths
    ):
        return 'probe/test'
    if row['Component'] == 'tcmalloc' and any(
        re.search(r'(?:^|/)[^/]*unittest(?:[-._/]|$)', path) for path in paths
    ):
        return 'probe/test'
    return scope


def audit_pair_key(row):
    return (row['Component'], row['Evidence'], row['Kind'], audit_scope(row),
            row['Source'], row['Output'])


def audit_difference_class(flag, gen, test):
    gv, tv = gen[flag], test[flag]
    transition = (gen['PGO_last_seen'].split('=', 1)[0] == '-fprofile-generate'
                  and test['PGO_last_seen'].split('=', 1)[0] == '-fprofile-use')
    if transition:
        if flag == 'PGO_last_seen':
            return 'EXPECTED_PGO_TRANSITION'
        # Only the actual known project transition, not arbitrary directory
        # or counter-update changes.
        if flag == 'ProfileDir' and not gv and tv == '-fprofile-dir=/var/lib/tor/pgo':
            return 'EXPECTED_PGO_TRANSITION'
        if flag == 'ProfileUpdate' and gv == '-fprofile-update=atomic' and not tv:
            return 'EXPECTED_PGO_TRANSITION'
    if not gv or not tv:
        return 'NOT_RECORDED_ON_ONE_SIDE'
    return 'REVIEW_DIFFERENCE'


def audit_producer_info(summary, present):
    """Infer the producer format from explicit summary fields, not file dates."""
    if not present:
        return 'ABSENT', {}
    if 'observed_compile=' in summary and 'object_inventory=' in summary:
        version = 'EXTENDED_COVERAGE'
    else:
        return 'UNSUPPORTED_FORMAT', {}
    components = {}
    for line in summary.splitlines():
        match = re.match(r'^(\w+): compile=(\d+), link=(\d+), (.*), ([A-Z_]+)$', line)
        if not match or match[1] not in AUDIT_COMPONENTS:
            continue
        fields = dict(re.findall(r'(\w+)=(\w+)', match[4]))
        components[match[1]] = {
            'status': match[5],
            **{key: fields.get(key, '') for key in (
                'observed_compile', 'planned_compile', 'log_candidates',
                'rejected', 'other', 'observed_outputs', 'object_inventory',
                'object_matched', 'unresolved_responses', 'auxiliary_objects')},
        }
    return version, components


GLIBC_LINK_NAMES = (
    'libc.so', 'libc.so.6', 'libm.so', 'libm.so.6', 'libc_nonshared.a',
    'ld-linux-x86-64.so.2', 'Scrt1.o', 'crt1.o', 'crti.o', 'crtn.o',
)
GCC_LINK_NAMES = ('crtbeginS.o', 'crtendS.o', 'crtbegin.o', 'crtend.o', 'crtbeginT.o',
                  'libgcc.a', 'libgcc_eh.a', 'libgcc_s.so', 'libgcc_s.so.1')


def audit_glibc_rows(build):
    """Report linker inputs and runtime evidence separately.

    A map LOAD is not proof of retained machine code. A referenced archive
    member may have been eliminated by LTO or section garbage collection.
    Runtime evidence comes only from the Tor linkage subsection.
    """
    phase = build['phase']
    inputs = (build['tables'].get('linker-inputs.tsv')
              if build.get('producer') == 'EXTENDED_COVERAGE' else None)
    if inputs is not None:
        for name in GLIBC_LINK_NAMES:
            matched = [r for r in inputs if r['Path'].rsplit('/', 1)[-1] == name
                       and (r['MapLoad'] == '1' or r['MemberReference'] == '1')]
            paths = sorted({r['Path'] for r in matched})
            custom = any(p.startswith('/opt/glibc/') for p in paths)
            other = any(not p.startswith('/opt/glibc/') for p in paths)
            status = ('MIXED_LINK_INPUTS' if custom and other else
                      'CUSTOM_LINK_INPUT' if custom else
                      'OTHER_LINK_INPUT' if other else 'NOT_OBSERVED')
            if name == 'crt1.o' and not paths:
                pie_link = any(r.get('Scope') == 'final-tor' and re.search(r'(?<!\S)-pie(?!\S)', r.get('Command', '')) for r in build['tables'].get('compiler-commands.tsv', []))
                if pie_link and any(r['Path'].rsplit('/', 1)[-1] == 'Scrt1.o' and r['MapLoad'] == '1' for r in inputs):
                    status = 'NOT_APPLICABLE'
            yield (phase, 'link', name, status, ','.join(paths),
                   'yes' if any(r['MemberReference'] == '1' for r in matched) else 'no',
                   'linker-inputs.tsv')
    else:
        for name in GLIBC_LINK_NAMES:
            yield (phase, 'link', name, 'NOT_AVAILABLE', '', '', '')
    runtime = build.get('runtime_text', '') if build.get('producer') == 'EXTENDED_COVERAGE' else ''
    # Do not infer the actual loader from the RHS of an ldd alias.
    section = re.search(r'^Tor runtime linkage:\s*\n(.*?)(?:\n\s*\n|\Z)', runtime, re.M | re.S)
    linkage = section[1] if section else ''
    for name in ('libc.so.6', 'libm.so.6'):
        hit = re.search(r'^\s*' + re.escape(name) + r'\s*=>\s*(\S+)', linkage, re.M)
        path = hit[1] if hit else ''
        status = ('CUSTOM_RUNTIME' if path.startswith('/opt/glibc/') else
                  'OTHER_RUNTIME' if path and path != 'not' else
                  'NOT_RESOLVED' if path == 'not' else 'NOT_AVAILABLE')
        yield (phase, 'runtime', name, status, path, '',
               'runtime-validation.log' if hit else '')


def audit_gcc_rows(build):
    inputs = build.get('tables', {}).get('linker-inputs.tsv')
    pie_link = any(r.get('Scope') == 'final-tor' and re.search(r'(?<!\S)-pie(?!\S)', r.get('Command', ''))
                   for r in build.get('tables', {}).get('compiler-commands.tsv', []))
    loaded_names = {r['Path'].rsplit('/', 1)[-1] for r in (inputs or []) if r['MapLoad'] == '1'}
    unused_crt_alternatives = {'crtbegin.o': 'crtbeginS.o', 'crtbeginT.o': 'crtbeginS.o', 'crtend.o': 'crtendS.o'}
    for name in GCC_LINK_NAMES:
        matched = [r for r in (inputs or []) if r['Path'].rsplit('/', 1)[-1] == name
                   and (r['MapLoad'] == '1' or r['MemberReference'] == '1')]
        paths = sorted({r['Path'] for r in matched})
        status = ('NOT_AVAILABLE' if inputs is None else 'NOT_OBSERVED' if not paths else
                  'GCC_TOOLCHAIN_LINK_INPUT' if all(p.startswith('/usr/lib/gcc/') for p in paths) else 'OTHER_LINK_INPUT_REVIEW')
        if status == 'NOT_OBSERVED' and pie_link and unused_crt_alternatives.get(name) in loaded_names:
            status = 'NOT_APPLICABLE'
        yield (build['phase'], name, status, ','.join(paths),
               'yes' if any(r['MemberReference'] == '1' for r in matched) else 'no' if inputs is not None else '')


def audit_unwinder_row(build):
    runtime = build.get('runtime_text', '')
    def field(name):
        match = re.search(r'^' + re.escape(name) + r' (.*)$', runtime, re.M)
        return match[1].strip() if match else ''
    path = field('Loaded GCC shared unwinder:')
    sha = field('LIBGCC_SHA256')
    verified = bool(re.fullmatch(r'[0-9a-fA-F]{64}', sha) and
                    re.search(r'^/opt/glibc/lib/libgcc_s\.so\.1: OK$', runtime, re.M))
    validated = bool(re.search(r'^GCC shared unwinder runtime validation: PASS$', runtime, re.M))
    status = ('CUSTOM_RUNTIME' if path == '/opt/glibc/lib/libgcc_s.so.1' and validated else
              'REVIEW_RUNTIME' if path else 'NOT_AVAILABLE')
    return (build['phase'], field('GCC_VERSION'), field('GCC_SOURCE'), field('LIBGCC_SOURCE'),
            field('LIBGCC_FILE'), sha, 'VERIFIED_BY_BUILD' if verified else 'NOT_VERIFIED',
            path, status, 'PASS' if validated else 'NOT_CONFIRMED')


def audit_zlib_rows(build):
    # Prefer producer's actual CMake cache evidence; for historical logs use
    # the cache lines already present in zlib-build.log. No default inference.
    keys = ('ZLIB_COMPAT', 'WITH_OPTIM', 'WITH_NATIVE_INSTRUCTIONS', 'NATIVE_ARCH_OVERRIDE', 'WITH_RUNTIME_CPU_DETECTION', 'WITH_SSE2', 'WITH_SSSE3', 'WITH_SSE41', 'WITH_SSE42', 'WITH_PCLMULQDQ', 'WITH_AVX2', 'WITH_AVX2VNNI', 'WITH_AVX512', 'WITH_AVX512VNNI', 'WITH_VPCLMULQDQ', 'WITH_ALL_FALLBACKS', 'BUILD_TESTING')
    table = build.get('tables', {}).get('zlib-config.tsv')
    if table is not None:
        values = {r['Option']: (r['Type'], r['Value'], r['Status']) for r in table}
    else:
        values = {k: (t, v, 'OBSERVED') for k, t, v in
                  re.findall(r'^([A-Z0-9_]+):([^=\n]+)=(.*)$', build.get('zlib_text', ''), re.M) if k in keys}
    return {k: values.get(k, ('', '', 'NOT_OBSERVED')) for k in keys}


def audit_object_key(row):
    """Exact identity across evidence sources; never guess missing paths."""
    if row['Kind'] != 'compile' or not row['Source'] or not row['Output']:
        return None
    return (row['Component'], audit_scope(row), row['Source'], row['Output'])


def write_extended_audit(dest, builds, table, indices, comparable):
    missing = ('', 'NOT_OBSERVED', '', '')
    ga, tb = (b.get('source_revisions', {}) for b in builds)
    revision_rows = []
    for component in SOURCE_LOGS:
        g, t = ga.get(component, missing), tb.get(component, missing)
        status = ('MATCH' if g[0] == t[0] else 'REVIEW_DIFFERENCE') if g[1] == t[1] == 'OBSERVED' else (
            'CONFLICTING_EVIDENCE' if 'CONFLICTING_EVIDENCE' in (g[1], t[1]) else 'NOT_AVAILABLE')
        revision_rows.append((component, *g, *t, status))
    audit_csv(dest / 'source-revisions.csv',
              ('Component', 'GENCommit', 'GENStatus', 'GENRef', 'GENEvidence', 'TESTCommit', 'TESTStatus', 'TESTRef', 'TESTEvidence', 'Comparison'), revision_rows)

    objects, object_counts, finding_rows, finding_counts, multiarch, multiarch_counts = [], [], [], [], [], []
    for b in builds:
        phase = b['phase']
        cmd_rows = table(b, 'compiler-flags.tsv')
        by_loc, by_obj = {}, {}
        unresolved = Counter()
        for r in cmd_rows:
            by_loc.setdefault((r['Component'], r['Location']), []).append(r)
            if r['Kind'] != 'compile':
                continue
            key = audit_object_key(r)
            if key is None:
                unresolved[(r['Component'], audit_scope(r))] += 1
                continue
            by_obj.setdefault(key, []).append(r)
        groups = sorted({key[:2] for key in by_obj} | unresolved.keys())
        for comp, scope in groups:
            subset = [rows for key, rows in by_obj.items() if key[:2] == (comp, scope)]
            observed = sum(any(r['Evidence'] == 'verbose-log' for r in rows) for rows in subset)
            planned = sum(any(r['Evidence'] == 'compile-db' for r in rows) for rows in subset)
            both = sum({'verbose-log', 'compile-db'} <= {r['Evidence'] for r in rows} for rows in subset)
            object_counts.append((phase, comp, scope, len(subset), observed, planned, both, sum(map(len, subset)), unresolved[(comp, scope)]))
        for key, rows in sorted(by_obj.items()):
            evidence = Counter(r['Evidence'] for r in rows)
            objects.append((phase, *key, evidence['verbose-log'], evidence['compile-db'], len(rows),
                            'REPEATED_EVIDENCE' if any(n > 1 for n in evidence.values()) else 'BOTH' if len(evidence) > 1 else 'SINGLE_SOURCE',
                            '; '.join(sorted({r['Location'] for r in rows}))))

        # Count original findings as evidence; deduplicate only exact object,
        # finding, flag group and detail. Keep linker/unresolved findings visible.
        fgroups = {}
        for r in table(b, 'flag-conflicts.txt'):
            candidates = by_loc.get((r['Component'], r['Location']), [])
            key = audit_object_key(candidates[0]) if len(candidates) == 1 else None
            g = (r['Component'], r['Finding'], r['Group'])
            status = 'OBJECT' if key else 'NON_OBJECT_OR_UNRESOLVED'
            identity = (key[1], key[2], key[3]) if key else ('', '', '')
            # Never merge unidentified findings merely because their text agrees.
            k = (*g, status, *identity, r['Evidence'], '' if key else r['Location'])
            fgroups.setdefault(k, []).append(r['Location'])
        totals = {}
        for k, locations in sorted(fgroups.items()):
            comp, finding, group, status, scope, source, output, detail, _ = k
            finding_rows.append((phase, comp, finding, group, status, scope, source, output, detail, len(locations), '; '.join(sorted(set(locations)))))
            t = totals.setdefault(k[:3], [0, set(), 0, 0])
            t[0] += len(locations)
            if status == 'OBJECT':
                t[1].add((scope, source, output))
                t[2] += 1
            else:
                t[3] += len(locations)
        for (comp, finding, group), (raw, affected, unique_findings, unresolved_count) in sorted(totals.items()):
            finding_counts.append((phase, comp, finding, group, raw, len(affected), unique_findings, unresolved_count))

        # Multiarch source paths are evidence of an implementation family,
        # not proof that the runtime resolver selects or avoids this object.
        extras = {}
        for r in table(b, 'compiler-extra-flags.tsv'):
            if r['Component'] == 'glibc' and r['Kind'] == 'compile' and r['Group'].startswith('ISA:'):
                try:
                    values = json.loads(r['OrderedValues'])
                except (ValueError, TypeError):
                    continue
                if isinstance(values, list) and all(isinstance(v, str) for v in values):
                    extras.setdefault((r['Evidence'], r['Location'], r['Source'], r['Output']), {})[r['Group']] = values
        counts = {}
        for r in cmd_rows:
            if r['Component'] != 'glibc' or r['Kind'] != 'compile':
                continue
            key = (r['Evidence'], r['Location'], r['Source'], r['Output'])
            opts = extras.get(key, {})
            enabled = sorted(v[-1] for v in opts.values() if v and v[-1].startswith('-m') and not v[-1].startswith('-mno-'))
            # This is deliberately a monitored list, not an exhaustive CPUID validator.
            newer = [v for v in enabled if re.fullmatch(r'-m(?:avx[\w.]*|fma4?|f16c|bmi2?|adx|vaes|vpclmulqdq|sha|gfni|amx[\w-]*|avx10[\w.]*|apxf)', v)]
            is_multi = bool(re.search(r'(?:^|/)multiarch/', r['Source'].replace('\\', '/')))
            if not (is_multi or newer):
                continue
            scope = audit_scope(r)
            if scope == 'probe/test':
                classification = 'TEST_EXPLICIT_NEWER_ISA' if newer else 'TEST_MULTIARCH_SOURCE'
            elif is_multi:
                classification = 'MULTIARCH_EXPLICIT_NEWER_ISA' if newer else 'MULTIARCH_SOURCE'
            else:
                classification = 'REVIEW_NEWER_ISA_OUTSIDE_MULTIARCH'
            multiarch.append((phase, r['Evidence'], r['Location'], audit_scope(r), r['Source'], r['Output'], classification,
                              '; '.join(enabled), '; '.join(newer)))
            c = counts.setdefault(classification, [0, set()]); c[0] += 1
            if audit_object_key(r): c[1].add(audit_object_key(r))
        for classification, (raw, unique) in sorted(counts.items()):
            multiarch_counts.append((phase, classification, raw, len(unique)))

    audit_csv(dest / 'compiler-objects.csv', ('Phase', 'Component', 'Scope', 'Source', 'Output', 'ObservedCommands', 'PlannedCommands', 'EvidenceRows', 'EvidenceStatus', 'Locations'), objects)
    audit_csv(dest / 'compiler-object-counts.csv', ('Phase', 'Component', 'Scope', 'UniqueCapturedObjects', 'ObservedObjects', 'PlannedObjects', 'BothEvidenceObjects', 'IdentifiedCommands', 'UnidentifiedCommands'), object_counts)
    audit_csv(dest / 'finding-objects.csv', ('Phase', 'Component', 'Finding', 'Group', 'IdentityStatus', 'Scope', 'Source', 'Output', 'Detail', 'EvidenceRows', 'Locations'), finding_rows)
    audit_csv(dest / 'finding-object-counts.csv', ('Phase', 'Component', 'Finding', 'Group', 'EvidenceRows', 'UniqueAffectedObjects', 'UniqueObjectFindings', 'NonObjectOrUnresolvedRows'), finding_counts)
    audit_csv(dest / 'glibc-multiarch.csv', ('Phase', 'Evidence', 'Location', 'Scope', 'Source', 'Output', 'Classification', 'ExplicitEnabledISA', 'MonitoredNewerISA'), multiarch)
    audit_csv(dest / 'glibc-multiarch-counts.csv', ('Phase', 'Classification', 'EvidenceRows', 'UniqueCapturedObjects'), multiarch_counts)

    # Preserve exact unmatched/ambiguous command identities, including real
    # source changes; do not make a revision difference an automatic exemption.
    a, b = indices
    def unmatched_rows():
        if not comparable:
            return
        for key in sorted(a.keys() | b.keys()):
            g, t = a.get(key, []), b.get(key, [])
            if len(g) == len(t) == 1:
                continue
            status = 'AMBIGUOUS' if len(g) > 1 or len(t) > 1 else 'GEN_ONLY' if g else 'TEST_ONLY'
            yield (*key, status, len(g), len(t), '; '.join(r['Location'] for r in g), '; '.join(r['Location'] for r in t))
    audit_csv(dest / 'gen-test-unmatched-commands.csv', (*AUDIT_COMMAND_KEY, 'Status', 'GENCommands', 'TESTCommands', 'GENLocations', 'TESTLocations'), unmatched_rows())
    return revision_rows, multiarch_counts


def write_audit_statistics(result, gen, test):
    dest = result / 'audit'
    dest.mkdir(exist_ok=True)
    builds = (gen, test)
    audit_csv(dest / 'inventory.csv', ('Phase', 'File', 'Status', 'Bytes'),
              (row for b in builds for row in b['inventory']))
    def table(b, name):
        return b['tables'].get(name, []) if b.get('producer') == 'EXTENDED_COVERAGE' else []
    for name, output in [('compiler-summary.tsv', 'compiler-summary.csv'),
                         ('linked-libraries.tsv', 'linked-libraries.csv'),
                         ('linker-inputs.tsv', 'linker-inputs.csv'),
                         ('flag-conflicts.txt', 'flag-findings.csv')]:
        header = AUDIT_SCHEMAS[name]
        audit_csv(dest / output, ('Phase', *header),
                  ((b['phase'], *(r[k] for k in header)) for b in builds for r in table(b, name)))

    distributions = Counter()
    coverage = Counter()
    findings = Counter()
    indices = []
    for b in builds:
        phase = b['phase']
        index = {}
        for r in table(b, 'compiler-flags.tsv'):
            group = (r['Component'], r['Evidence'], r['Kind'], audit_scope(r))
            coverage[(phase, *group)] += 1
            for flag in AUDIT_FLAGS:
                distributions[(phase, *group, flag, r[flag])] += 1
            # Compare exact source/output identities only. No cross-evidence
            # matching, basename guessing, or pairing unidentified objects/probes.
            if audit_scope(r) in ('probe/test', 'auxiliary') or not r['Output'] or (r['Kind'] == 'compile' and not r['Source']):
                continue
            if r['Kind'] not in ('compile', 'link') or (r['Kind'] == 'link' and r['Scope'] != 'final-tor'):
                continue
            key = audit_pair_key(r)
            index.setdefault(key, []).append(r)
        for r in table(b, 'flag-conflicts.txt'):
            findings[(phase, r['Component'], r['Finding'], r['Group'])] += 1
        indices.append(index)
    audit_csv(dest / 'compiler-coverage.csv', ('Phase', 'Component', 'Evidence', 'Kind', 'Scope', 'Commands'),
              ((*k, v) for k, v in sorted(coverage.items())))
    audit_csv(dest / 'flag-distribution.csv', ('Phase', 'Component', 'Evidence', 'Kind', 'Scope', 'Flag', 'Value', 'Commands'),
              ((*k, v) for k, v in sorted(distributions.items())))
    audit_csv(dest / 'finding-counts.csv', ('Phase', 'Component', 'Finding', 'Group', 'Count'),
              ((*k, v) for k, v in sorted(findings.items())))

    pair_counts = Counter()
    difference_counts = Counter()
    a, b = indices
    def differences():
        for key in sorted(a.keys() | b.keys()):
            ga, tb = a.get(key, []), b.get(key, [])
            group = key[:4]
            if len(ga) > 1 or len(tb) > 1:
                status = 'AMBIGUOUS'
            elif not ga:
                status = 'TEST_ONLY'
            elif not tb:
                status = 'GEN_ONLY'
            else:
                status = 'PAIRED'
            pair_counts[(*group, status)] += 1
            if status != 'PAIRED':
                continue
            for flag in AUDIT_FLAGS:
                gv, tv = ga[0][flag], tb[0][flag]
                if gv == tv:
                    continue
                classification = audit_difference_class(flag, ga[0], tb[0])
                difference_counts[(*group, flag, classification)] += 1
                yield (*key, flag, gv, tv, classification, ga[0]['Location'], tb[0]['Location'])
    comparable = all(x.get('producer') == 'EXTENDED_COVERAGE'
                     and bool(x['tables'].get('compiler-flags.tsv')) for x in builds)
    audit_csv(dest / 'gen-test-flag-differences.csv', (*AUDIT_COMMAND_KEY, 'Flag', 'GEN', 'TEST', 'Classification', 'GENLocation', 'TESTLocation'),
              differences() if comparable else ())
    audit_csv(dest / 'gen-test-pairing.csv', ('Component', 'Evidence', 'Kind', 'Scope', 'Status', 'Count'),
              ((*k, v) for k, v in sorted(pair_counts.items())))
    audit_csv(dest / 'gen-test-difference-counts.csv', ('Component', 'Evidence', 'Kind', 'Scope', 'Flag', 'Classification', 'Count'),
              ((*k, v) for k, v in sorted(difference_counts.items())))

    # Report denominators as eligible captured commands, not all compiled objects.
    # An ambiguous identity is never treated as a successful match.
    pairing_groups = sorted({key[:4] for index in indices for key in index})
    pairing_coverage = []
    for group in pairing_groups:
        gn = sum(len(rows) for key, rows in a.items() if key[:4] == group)
        tn = sum(len(rows) for key, rows in b.items() if key[:4] == group)
        paired = pair_counts[(*group, 'PAIRED')] if comparable else None
        pairing_coverage.append((*group, gn, tn,
                                 paired if paired is not None else '',
                                 round(100 * paired / gn, 4) if gn and paired is not None else '',
                                 round(100 * paired / tn, 4) if tn and paired is not None else '',
                                 pair_counts[(*group, 'AMBIGUOUS')] if comparable else '',
                                 'AVAILABLE' if comparable else 'NOT_AVAILABLE'))
    audit_csv(dest / 'gen-test-pairing-coverage.csv',
              ('Component', 'Evidence', 'Kind', 'Scope', 'GENEligibleCommands',
               'TESTEligibleCommands', 'Paired', 'GENPairedPercent',
               'TESTPairedPercent', 'AmbiguousIdentities', 'ComparisonStatus'),
              pairing_coverage)
    producer_fields = ('observed_compile', 'planned_compile', 'log_candidates',
                       'rejected', 'other', 'observed_outputs', 'object_inventory',
                       'object_matched', 'unresolved_responses', 'auxiliary_objects')
    audit_csv(dest / 'producer-coverage.csv',
              ('Phase', 'ProducerFormat', 'Component', 'ProducerStatus', *producer_fields),
              ((x['phase'], x.get('producer', x['status'] if x['status'] in ('ABSENT', 'UNREADABLE') else 'UNKNOWN_FORMAT'), comp,
                x.get('component_coverage', {}).get(comp, {}).get('status', 'NOT_AVAILABLE'),
                *(x.get('component_coverage', {}).get(comp, {}).get(field, '') for field in producer_fields))
               for x in builds for comp in AUDIT_COMPONENTS))
    glibc_rows = [row for x in builds for row in audit_glibc_rows(x)]
    audit_csv(dest / 'glibc-provenance.csv',
              ('Phase', 'Stage', 'Library', 'Status', 'ObservedPaths', 'MemberReference', 'Evidence'),
              glibc_rows)

    audit_csv(dest / 'gcc-link-provenance.csv',
              ('Phase', 'Library', 'Status', 'ObservedPaths', 'MemberReference'),
              (row for x in builds for row in audit_gcc_rows(x)))
    audit_csv(dest / 'gcc-unwinder-provenance.csv',
              ('Phase', 'GCCVersion', 'GCCSource', 'LibgccSource', 'SourceFile', 'SHA256', 'HashStatus', 'LoadedPath', 'Status', 'RuntimeValidation'),
              (audit_unwinder_row(x) for x in builds))
    za, zb = (audit_zlib_rows(x) for x in builds)
    audit_csv(dest / 'zlib-configuration.csv',
              ('Option', 'GENType', 'GENValue', 'GENStatus', 'TESTType', 'TESTValue', 'TESTStatus', 'Comparison'),
              ((k, *za[k], *zb[k], 'MATCH' if za[k][2] == zb[k][2] == 'OBSERVED' and za[k][1] == zb[k][1]
                else 'REVIEW_DIFFERENCE' if za[k][2] == zb[k][2] == 'OBSERVED' else 'NOT_AVAILABLE') for k in za))

    # Supplementary ordered options are compared only for the same unique
    # compiler command pairs and only when both producers captured them.
    extra_tables = [x.get('tables', {}).get('compiler-extra-flags.tsv') for x in builds]
    extra_available = comparable and all(t is not None for t in extra_tables)
    extra_indices = []
    for rows in extra_tables:
        index = {}
        for r in rows or []:
            # Producer and main flags share the command location and identity.
            key = (*audit_pair_key(r), r['Location'])
            index.setdefault(key, {})[r['Group']] = r['OrderedValues']
        extra_indices.append(index)
    def extra_differences():
        if not extra_available:
            return
        for key in sorted(a.keys() & b.keys()):
            if len(a[key]) != 1 or len(b[key]) != 1:
                continue
            gr, tr = a[key][0], b[key][0]
            ga, tb = (extra_indices[0].get((*key, gr['Location']), {}),
                      extra_indices[1].get((*key, tr['Location']), {}))
            transition = (gr['PGO_last_seen'].split('=', 1)[0] == '-fprofile-generate' and
                          tr['PGO_last_seen'].split('=', 1)[0] == '-fprofile-use')
            for group in sorted(ga.keys() | tb.keys()):
                gv, tv = ga.get(group, '[]'), tb.get(group, '[]')
                if gv == tv:
                    continue
                gvalues, tvalues = json.loads(gv), json.loads(tv)
                expected = (transition and (
                    (group in ('PGO:test-coverage', 'PGO:profile-abs-path') and not tvalues and
                     bool(gvalues) and set(gvalues) == {'-f' + group.split(':', 1)[1]}) or
                    (group == 'PGO:profile-correction' and not gvalues and
                     bool(tvalues) and set(tvalues) == {'-fprofile-correction'})))
                yield (*key, group, gv, tv, 'EXPECTED_PGO_TRANSITION' if expected else 'REVIEW_DIFFERENCE', gr['Location'], tr['Location'])
    audit_csv(dest / 'gen-test-extra-flag-differences.csv',
              (*AUDIT_COMMAND_KEY, 'Group', 'GEN', 'TEST', 'Classification', 'GENLocation', 'TESTLocation'), extra_differences())
    audit_csv(dest / 'compiler-extra-flags.csv',
              ('Phase', *AUDIT_OPTIONAL_SCHEMAS['compiler-extra-flags.tsv']),
              ((x['phase'], *(r[k] for k in AUDIT_OPTIONAL_SCHEMAS['compiler-extra-flags.tsv']))
               for x, rows in zip(builds, extra_tables) for r in rows or []))

    links = []
    for x in builds:
        rows = table(x, 'linked-libraries.tsv')
        links.append({r['Library']: r for r in rows})
    audit_csv(dest / 'gen-test-link-libraries.csv', ('Library', 'GENExpectedPath', 'TESTExpectedPath', 'GENStatus', 'TESTStatus', 'GENObservedPaths', 'TESTObservedPaths'),
              ((name, links[0].get(name, {}).get('ExpectedPath', ''), links[1].get(name, {}).get('ExpectedPath', ''),
                links[0].get(name, {}).get('Status', 'NOT_AVAILABLE'), links[1].get(name, {}).get('Status', 'NOT_AVAILABLE'),
                links[0].get(name, {}).get('ObservedPaths', ''), links[1].get(name, {}).get('ObservedPaths', ''))
               for name in sorted(links[0].keys() | links[1].keys())))

    revision_rows, multiarch_counts = write_extended_audit(dest, builds, table, indices, comparable)

    lines = ['GEN / TEST compiler and linker audit (report only)',
             'PRESENT means audit artifacts parsed, not security or build validation PASS.',
             'compile-db = planned; verbose-log = observed command line; never add them as unique objects.',
             'Blank flag = not recorded, not necessarily disabled. PGO_last_seen is not full effective PGO state.',
             'ORDERED_FLAGS / REVIEW_BASELINE are producer review items, not confirmed defects.',
             'Archive member references can include discarded sections; LTO can eliminate or inline code.',
             'Linker trace comes from the full Tor build log, not exclusively the final link.',
             'Comparison pairs only unique exact source/output + component/evidence/kind/scope identities; probes and helper links excluded.',
             'GEN/TEST comparison requires the current audit format on both sides; no path repair or guessing.',
             'Known glibc tst-* and tcmalloc unittest targets are classified as probes/tests; captured libsupport objects under support/ are auxiliary and excluded from pairing.',
             'Pairing percentages measure eligible captured commands, not full compilation coverage.',
             'producer-coverage.csv retains the reported object inventory and unresolved response counts, when available.',
             'glibc-provenance.csv reports link inputs and runtime resolution separately.',
             'Matching names do not prove source revision or profile compatibility.',
             'Supplementary ordered flag comparison: ' + ('AVAILABLE' if extra_available else 'NOT_AVAILABLE (requires extended producer evidence on both sides)'),
             'Zlib configuration compares recorded CMake cache values only; unrecorded options remain unknown.',
             'GCC runtime provenance reports the recorded build validation, not a new hash calculation.',
             'source-revisions.csv compares recorded full commit IDs; matching commits do not prove identical source trees or profile compatibility.',
             'compiler-object-counts.csv counts unique exact captured source/output identities, not a filesystem inventory.',
             'finding-object-counts.csv separates raw evidence rows from unique affected objects; non-object findings remain visible.',
             'glibc-multiarch.csv identifies source paths and monitored explicit ISA flags, not actual runtime dispatch or full CPUID requirements.',
             'glibc explicit ISA evidence: ' + '; '.join(x['phase'] + '=' + ('AVAILABLE' if 'compiler-extra-flags.tsv' in x.get('tables', {}) else 'NOT_AVAILABLE') for x in builds),
             'gen-test-unmatched-commands.csv preserves exact unmatched and ambiguous command identities.']
    lines.extend(('', 'Recorded source revision comparison:'))
    for component, gc, gs, _gr, _ge, tc, ts, _tr, _te, status in revision_rows:
        lines.append(f'  {component}: {status}; GEN={gc or gs}; TEST={tc or ts}')
    lines.extend(('', 'glibc multiarch classification (captured objects):'))
    for phase, classification, raw, unique in multiarch_counts:
        lines.append(f'  {phase}: {classification}: {unique} objects; {raw} evidence rows')
    for x in builds:
        phase = x['phase']
        lines.extend(('', f'{phase}: {x["status"]}; producer format: {x.get("producer", x["status"] if x["status"] in ("ABSENT", "UNREADABLE") else "UNKNOWN_FORMAT")}'))
        if x.get('producer') == 'UNSUPPORTED_FORMAT':
            lines.append('  WARNING: unsupported audit format; command comparison requires current audit data.')
        elif x.get('producer') == 'EXTENDED_COVERAGE':
            lines.append('  Object coverage is reported only where the producer supplied an inventory.')
        lines.extend('  WARNING: ' + issue for issue in x['issues'])
        for comp in AUDIT_COMPONENTS:
            totals = {ev: sum(n for (ph, c, e, k, _s), n in coverage.items() if ph == phase and c == comp and e == ev and k == 'compile') for ev in ('verbose-log', 'compile-db')}
            count = sum(n for (ph, c, _f, _g), n in findings.items() if ph == phase and c == comp)
            if x.get('producer') == 'EXTENDED_COVERAGE' and 'compiler-flags.tsv' in x['tables']:
                lines.append(f'  {comp}: observed={totals["verbose-log"]}; planned={totals["compile-db"]}; findings={count if "flag-conflicts.txt" in x["tables"] else "unknown"}')
        for r in table(x, 'linked-libraries.tsv'):
            lines.append(f'  {r["Library"]}: {r["Status"]}; {r["ObservedPaths"] or "none"}')
    lines.extend(('', 'GEN/TEST command comparison: ' + ('AVAILABLE' if comparable else 'NOT_AVAILABLE')))
    if comparable and any(x['status'] != 'PRESENT' for x in builds):
        lines.append('  WARNING: comparison uses partial audit evidence.')
    if comparable:
        for comp, evidence, kind, scope, gn, tn, paired, gp, tp, ambiguous, _status in pairing_coverage:
            if kind == 'compile' and evidence == 'verbose-log':
                lines.append(f'  {comp} ({scope}): {paired} pairs; GEN={gn} eligible ({gp}% paired); TEST={tn} eligible ({tp}% paired); ambiguous={ambiguous}')
    for status in ('PAIRED', 'GEN_ONLY', 'TEST_ONLY', 'AMBIGUOUS'):
        lines.append(f'  {status}: {sum(v for k,v in pair_counts.items() if k[-1] == status) if comparable else "unknown"}')
    for status in ('EXPECTED_PGO_TRANSITION', 'NOT_RECORDED_ON_ONE_SIDE', 'REVIEW_DIFFERENCE'):
        lines.append(f'  {status}: {sum(v for k,v in difference_counts.items() if k[-1] == status) if comparable else "unknown"}')
    (dest / 'summary.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
    return f'GEN={gen["status"]}; TEST={test["status"]}; comparison={"available" if comparable else "not available"}'


def find_default_input(root: Path, instance: str) -> Path:
    names = (f"{instance}-stable-build-logs.zip", f"{instance}-test-build-logs.zip") if instance == "silvermont" else (f"{instance}-test-build-logs.zip",)
    candidates = [
        directory / name
        for directory in (root, root / instance)
        for name in names
        if (directory / name).is_file()
    ]
    if len(candidates) > 1:
        raise ValueError('Multiple TEST inputs found: ' + ', '.join(map(str, candidates)) + '. Specify --test.')
    if candidates:
        return candidates[0]
    raise FileNotFoundError(
        f"Missing: {' or '.join(names)} in {root} or {root / instance}."
    )


def input_variant(path: Path | None) -> str | None:
    if path is None:
        return None
    match = re.match(r"^(alpha|beta|silvermont)(?:[-_.]|$)", path.name, re.IGNORECASE)
    name_variant = match.group(1).lower() if match else None
    parent = path.parent.name.lower()
    parent_variant = parent if parent in ("alpha", "beta", "silvermont") else None
    if name_variant and parent_variant and name_variant != parent_variant:
        raise ValueError(f"Conflicting variant in input filename and directory: {path}")
    return name_variant or parent_variant


def resolve_instance(root: Path, instance: str | None, archive_path: Path | None,
                     gen_path: Path | None = None) -> str:
    variants = {v for v in (instance, input_variant(archive_path), input_variant(gen_path)) if v is not None}
    if len(variants) > 1:
        raise ValueError("Conflicting Alpha/Beta/Silvermont variants in instance, TEST or GEN input.")
    if variants:
        return variants.pop()
    if archive_path is None:
        available = []
        for candidate in ("alpha", "beta", "silvermont"):
            try:
                find_default_input(root, candidate)
            except FileNotFoundError:
                continue
            available.append(candidate)
        if len(available) == 1:
            return available[0]
        if len(available) > 1:
            raise ValueError("Multiple build variants found; specify alpha, beta, silvermont, --test or --gen with a named variant.")
    if root.name.lower() in ("alpha", "beta", "silvermont"):
        return root.name.lower()
    raise ValueError("Cannot determine build variant; specify alpha, beta or silvermont, or a named --test or --gen ZIP.")


def make_statistics(
    root: Path,
    archive_path: Path,
    output_path: Path,
    instance: str,
    jobs: int,
    interval: int,
    gen_path: Path | None = None, pgo_path: Path | None = None, skip_profile_analysis: bool = False,
) -> None:
    started = time.monotonic()
    archive_path = archive_path.resolve()
    if not archive_path.is_file():
        raise FileNotFoundError(f"Missing: {archive_path}")

    # Basic ZIP validation before starting expensive workers.
    with ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        if "pgo-input-summary.txt" not in names:
            raise ValueError("Missing pgo-input-summary.txt in TEST ZIP.")
        profile_counts = parse_profile_counts(read_zip_text(archive, "pgo-input-summary.txt"))
        glibc_pgo = "build-glibc" in profile_counts or bool(names.intersection({
            "glibc-pgo-configparms.txt", "glibc-pgo-smoke.log",
            "glibc-opt-records.tar.gz", "glibc-opt-record-summary.txt",
        }))
        modules = BASE_MODULES + ("glibc",) if glibc_pgo else BASE_MODULES
        if glibc_pgo and profile_counts.get("build-glibc", 0) < 1:
            raise ValueError("Selective glibc PGO detected but no glibc profiles recorded in TEST input.")
        missing_logs = [BUILD_LOGS[m] for m in modules if BUILD_LOGS[m] not in names]
        if missing_logs:
            raise ValueError("Missing build logs in TEST ZIP: " + ", ".join(missing_logs))
        opt_modules = []
        optimizer_missing = []
        for module in modules:
            required = (f"{module}-opt-records.tar.gz", f"{module}-opt-record-summary.txt")
            absent = [name for name in required if name not in names]
            if absent:
                optimizer_missing.append(f"{module}: missing " + ", ".join(absent))
            elif optimizer_summary_count(archive, module) == 0:
                optimizer_missing.append(f"{module}: optimizer summary reports zero files")
            else:
                opt_modules.append(module)
        for issue in optimizer_missing:
            print("WARNING: Optimizer analysis skipped: " + issue, flush=True)

    with tempfile.TemporaryDirectory(prefix=f"{instance}-test-stats-") as scratch_dir:
        scratch = Path(scratch_dir)
        result = scratch / "result"
        result.mkdir(parents=True, exist_ok=True)

        raw = copy_raw_summaries(archive_path, result)
        profiles = write_profile_csv(result, raw.get("pgo-input-summary.txt", ""), modules)
        build_diag = write_build_diagnostics(archive_path, result, modules)
        gen = resolve_gen_path(root, instance, gen_path)
        pgo = resolve_pgo_path(root, instance, pgo_path)
        missing = []
        if not skip_profile_analysis:
            if not gen.is_file():
                if gen_path is not None:
                    raise FileNotFoundError(f'Missing explicit GEN input: {gen}')
                missing.append(f'GEN: {gen}')
            if not has_gcda_input(pgo):
                if pgo_path is not None:
                    raise FileNotFoundError(f'Missing or empty explicit GCDA input: {pgo}')
                missing.append(f'GCDA: {pgo} or {pgo.parent / (instance + "PGO.zip")}')
        if not skip_profile_analysis and not missing:
            print(f'GCOV inputs: GEN={gen}, GCDA={pgo}', flush=True)
            gen_audit, profile_status = profile_analysis(result,gen,pgo,profiles,modules)
        else:
            profile_status = 'skipped by request' if skip_profile_analysis else 'skipped; missing ' + '; '.join(missing)
            if gen.is_file():
                try:
                    with ZipFile(gen) as z:
                        gen_audit = read_build_audit(z, result, 'GEN')
                except (OSError, ValueError, tarfile.TarError, BadZipFile) as exc:
                    gen_audit = {'phase': 'GEN', 'status': 'UNREADABLE', 'tables': {},
                                 'issues': [f'GEN audit could not be read: {exc}'],
                                 'inventory': [('GEN', n, 'UNKNOWN', '') for n in AUDIT_RAW]}
            else:
                gen_audit = {'phase': 'GEN', 'status': 'ABSENT', 'tables': {},
                             'issues': ['GEN input not available'],
                             'inventory': [('GEN', n, 'MISSING', '') for n in AUDIT_RAW]}
        if profile_status.startswith('skipped'):
            print('WARNING: GCOV profile analysis ' + profile_status, flush=True)
        with ZipFile(archive_path) as z:
            test_audit = read_build_audit(z, result, 'TEST')
        audit_status = write_audit_statistics(result, gen_audit, test_audit)
        print('Build audit:', audit_status, flush=True)

        final_lto_result = None
        ipa_result = None
        with ZipFile(archive_path) as archive:
            names = set(archive.namelist())
        if all(name in names for name in FINAL_LTO_ARTIFACTS):
            final_lto_result = process_final_lto_optimizer_records(archive_path, result)
            ipa_result = process_final_lto_ipa_dumps(archive_path, result)
        else:
            missing_lto = [name for name in FINAL_LTO_ARTIFACTS if name not in names]
            print("WARNING: Final Tor LTO analysis skipped. Missing: " + ", ".join(missing_lto), flush=True)

        workers = max(1, min(jobs, len(opt_modules)))
        print(
            f"{instance.upper()} test: {len(modules)} GCC-PGO modules, "
            f"optimizer records for {len(opt_modules)}/{len(modules)} modules + "
            f"{'final Tor LTO' if final_lto_result else 'without final LTO diagnostics'}, "
            "no nopgo build.",
            flush=True,
        )

        optimizer_results: dict[str, dict] = {}
        last_seen: dict[str, int] = {}

        with ProcessPoolExecutor(max_workers=workers) as pool:
            pending = {
                pool.submit(process_optimizer_records, str(archive_path), module, str(scratch), interval): module
                for module in opt_modules
            }
            while pending:
                ready, _ = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                for module in opt_modules:
                    status = progress_path(str(scratch), module)
                    if not status.exists():
                        continue
                    try:
                        value = int(status.read_text(encoding="ascii"))
                    except (ValueError, OSError):
                        continue
                    if value != last_seen.get(module):
                        last_seen[module] = value
                        print(
                            f"[{time.monotonic()-started:6.1f} s] {module:9} {value:5} opt-record files",
                            flush=True,
                        )
                for future in ready:
                    module = pending.pop(future)
                    optimizer_results[module] = future.result()
                    print(f"[{time.monotonic()-started:6.1f} s] {module:9} done", flush=True)

        # Keep deterministic module order in every output.
        optimizer_results = {module: optimizer_results[module] for module in opt_modules}
        write_optimizer_summaries(result, optimizer_results, final_lto_result, modules=tuple(opt_modules))
        write_module_summary(result, profiles, optimizer_results, build_diag, modules=modules)
        write_summary(
            result, archive_path, instance, profiles, optimizer_results, build_diag, raw,
            final_lto_result, ipa_result, modules=modules,
        )

        with (result / 'summary.txt').open('a', encoding='utf-8') as f:
            f.write('\nGCOV profile analysis: ' + profile_status + '\n')
            f.write(f'Optimizer records: {len(opt_modules)}/{len(modules)} modules analyzed\n')
            for issue in optimizer_missing:
                f.write('  WARNING: ' + issue + '\n')
            f.write('\nBuild audit: ' + audit_status + '\n')
            f.write('  audit/summary.txt - compiler/linker evidence and GEN/TEST comparison\n')
            f.write('  audit/gen/, audit/test/ - original audit artifacts, if available\n')
            f.write('  audit/*.csv - inventory, coverage, flags, findings, pairing and library provenance\n')

        # Move per-module optimizer CSVs under result/optimizer/.
        worker_optimizer = scratch / "optimizer"
        target_optimizer = result / "optimizer"
        target_optimizer.mkdir(parents=True, exist_ok=True)
        if worker_optimizer.exists():
            for file in worker_optimizer.glob("*.csv"):
                shutil.move(str(file), target_optimizer / file.name)

        metadata = [
            "script=stats.py (English reports; exact GEN/TEST audit pairing; producer coverage and glibc provenance)",
            f"instance={instance}",
            f"input={archive_path.name}",
            f"json_backend={'orjson' if orjson is not None else 'stdlib json'}",
            f"python={sys.version.split()[0]}",
        ]
        (result / "metadata.txt").write_text("\n".join(metadata) + "\n", encoding="utf-8")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = output_path.with_name(f"{output_path.name}.{os.getpid()}.tmp")
        try:
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=6, allowZip64=True) as output:
                for file in sorted((p for p in result.rglob("*") if p.is_file()), key=lambda p: str(p).casefold()):
                    output.write(file, file.relative_to(result).as_posix())
            os.replace(temporary, output_path)
        finally:
            temporary.unlink(missing_ok=True)

    print(f"Completed in {time.monotonic()-started:.1f} s: {output_path}", flush=True)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, help="working directory override; default current directory (parent when named scripts)")
    cli.add_argument("variant", nargs="?", choices=("alpha", "beta", "silvermont"), help="build variant")
    cli.add_argument("--instance", choices=("alpha", "beta", "silvermont"), help="alternative to the positional variant; inferred when unambiguous")
    cli.add_argument("--test", type=Path, help="Explicit TEST build-log ZIP; do not combine with a variant or --instance")
    cli.add_argument("--output", type=Path, help="output ZIP; default <root>/<instance>_pgo_statistics.zip")
    cli.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1), help="parallel modules; max 8")
    cli.add_argument("--progress", type=int, default=100, help="progress every N opt-record files")
    cli.add_argument("--gen", type=Path, help="GEN build-log ZIP")
    cli.add_argument("--pgo", type=Path, help="Exact TEST GCDA input directory or ZIP")
    cli.add_argument("--skip-profile-analysis", action="store_true", help="Skip GCNO/GCDA analysis")
    args = cli.parse_args()

    if sys.version_info < (3, 10):
        cli.error("CPython 3.10 or later is required.")
    if args.jobs < 1 or args.progress < 1:
        cli.error("--jobs and --progress must be positive integers.")

    if args.root is not None:
        root = args.root.expanduser().resolve()
    else:
        root = Path.cwd()
        if root.name.lower() == "scripts":
            root = root.parent
    archive_path = None
    if args.test:
        archive_path = args.test.expanduser()
        if not archive_path.is_absolute():
            archive_path = root / archive_path

    if args.test is not None and (args.variant is not None or args.instance is not None):
        cli.error("--test cannot be combined with a positional variant or --instance.")
    if args.variant and args.instance and args.variant != args.instance:
        cli.error("Conflicting positional variant and --instance.")
    for option, path in (("--test", args.test), ("--gen", args.gen)):
        if path is not None and path.suffix.lower() != ".zip":
            cli.error(f"{option} requires a build-log ZIP.")
    if args.pgo is not None and (root / args.pgo).is_file() and args.pgo.suffix.lower() != ".zip":
        cli.error("--pgo requires a directory or ZIP.")
    gen_path = (root / args.gen.expanduser()) if args.gen else None
    try:
        instance = resolve_instance(root, args.instance or args.variant, archive_path, gen_path)
    except ValueError as exc:
        cli.error(str(exc))
    if archive_path is None:
        archive_path = find_default_input(root, instance)

    if args.output:
        output_path = args.output.expanduser()
        if not output_path.is_absolute():
            output_path = root / output_path
    else:
        output_name = f"{instance}_pgo_statistics.zip"
        output_path = root / output_name

    make_statistics(
        root, archive_path, output_path, instance, min(args.jobs, 8), args.progress,
        gen_path=gen_path, pgo_path=(root / args.pgo) if args.pgo else None, skip_profile_analysis=args.skip_profile_analysis,
    )


if __name__ == "__main__":
    from multiprocessing import freeze_support

    # Spawned workers must reload the script from its original absolute path.
    __file__ = str(Path(__file__).resolve(strict=True))
    freeze_support()
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("Interrupted. The existing statistics ZIP was not overwritten.")
    except Exception as exc:
        raise SystemExit(f"ERROR: {exc}") from exc
