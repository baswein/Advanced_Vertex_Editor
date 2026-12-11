#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compile Qt Linguist .ts translation files into binary .qm files.

Uses `lrelease` when available on PATH, and falls back to a pure-Python
Qt .qm writer so translation builds work inside minimal QGIS environments.
"""

import argparse
import glob
import os
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from typing import List, Tuple

QM_MAGIC = b"\x3c\xb8\x64\x18\xca\xef\x9c\x95\xcd\x21\x1c\xbf\x60\xa1\xbd\xdd"


def _elf_hash(data: bytes) -> int:
    h = 0
    for b in data:
        h = ((h << 4) + b) & 0xFFFFFFFF
        g = h & 0xF0000000
        if g:
            h ^= g >> 24
        h &= ~g & 0xFFFFFFFF
    return h if h != 0 else 1


def parse_ts_file(ts_path: str, include_unfinished: bool = False) -> List[Tuple[str, str, str, str]]:
    """Parse a .ts XML file into a list of (context, source, comment, translation) tuples."""
    tree = ET.parse(ts_path)
    root = tree.getroot()
    entries: List[Tuple[str, str, str, str]] = []

    for ctx_el in root.findall("context"):
        name_el = ctx_el.find("name")
        ctx_name = name_el.text or "" if name_el is not None else ""
        for msg_el in ctx_el.findall("message"):
            src_el = msg_el.find("source")
            tr_el = msg_el.find("translation")
            cmt_el = msg_el.find("comment")
            if src_el is None or tr_el is None:
                continue
            tr_type = tr_el.attrib.get("type", "")
            if tr_type == "obsolete" or tr_type == "vanished":
                continue
            if tr_type == "unfinished" and not include_unfinished:
                continue
            src_text = src_el.text or ""
            tr_text = tr_el.text or ""
            if not tr_text:
                continue
            cmt_text = (cmt_el.text or "") if cmt_el is not None else ""
            entries.append((ctx_name, src_text, cmt_text, tr_text))

    return entries


def build_qm_bytes(entries: List[Tuple[str, str, str, str]]) -> bytes:
    """Serialize translation tuples into Qt's binary .qm format."""
    msg_buf = bytearray()
    hash_entries = []

    for ctx, src, cmt, tr in entries:
        offset = len(msg_buf)
        src_b = src.encode("utf-8")
        ctx_b = ctx.encode("utf-8")
        cmt_b = cmt.encode("utf-8")
        tr_b = tr.encode("utf-16-be")

        # Tag_Translation (0x03)
        msg_buf.append(0x03)
        msg_buf.extend(struct.pack(">I", len(tr_b)))
        msg_buf.extend(tr_b)

        # Tag_SourceText (0x06)
        msg_buf.append(0x06)
        msg_buf.extend(struct.pack(">I", len(src_b)))
        msg_buf.extend(src_b)

        # Tag_Context (0x07)
        msg_buf.append(0x07)
        msg_buf.extend(struct.pack(">I", len(ctx_b)))
        msg_buf.extend(ctx_b)

        if cmt_b:
            # Tag_Comment (0x08)
            msg_buf.append(0x08)
            msg_buf.extend(struct.pack(">I", len(cmt_b)))
            msg_buf.extend(cmt_b)

        # Tag_End (0x01)
        msg_buf.append(0x01)
        hash_entries.append((_elf_hash(src_b + cmt_b), offset))

    hash_entries.sort(key=lambda item: (item[0], item[1]))
    hash_buf = bytearray()
    for h, off in hash_entries:
        hash_buf.extend(struct.pack(">II", h, off))

    out = bytearray(QM_MAGIC)
    if hash_buf:
        out.append(0x42)  # Tag_Hashes
        out.extend(struct.pack(">I", len(hash_buf)))
        out.extend(hash_buf)
    if msg_buf:
        out.append(0x69)  # Tag_Messages
        out.extend(struct.pack(">I", len(msg_buf)))
        out.extend(msg_buf)
    return bytes(out)


def compile_ts_to_qm(ts_path: str, qm_path: str = "", include_unfinished: bool = False) -> str:
    """Compile a single .ts file to .qm, returning the output path."""
    if not qm_path:
        base, _ = os.path.splitext(ts_path)
        qm_path = f"{base}.qm"

    lrelease = shutil.which("lrelease") or shutil.which("lrelease-qt6") or shutil.which("lrelease-qt5")
    if lrelease and not include_unfinished:
        subprocess.run([lrelease, ts_path, "-qm", qm_path], check=True)
        return qm_path

    entries = parse_ts_file(ts_path, include_unfinished=include_unfinished)
    qm_data = build_qm_bytes(entries)
    with open(qm_path, "wb") as fh:
        fh.write(qm_data)
    return qm_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Compile Qt .ts files into .qm files.")
    parser.add_argument("files", nargs="+", help="One or more .ts file paths or glob patterns")
    parser.add_argument(
        "--include-unfinished",
        action="store_true",
        help="Include translations still marked type='unfinished'",
    )
    args = parser.parse_args(argv)

    ts_files: List[str] = []
    for pattern in args.files:
        matched = sorted(glob.glob(pattern))
        ts_files.extend(matched if matched else [pattern])

    for ts_path in ts_files:
        if not os.path.exists(ts_path):
            print(f"Warning: {ts_path} does not exist, skipping.", file=sys.stderr)
            continue
        qm_path = compile_ts_to_qm(ts_path, include_unfinished=args.include_unfinished)
        print(f"Compiled {ts_path} -> {qm_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
