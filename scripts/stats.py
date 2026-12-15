#!/usr/bin/env python3
r"""Create PGO statistics for one test build (ALPHA or BETA), no nopgo comparison.

Run from C:\Work\Alpha or C:\Work\Beta:
    py -3 stats.py --require-lto

Default input:
    alpha-test-build-logs.zip
or:
    beta-test-build-logs.zip

Output:
    statistics.zip

The script analyzes every GCC/GCOV-PGO component in the test stack:
Tor, OpenSSL, libevent, tcmalloc, zlib-ng, XZ and zstd.

The matching test Dockerfiles save -fsave-optimization-record data for all
seven components. stats.py therefore requires all seven nested
*-opt-records.tar.gz archives and their summaries; a missing or empty archive
is treated as an incomplete analysis build, not as zero optimizations.

It also reads the exact .gcda profile counts and captured compiler diagnostics
from that test build. Per-component LTRANS records are explicitly separated into build probes and
helper executable links; they are not reported as the production static
libraries' final LTO. The final whole-program Tor link is analyzed separately,
with LTRANS remarks attributed to Tor/OpenSSL/libevent/tcmalloc/zlib/XZ/zstd
source paths. Raw WPA/LTRANS IPA dumps are preserved. No nopgo build is read. GCOV analysis reads GEN notes and the supplied GCDA input.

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
from zipfile import ZIP_DEFLATED, ZipFile

try:
    import orjson  # type: ignore
except ImportError:
    orjson = None


MODULES = ("tor", "openssl", "libevent", "tcmalloc", "zlib", "xz", "zstd")
PROFILE_ROOTS = {
    "tor": "build-tor",
    "openssl": "build-openssl",
    "libevent": "build-libevent",
    "tcmalloc": "build-tcmalloc",
    "zlib": "build-zlib",
    "xz": "build-xz",
    "zstd": "build-zstd",
}
BUILD_LOGS = {
    "tor": "tor-pgo-build.log",
    "openssl": "openssl-build.log",
    "libevent": "libevent-build.log",
    "tcmalloc": "tcmalloc-build.log",
    "zlib": "zlib-build.log",
    "xz": "xz-build.log",
    "zstd": "zstd-build.log",
}

OPT_HEADER = (
    "Modul", "Faze", "Vysledek", "Soubor", "Radek", "Funkce",
    "Oblast", "Kvalita", "Zprava",
)
FINAL_OPT_HEADER = (
    "Modul", "ModulPodleLokace", "Faze", "Vysledek", "Soubor", "Radek",
    "Funkce", "Oblast", "Kvalita", "Zprava",
)

SPACE = re.compile(r"\s+")
LTO = re.compile(r"\.ltrans[0-9]*\.")
BUILD_PREFIX = re.compile(r"^/build-[^/]+/")

# Per-component archives are produced while building static libraries. Any
# .ltrans records inside them belong to helper executables or build probes
# (for example minigzip/xz or CMake/Autoconf checks), not to the final Tor link.
COMPONENT_PHASES = ("kompilace", "build-probe", "probe-LTO", "pomocne-LTO")
FINAL_LOCATION_MODULES = (
    "tor", "openssl", "libevent", "tcmalloc", "zlib", "xz", "zstd",
    "system/toolchain", "other/unknown",
)

# Same core groups as the previous Python comparison tool, but here they are
# descriptive statistics of one test build rather than PGO-vs-nopgo deltas.
CATEGORY = (
    (re.compile(r"indirect call|devirtual|ipa\.profile|profile count|hot call|cold call", re.I),
     "profil / neprime volani"),
    (re.compile(r"vectoriz", re.I), "vektorizace"),
    (re.compile(r"unroll", re.I), "rozbaleni smycky"),
    (re.compile(r"inlin", re.I), "vlozeni funkce"),
    (re.compile(r"clon|constant propagat|specializ|ipa[-_. ]?cp", re.I), "specializace"),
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
    "tor-lto-opt-record-summary.txt",
    "tor-lto-ipa-dumps-summary.txt",
)

# Final whole-program Tor link: these artifacts are separate from the seven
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
        raise ValueError(f"V test ZIPu chybi platny {name}.")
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
        return "pomocne-LTO"
    if "compilerid" in lower or re.search(r"(?:^|/)(?:a-)?conftest\.c(?:\.|$)", name, re.I):
        return "build-probe"
    return "kompilace"


def component_lto_target(member_name: str) -> str:
    """Return the executable/probe name represented by an LTRANS record."""
    base = Path(member_name.replace("\\", "/")).name
    hit = re.match(r"(.+?)\.ltrans[0-9]*\.ltrans(?:\.opt-record\.json\.gz)?$", base, re.I)
    if not hit:
        return "(nezjisteno)"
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
            raise ValueError(f"V test ZIPu chybi {entry_name}.")
        declared_files = optimizer_summary_count(outer, module)
        if declared_files < 1:
            raise ValueError(f"{module}: optimizer summary hlasi 0 souboru.")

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
                        target = component_lto_target(member.name) if phase in ("probe-LTO", "pomocne-LTO") else ""
                        if target:
                            phase_target_files[(phase, target)] += 1

                        if isinstance(document, list) and len(document) >= 3 and isinstance(document[2], list):
                            for remark in document[2]:
                                if not isinstance(remark, dict):
                                    continue
                                remarks += 1
                                kind = clean_text(remark.get("kind")) or "(bez kind)"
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
            f"{module}: summary hlasi {declared_files} opt-record souboru, "
            f"ale archiv obsahuje {files}."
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
            raise ValueError(f"V test ZIPu chybi {entry_name}.")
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
            raise ValueError(f"V test ZIPu chybi platny pocet LTRANS JSON v {FINAL_LTO_OPT_SUMMARY}.")
        declared_files = int(declared_hit.group(1))
        if declared_files < 1:
            raise ValueError("Final Tor LTO summary hlasi 0 LTRANS JSON zaznamu.")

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
                            kind = clean_text(remark.get("kind")) or "(bez kind)"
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
                            category = classify(message) or "ostatni"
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
            f"Final Tor LTO: summary hlasi {declared_files} LTRANS JSON souboru, "
            f"ale archiv obsahuje {files}."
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
            "ModulPodleLokace", "ZdrojoveSoubory", "RawRemarks", "RawSuccess",
            "RawFailure", "RawNote", "UnikatniRozhodnuti", "UnikatniSuccess", "UnikatniFailure",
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
        writer.writerow(("ModulPodleLokace", "Oblast", "Vysledek", "UnikatniRozhodnuti"))
        for (module, category, kind), count in sorted(unique_location_category_kind.items()):
            writer.writerow((module, category, kind, count))

    source_file_path = result / "final-lto-location-files.csv"
    with source_file_path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("ModulPodleLokace", "Soubor", "Oblast", "Vysledek", "UnikatniRozhodnuti"))
        for (module, source, category, kind), count in sorted(unique_location_file_category_kind.items()):
            writer.writerow((module, source, category, kind, count))

    summary_path = result / "lto-final-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Faze", "JSONsoubory", "PoznamkyCelkem", "UnikatniRozhodnuti", "RawSuccess", "RawFailure", "RawNote"))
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
            raise ValueError(f"V test ZIPu chybi {FINAL_LTO_IPA_ARCHIVE}.")
        if FINAL_LTO_IPA_SUMMARY not in names:
            raise ValueError(f"V test ZIPu chybi {FINAL_LTO_IPA_SUMMARY}.")
        summary_text = read_zip_text(outer, FINAL_LTO_IPA_SUMMARY)
        with outer.open(FINAL_LTO_IPA_ARCHIVE) as src, target_archive.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        target_summary.write_text(summary_text, encoding="utf-8")

        with inventory_path.open("w", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out, quoting=csv.QUOTE_ALL)
            writer.writerow(("Faze", "Pruchod", "Soubor", "Bytu", "InlineDump"))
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
                            stage = "ostatni"
                        pass_match = re.search(r"\.\d+[a-z]\.([^/]+)$", base)
                        pass_name = pass_match.group(1) if pass_match else "(neidentifikovano)"
                        is_inline = "inline" in base.casefold()
                        files += 1
                        total_bytes += member.size
                        inline_files += int(is_inline)
                        stage_counts[stage] += 1
                        pass_counts[(stage, pass_name)] += 1
                        writer.writerow((stage, pass_name, name, member.size, "ano" if is_inline else "ne"))

    declared_wpa = first_int(summary_text, r"WPA IPA dump files")
    declared_ltrans = first_int(summary_text, r"LTRANS IPA dump files")
    declared_total = first_int(summary_text, r"Total IPA dump files")
    if declared_wpa is not None and declared_wpa != stage_counts.get("WPA", 0):
        raise ValueError(
            f"Final Tor LTO IPA: summary hlasi {declared_wpa} WPA souboru, "
            f"archiv obsahuje {stage_counts.get('WPA', 0)}."
        )
    if declared_ltrans is not None and declared_ltrans != stage_counts.get("LTRANS", 0):
        raise ValueError(
            f"Final Tor LTO IPA: summary hlasi {declared_ltrans} LTRANS souboru, "
            f"archiv obsahuje {stage_counts.get('LTRANS', 0)}."
        )
    if declared_total is not None and declared_total != files:
        raise ValueError(
            f"Final Tor LTO IPA: summary hlasi {declared_total} dumpu, archiv obsahuje {files}."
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
        writer.writerow(("Faze", "Soubory"))
        for stage, count in sorted(stage_counts.items()):
            writer.writerow((stage, count))
        writer.writerow(("CELKEM", files))
        writer.writerow(("Inline dumpy", inline_files))
        writer.writerow(("Velikost rozbalenych dumpu (B)", total_bytes))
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


def write_build_diagnostics(archive_path: Path, result: Path) -> dict[str, dict]:
    rows: list[dict] = []
    result_dir = result / "build-pgo"
    result_dir.mkdir(parents=True, exist_ok=True)
    by_module: dict[str, dict] = {}

    with ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        for module in MODULES:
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


def write_profile_csv(result: Path, profile_summary: str) -> dict[str, int]:
    counts = parse_profile_counts(profile_summary)
    with (result / "profiles.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(("Modul", "ProfilovyKoren", "GCDApriSestavenitest"))
        for module in MODULES:
            root = PROFILE_ROOTS[module]
            writer.writerow((module, root, counts.get(root.lower(), "")))
    return counts


def write_optimizer_summaries(
    result: Path,
    optimizer_results: dict[str, dict],
    final_lto_result: dict | None = None,
) -> None:
    phases = (
        "kompilace", "build-probe", "probe-LTO", "pomocne-LTO", "LTO-final",
    )
    kinds = ("success", "failure", "note")
    fields = ["Modul", "ArchivZaznamu", "OptRecordSoubory", "PoznamkyCelkem", "UnikatniRozhodnuti"]
    for phase in phases:
        prefix = {
            "kompilace": "Kompilace",
            "build-probe": "BuildProbe",
            "probe-LTO": "ProbeLTO",
            "pomocne-LTO": "PomocneLTO",
            "LTO-final": "FinalLTO",
        }[phase]
        fields.extend(f"{prefix}Raw{kind.title()}" for kind in kinds)

    with (result / "optimizer-summary.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out, quoting=csv.QUOTE_ALL)
        writer.writerow(fields)
        for module in MODULES:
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
        writer.writerow(("Modul", "Faze", "CilLinku", "OptRecordSoubory", "RawSuccess", "RawFailure", "RawNote"))
        for module in MODULES:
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
        writer.writerow(("Modul", "Faze", "Oblast", "Vysledek", "Pocet"))
        for module in MODULES:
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
        writer.writerow(("Modul", "Faze", "Kvalita", "Pocet"))
        for module in MODULES:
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
) -> None:
    """One row per GCC-PGO module; all optimizer archives are required."""
    path = result / "pgo-module-summary.csv"
    fields = (
        "Modul", "ProfilovyKoren", "GCDApriSestavenitest",
        "BuildLog", "BuildLogPritomen", "CoverageMismatch", "MissingProfile",
        "ProfileNotFound", "FprofileUseZminky", "OptRecordArchiv",
        "OptRecordSoubory", "OptimizerPoznamky", "VybranaRozhodnuti",
    )
    with path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for module in MODULES:
            root = PROFILE_ROOTS[module]
            diag = build_diag[module]
            opt = optimizer_results[module]
            writer.writerow({
                "Modul": module,
                "ProfilovyKoren": root,
                "GCDApriSestavenitest": profiles.get(root.lower(), ""),
                "BuildLog": diag["log"],
                "BuildLogPritomen": "ano" if diag["present"] else "ne",
                "CoverageMismatch": diag["coverage_mismatch"],
                "MissingProfile": diag["missing_profile"],
                "ProfileNotFound": diag["profile_not_found"],
                "FprofileUseZminky": diag["fprofile_use_mentions"],
                "OptRecordArchiv": "ano",
                "OptRecordSoubory": opt["files"],
                "OptimizerPoznamky": opt["remarks"],
                "VybranaRozhodnuti": opt["detailed"],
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
    lines.append(f"{instance.upper()} test - PGO statistiky (bez porovnani s nopgo)")
    lines.append("")
    lines.append(f"Vstup: {archive_path.name}")
    lines.append("Optimalizace se analyzuji z tohoto TEST buildu; GCOV vstup je evidovan samostatne.")
    lines.append("GCOV analyza (pokud zapnuta) cte samostatny GEN a GCDA vstup; jeho identitu s TEST je nutne zajistit.")
    lines.append("")
    lines.append("PGO profily pouzite pri sestaveni test:")
    total_profiles = 0
    for module in MODULES:
        root = PROFILE_ROOTS[module]
        value = profiles.get(root.lower())
        if value is None:
            lines.append(f"  {module:9} : nezjisteno")
        else:
            total_profiles += value
            lines.append(f"  {module:9} : {value:5} .gcda")
    if total_profiles:
        lines.append(f"  {'CELKEM':9} : {total_profiles:5} .gcda")
    lines.append("")
    lines.append(f"Mapovani profilu: raw={raw_profiles if raw_profiles is not None else 'nezjisteno'}, mapped={mapped_profiles if mapped_profiles is not None else 'nezjisteno'}")
    lines.append(f"test PGO input: GCDA={test_gcda if test_gcda is not None else 'nezjisteno'}")
    lines.append(f"Tor coverage-mismatch: {coverage if coverage is not None else 'nezjisteno'}")
    lines.append(f"Tor missing-profile: {missing if missing is not None else 'nezjisteno'}")
    lines.append(f"Tor profile-not-found: {not_found if not_found is not None else 'nezjisteno'}")
    lines.append(f"Runtime validace: {'OK' if runtime_ok else 'neovereno'}")
    lines.append("")
    lines.append("GCC optimizer records po jednotlivych komponentach:")
    lines.append("  Kompilace = optimizer records bez LTRANS; zahrnuje jednotkove/IPA faze pri prekladu objektu.")
    lines.append("  Build-probe = CMake CompilerId a Autoconf/konfiguracni testy.")
    lines.append("  Probe-LTO = LTO linky testovacich programu (napr. genericke a.ltrans).")
    lines.append("  Pomocne-LTO = LTO linky pomocnych nastroju (napr. minigzip, xz, xzdec).")
    lines.append("  Tyto komponentni LTRANS zaznamy nejsou finalni LTO statickych knihoven v produkcnim Toru.")
    for module in MODULES:
        data = optimizer_results[module]
        pk = {tuple(k.split("\t", 1)): v for k, v in data["phase_kind"].items()}
        target_files = {tuple(k.split("\t", 1)): v for k, v in data["phase_target_files"].items()}
        probe_lto_files = sum(v for (phase, _target), v in target_files.items() if phase == "probe-LTO")
        helper_lto_files = sum(v for (phase, _target), v in target_files.items() if phase == "pomocne-LTO")
        lines.append(
            f"  {module:9} : {data['files']:5} opt-record souboru, {data['remarks']:8} poznamek; "
            f"kompilace raw success/failure={pk.get(('kompilace','success'),0)}/{pk.get(('kompilace','failure'),0)}, "
            f"probe-LTO soubory={probe_lto_files}, pomocne-LTO soubory={helper_lto_files}"
        )
    lines.append("")
    lines.append("Finalni whole-program LTO (zaverecny link Toru):")
    if final_lto_result:
        pk = {tuple(k.split("\t", 1)): v for k, v in final_lto_result["phase_kind"].items()}
        lines.append(
            f"  LTRANS JSON: {final_lto_result['files']} souboru, "
            f"{final_lto_result['remarks']} poznamek, {final_lto_result['detailed']} vybranych rozhodnuti"
        )
        lines.append(
            f"  success={pk.get(('LTO-final', 'success'), 0)}, "
            f"failure={pk.get(('LTO-final', 'failure'), 0)}, note={pk.get(('LTO-final', 'note'), 0)}"
        )
    else:
        lines.append("  Nezachyceno (starsi build ZIP bez samostatnych final-LTO archivu).")
    if ipa_result:
        stages = ", ".join(f"{key}={value}" for key, value in sorted(ipa_result["stage_counts"].items()))
        lines.append(
            f"  IPA dumpy: {ipa_result['files']} souboru ({stages}), "
            f"inline dumpy={ipa_result['inline_files']}, "
            f"rozbalena velikost={ipa_result['bytes']} B"
        )
    if ipa_result:
        lines.append("  Raw WPA/LTRANS dumpy jsou zachovany v lto/tor-lto-ipa-dumps.tar.gz.")
    else:
        lines.append("  WPA/LTRANS dumpy nejsou v tomto vstupnim ZIPu k dispozici.")
    if final_lto_result:
        lines.append("  Final LTO skupina se urcuje podle location.file v LTRANS JSON; jde o lokaci remarku, ne vzdy o vlastnika optimalizovane funkce.")
        lines.append("  Inline/fortify/system header remarks jsou vedeny jako system/toolchain a nepripisuji se automaticky OpenSSL/Toru.")
        lines.append("  Detail optimizer/tor-final-lto-optimizations.csv obsahuje i sloupec ModulPodleLokace.")
        lines.append("  final-lto-location-modules.csv obsahuje raw remarks a unikatni rozhodnuti seskupene podle zdrojove lokace.")
        lines.append("  final-lto-location-decisions.csv a final-lto-location-files.csv rozkladaji unikatni success/failure zaznamy podle lokace.")
        lines.append("  Systemove hlavicky jsou oddeleny; neznamy zdroj neni automaticky prirazen Toru.")
    lines.append("")
    lines.append("Vsech 7 GCC-PGO komponent musi mit vlastni opt-record archiv; stats.py pri chybejicim nebo prazdnem archivu skonci chybou.")
    lines.append("")
    lines.append("Build diagnostika po modulech (pocet v zachycenem build logu):")
    for module in MODULES:
        d = build_diag[module]
        lines.append(
            f"  {module:9} : coverage-mismatch={d['coverage_mismatch']}, "
            f"missing-profile={d['missing_profile']}, not-found={d['profile_not_found']}, "
            f"-fprofile-use={d['fprofile_use_mentions']}"
        )
    lines.append("")
    lines.append("Soubory v statistics.zip:")
    if (result / "profiles").exists():
        lines.append("  profiles/* - raw GCNO/GCDA, function and arc counters, compatibility inventory")
    lines.append("  pgo-module-summary.csv    - hlavni prehled PGO pro Tor + vsechny PGO knihovny")
    lines.append("  profiles.csv              - kolik .gcda mel kazdy PGO modul pri sestaveni test")
    lines.append("  build-diagnostics.csv     - PGO warningy a pritomnost profile-use voleb v build logu")
    lines.append("  optimizer-summary.csv     - oddelena kompilace, build probes, pomocne LTO a finalni Tor LTO")
    lines.append("  component-lto-inventory.csv - konkretni pomocne/probe LTO cile uvnitr sestaveni komponent")
    lines.append("  optimizer-counts.csv      - inlining/vectorizace/unroll/specializace/profil podle faze a vysledku")
    lines.append("  quality-counts.csv        - GCC count.quality rozdeleni")
    lines.append("  optimizer/*-optimizations.csv - konkretni rozhodnuti test kompilatoru")
    if final_lto_result:
        lines.append("  optimizer/tor-final-lto-optimizations.csv - rozhodnuti z LTRANS zaverecneho Tor linku")
        lines.append("  lto/tor-lto-opt-records.tar.gz - puvodni machine-readable LTRANS JSON")
        lines.append("  lto-final-summary.csv - souhrn machine-readable final LTO zaznamu")
        lines.append("  final-lto-location-modules.csv - finalni WPA/LTRANS remarks a unikatni rozhodnuti podle zdrojove lokace")
        lines.append("  final-lto-location-decisions.csv - finalni rozhodnuti podle lokacni skupiny/kategorie/vysledku")
        lines.append("  final-lto-location-files.csv - detail finalnich rozhodnuti podle zdrojoveho souboru")
    if ipa_result:
        lines.append("  lto/tor-lto-ipa-dumps.tar.gz - kompletni WPA/LTRANS IPA dumpy vcetne cross-module rozhodnuti")
        lines.append("  lto/ipa-dump-inventory.csv - inventar IPA dumpu podle faze a pruchodu")
    lines.append("  build-pgo/*.txt           - vyfiltrovane PGO diagnosticke radky z build logu")
    lines.append("  test-summaries/*         - puvodni PGO/runtime souhrny primo z test ZIPu")
    lines.append("")
    lines.append("Poznamka: pocty optimizer remarks nejsou benchmark a samy o sobe neprokazuji zrychleni.")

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


def profile_analysis(root,result,instance,gen_path,pgo_path,expected):
    dest=result/'profiles'; dest.mkdir()
    gen=gen_path or root/f'{instance}-gen-build-logs.zip'
    if not gen.is_file() and gen_path is None:
        gen=root/f'{instance}_gen.tar'
    pgo=pgo_path or root/'pgo'
    if not gen.is_file() or not pgo.exists():
        raise ValueError(f'GCNO/GCDA inputs missing: {gen}, {pgo}. Supply --gen and --pgo, or --skip-profile-analysis.')
    notes={}; data={}; rawnotes={}
    def read_notes_zip(z):
        for module in MODULES:
            matches=[n for n in z.namelist() if n.rsplit('/',1)[-1]==module+'-gcno.tar.gz']
            if len(matches)!=1: raise ValueError(f'GCNO archive missing/ambiguous: {module}')
            blob=z.read(matches[0]); rawnotes[module]=blob
            with tarfile.open(fileobj=io.BytesIO(blob),mode='r:gz') as t:
                for m in t:
                    if m.isfile() and m.name.endswith('.gcno'):
                        key=profile_key(m.name,module,True)
                        if key in notes: raise ValueError('Duplicate GCNO: '+key)
                        notes[key]=t.extractfile(m).read()
    if gen.suffix.lower()=='.zip':
        with ZipFile(gen) as z: read_notes_zip(z)
    else:
        # Docker save TAR: locate the embedded GEN build-log ZIP, not arbitrary layer files.
        found=[]
        with tarfile.open(gen,'r:*') as outer:
            for m in outer:
                if not m.isfile(): continue
                if m.name.endswith('build-logs.zip'):
                    found.append(outer.extractfile(m).read()); continue
                if not (m.name.endswith('/layer.tar') or m.name.startswith('blobs/sha256/')): continue
                try:
                    with tarfile.open(fileobj=outer.extractfile(m),mode='r|*') as layer:
                        for item in layer:
                            if item.isfile() and item.name.lstrip('./').startswith('build-logs/') and item.name.endswith('build-logs.zip'):
                                found.append(layer.extractfile(item).read())
                except tarfile.ReadError: continue
        unique={hashlib.sha256(b).digest():b for b in found}
        if len(unique)!=1: raise ValueError('GEN TAR has no unique build-logs ZIP; export GEN build logs separately')
        with ZipFile(io.BytesIO(next(iter(unique.values())))) as z: read_notes_zip(z)
    def add(name,b):
        normalized=name.replace('\\','/').replace('#','/')
        for module in MODULES:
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
        with tarfile.open(pgo,'r:*') as t:
            for m in t:
                if m.isfile() and m.name.endswith('.gcda'): add(m.name,t.extractfile(m).read())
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
    for module in MODULES:
        k=PROFILE_ROOTS[module]; lines.append(f'{module}: GCDA={module_counts[k]}, TEST expected={expected.get(k)}')
        if module_counts[k]!=expected.get(k): lines.append('WARNING: input count differs from TEST')
    (dest/'profile-validation.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('GCOV profile analysis:',dict(counts),flush=True)


def find_default_input(root: Path, instance: str) -> Path:
    preferred = root / f"{instance}-test-build-logs.zip"
    if preferred.is_file():
        return preferred
    raise FileNotFoundError(f"Chybi {preferred.name}.")


def make_statistics(
    root: Path,
    archive_path: Path,
    output_path: Path,
    instance: str,
    jobs: int,
    interval: int,
    require_lto: bool = False,
    gen_path: Path | None = None, pgo_path: Path | None = None, skip_profile_analysis: bool = False,
) -> None:
    started = time.monotonic()
    archive_path = archive_path.resolve()
    if not archive_path.is_file():
        raise FileNotFoundError(f"Chybi {archive_path}")

    # Basic ZIP validation before starting expensive workers.
    with ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        if "pgo-input-summary.txt" not in names:
            raise ValueError("Ve test ZIPu chybi pgo-input-summary.txt.")
        missing_logs = [BUILD_LOGS[m] for m in MODULES if BUILD_LOGS[m] not in names]
        if missing_logs:
            raise ValueError("Ve test ZIPu chybi build logy: " + ", ".join(missing_logs))
        required_opt = [
            item
            for m in MODULES
            for item in (f"{m}-opt-records.tar.gz", f"{m}-opt-record-summary.txt")
        ]
        missing_opt = [name for name in required_opt if name not in names]
        if missing_opt:
            raise ValueError(
                "test nema kompletni optimizer records pro vsechny PGO moduly. Chybi: "
                + ", ".join(missing_opt)
            )
        lto_present = [name for name in FINAL_LTO_ARTIFACTS if name in names]
        if lto_present and len(lto_present) != len(FINAL_LTO_ARTIFACTS):
            missing_lto = [name for name in FINAL_LTO_ARTIFACTS if name not in names]
            raise ValueError("Final Tor LTO diagnostika je neuplna. Chybi: " + ", ".join(missing_lto))
        if require_lto and len(lto_present) != len(FINAL_LTO_ARTIFACTS):
            raise ValueError(
                "Vstupni build ZIP nema kompletni final Tor LTO diagnostiku. "
                "Je potreba pouzit Dockerfile s PGO_OPT_RECORD=1. Chybi: "
                + ", ".join(name for name in FINAL_LTO_ARTIFACTS if name not in names)
            )

    with tempfile.TemporaryDirectory(prefix=f"{instance}-test-stats-") as scratch_dir:
        scratch = Path(scratch_dir)
        result = scratch / "result"
        result.mkdir(parents=True, exist_ok=True)

        raw = copy_raw_summaries(archive_path, result)
        profiles = write_profile_csv(result, raw.get("pgo-input-summary.txt", ""))
        build_diag = write_build_diagnostics(archive_path, result)
        if not skip_profile_analysis:
            profile_analysis(root,result,instance,gen_path,pgo_path,profiles)

        final_lto_result = None
        ipa_result = None
        with ZipFile(archive_path) as archive:
            names = set(archive.namelist())
        if all(name in names for name in FINAL_LTO_ARTIFACTS):
            final_lto_result = process_final_lto_optimizer_records(archive_path, result)
            ipa_result = process_final_lto_ipa_dumps(archive_path, result)
        else:
            print("POZNAMKA: vstup neobsahuje final Tor LTO dumpy; zpracovavam starsi format ZIPu.", flush=True)

        opt_modules = list(MODULES)
        workers = min(max(1, jobs), len(opt_modules))
        print(
            f"{instance.upper()} test: {len(MODULES)} GCC-PGO modulu + "
            f"{'finalni Tor LTO' if final_lto_result else 'legacy bez finalniho LTO'}, "
            "zadny nopgo build.",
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
                            f"[{time.monotonic()-started:6.1f} s] {module:9} {value:5} opt-record souboru",
                            flush=True,
                        )
                for future in ready:
                    module = pending.pop(future)
                    optimizer_results[module] = future.result()
                    print(f"[{time.monotonic()-started:6.1f} s] {module:9} hotovo", flush=True)

        # Keep deterministic module order in every output.
        optimizer_results = {module: optimizer_results[module] for module in MODULES}
        write_optimizer_summaries(result, optimizer_results, final_lto_result)
        write_module_summary(result, profiles, optimizer_results, build_diag)
        write_summary(
            result, archive_path, instance, profiles, optimizer_results, build_diag, raw,
            final_lto_result, ipa_result,
        )

        # Move per-module optimizer CSVs under result/optimizer/.
        worker_optimizer = scratch / "optimizer"
        target_optimizer = result / "optimizer"
        target_optimizer.mkdir(parents=True, exist_ok=True)
        if worker_optimizer.exists():
            for file in worker_optimizer.glob("*.csv"):
                shutil.move(str(file), target_optimizer / file.name)

        metadata = [
            "script=stats.py (component helper-LTO separation + final whole-program source attribution)",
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

    print(f"Hotovo za {time.monotonic()-started:.1f} s: {output_path}", flush=True)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=Path.cwd(), help=r"pracovni adresar, typicky C:\Work\Alpha nebo C:\Work\Beta")
    cli.add_argument("--instance", choices=("alpha", "beta"), help="default se vezme z nazvu adresare Alpha/Beta")
    cli.add_argument("--input", type=Path, help="test build-log ZIP; default <instance>-test-build-logs.zip")
    cli.add_argument("--output", type=Path, help="vystupni ZIP; default <root>/statistics.zip")
    cli.add_argument("--jobs", type=int, default=min(7, os.cpu_count() or 1), help="paralelni moduly; max 7")
    cli.add_argument("--progress", type=int, default=100, help="prubeh po N opt-record souborech")
    cli.add_argument(
        "--require-lto", action="store_true",
        help="vyzaduje vsechny ctyri archivy/souhrny zaverecneho Tor LTO (doporuceno pro nove Dockerfiles)",
    )
    cli.add_argument("--gen", type=Path, help="GEN build-log ZIP or Docker save TAR")
    cli.add_argument("--pgo", type=Path, help="Exact TEST GCDA input directory, ZIP or TAR")
    cli.add_argument("--skip-profile-analysis", action="store_true", help="Legacy optimizer-only statistics")
    args = cli.parse_args()

    if sys.version_info < (3, 10):
        cli.error("Je potreba CPython 3.10 nebo novejsi.")
    if args.jobs < 1 or args.progress < 1:
        cli.error("--jobs a --progress musi byt kladna cisla.")

    root = args.root.expanduser().resolve()
    instance = args.instance or root.name.lower()
    if instance not in ("alpha", "beta"):
        cli.error(r"Spust z C:\Work\Alpha nebo C:\Work\Beta, pripadne zadej --instance alpha|beta.")

    if args.input:
        archive_path = args.input.expanduser()
        if not archive_path.is_absolute():
            archive_path = root / archive_path
    else:
        archive_path = find_default_input(root, instance)

    if args.output:
        output_path = args.output.expanduser()
        if not output_path.is_absolute():
            output_path = root / output_path
    else:
        output_name = "alpha_pgo_statistics.zip" if instance == "alpha" else "beta_pgo_statistics.zip"
        output_path = root / output_name

    make_statistics(
        root, archive_path, output_path, instance, min(args.jobs, 7), args.progress,
        require_lto=args.require_lto,
        gen_path=(root / args.gen) if args.gen else None, pgo_path=(root / args.pgo) if args.pgo else None, skip_profile_analysis=args.skip_profile_analysis,
    )


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("Preruseno. Nedokonceny statistics.zip nebyl prepsan.")
    except Exception as exc:
        raise SystemExit(f"CHYBA: {exc}") from exc
