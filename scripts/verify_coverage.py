#!/usr/bin/env python3
"""Corpus ingestion verification script for Hz. Ömer Akademik Portalı.

Asserts:
  1. 16/16 books present (unless --allow-missing-fayda is specified)
  2. Every book word retention >= 98.5% (after hyphenation joins & stripped page headers/dividers)
  3. 0 empty chapters
  4. 0 remaining Ġ, ġ, Ģ, \\xad, \\uf065, \\uf066, \\x07 in output HTML
  5. Valid catalog.json, symposium.json, and prev/next chapter links
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, List

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import ingest_corpus as ic  # noqa: E402


FORBIDDEN_CHARS = ["Ġ", "ġ", "Ģ", "\xad", "\uf065", "\uf066", "\x07"]


def normalized_source_word_count(slug: str, raw_text: str) -> int:
    """Compute baseline substantive word count after hyphenation joins & stripped headers/dividers/page nums."""
    text = raw_text
    if slug in ("balci-diplomasi", "haksal-hak-dilli", "bursali-adalet", "azimli-farkli-okumak", "numani-hz-omer", "ramazanoglu-hz-omer"):
        text = ic.rejoin_soft_hyphens(text)
    if slug == "fayda-gayrimuslimler":
        text = ic.clean_fayda_ocr_text(text)
    if slug == "temmavi-sistemler":
        text = text.replace("Ġ", "İ").replace("ġ", "Ş").replace("Ģ", "ş")

    text = ic.clean_pua_symbols(text, preserve_section_hr=(slug == "sallabi"))
    lines = ic.strip_page_noise_lines(text.splitlines(), slug)
    if slug.startswith("sempozyum-"):
        lines = ic.rejoin_turkish_suffix_wraps("\n".join(lines)).splitlines()

    kept_lines: List[str] = []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            continue
        if re.match(r"^-{3,}$", s) or re.match(r"^\*{3,}$", s):
            continue
        if slug == "numani-hz-omer" and i < 15 and re.match(r"^#{1,6}\s*(1=|J l)\s*$", s):
            continue
        if slug == "ramazanoglu-hz-omer":
            if re.match(r"^#{1,6}\s+", s):
                s = re.sub(r"^#{1,6}\s+", "", s)
                s = re.sub(r"\b([A-ZÇĞİÖŞÜÂÎÛ])\s+([a-zçğıöşüA-ZÇĞİÖŞÜÂÎÛ]{2,})", r"\1\2", s)
            if s.startswith("3 ") and len(s) > 5 and not s[2].isdigit():
                s = s[2:].strip()
        s = re.sub(r"^#{1,6}\s+", "", s)
        if s.startswith("> "):
            s = s[2:].strip()
        if re.match(r"^[-•]\s+", s):
            s = s[2:].strip()
        s = ic.strip_md_markers(s)
        if s:
            kept_lines.append(s)

    return ic.count_words(" ".join(kept_lines))


def count_chapter_reflow_metrics(html_str: str) -> tuple:
    """Count remaining mid-sentence <p> breaks and standalone page-number <p>s in chapter HTML."""
    ps = re.findall(r"<p>(.*?)</p>", html_str, re.S)
    plains = [re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", p))).strip() for p in ps]
    mid_breaks = 0
    page_nums = 0
    for i, p in enumerate(plains):
        if re.match(r"^\d{1,4}$", p):
            page_nums += 1
        if i + 1 < len(plains):
            nxt = plains[i + 1]
            # Exclude TOC dot-leaders and index entries (not prose sentences)
            if re.search(r"(?:\.{4,}\s*\d*\s*$|\.{3,}\s+\d+\s*$|\(s\.\s*\d+\)\s*$)", p) or re.match(r"^[^:]{2,55}:\s*\d", p):
                continue
            a_clean = re.sub(r"\s*\[\d+\]\s*$", "", p).strip()
            if a_clean and nxt and a_clean[-1] not in ".!?:;…\"”’)]-" and (nxt[0].islower() or nxt[0] in ",;:.!?)]”’"):
                mid_breaks += 1
    return mid_breaks, page_nums


def verify(allow_missing_fayda: bool = False) -> int:
    catalog_path = os.path.join(ic.OUT_DATA_DIR, "catalog.json")
    symposium_path = os.path.join(ic.OUT_DATA_DIR, "symposium.json")

    if not os.path.isfile(catalog_path) or not os.path.isfile(symposium_path):
        print("[FAIL] Missing catalog.json or symposium.json", file=sys.stderr)
        return 1

    with open(catalog_path, "r", encoding="utf-8") as fh:
        catalog = json.load(fh)
    with open(symposium_path, "r", encoding="utf-8") as fh:
        symposium = json.load(fh)

    books = catalog.get("books", [])
    expected_books = 15 if (allow_missing_fayda and not os.path.isfile(ic.FAYDA_OCR_PATH)) else 16
    if len(books) < expected_books or catalog.get("totalBooks") != len(books):
        print(f"[FAIL] Expected {expected_books} books, found {len(books)} (totalBooks={catalog.get('totalBooks')})", file=sys.stderr)
        return 1

    corpus_files = ic.resolve_corpus_files()
    cfg_by_slug = {b["slug"]: b for b in ic.BOOKS_CONFIG}

    failures: List[str] = []
    rows: List[str] = []
    total_src_words = 0
    total_out_words = 0
    total_chapters = 0
    total_mid_breaks = 0
    total_page_nums = 0

    for b in books:
        slug = b["slug"]
        cfg = cfg_by_slug.get(slug)
        if not cfg:
            failures.append(f"Unknown book slug in catalog: {slug}")
            continue

        if cfg["filename"] == "__TDV_MHTML__":
            with open(ic.TDV_MHTML_PATH, "rb") as fh:
                m_blocks = ic.extract_tdv_mcontent_html(fh.read())
            src_words = sum(ic.count_words(ic.html_to_plain(blk)) for blk in m_blocks)
        else:
            if cfg["filename"] == "__FAYDA_OCR__":
                src_path = ic.FAYDA_OCR_PATH
            else:
                src_path = corpus_files[unicodedata.normalize("NFC", cfg["filename"])]

            with open(src_path, "r", encoding="utf-8", errors="replace") as fh:
                raw_text = fh.read()

            src_words = normalized_source_word_count(slug, raw_text)
        chapters = b.get("chapters", [])
        out_words = 0
        empty_ch = 0
        book_mid_breaks = 0
        book_page_nums = 0
        bad_chars_found = set()

        for idx, ch_meta in enumerate(chapters):
            ch_file = os.path.join(ic.OUT_BOOKS_DIR, slug, f"{ch_meta['slug']}.json")
            if not os.path.isfile(ch_file):
                failures.append(f"Missing chapter file: {ch_file}")
                continue
            with open(ch_file, "r", encoding="utf-8") as fh:
                ch = json.load(fh)

            html_str = ch.get("html", "")
            plain = ic.html_to_plain(html_str)
            wc = ic.count_words(plain)
            if wc == 0 or not html_str.strip():
                empty_ch += 1
            out_words += wc

            mb, pn = count_chapter_reflow_metrics(html_str)
            book_mid_breaks += mb
            book_page_nums += pn

            for fc in FORBIDDEN_CHARS:
                if fc in html_str:
                    bad_chars_found.add(repr(fc))

            # Check prev/next links
            if idx == 0 and ch.get("prev") is not None:
                failures.append(f"{slug}/{ch_meta['slug']}: first chapter has non-null prev")
            if idx > 0 and (not ch.get("prev") or ch["prev"]["slug"] != chapters[idx - 1]["slug"]):
                failures.append(f"{slug}/{ch_meta['slug']}: broken prev link")
            if idx == len(chapters) - 1 and ch.get("next") is not None:
                failures.append(f"{slug}/{ch_meta['slug']}: last chapter has non-null next")
            if idx + 1 < len(chapters) and (not ch.get("next") or ch["next"]["slug"] != chapters[idx + 1]["slug"]):
                failures.append(f"{slug}/{ch_meta['slug']}: broken next link")

        retention = (out_words / src_words * 100.0) if src_words > 0 else 0.0
        total_src_words += src_words
        total_out_words += out_words
        total_chapters += len(chapters)
        total_mid_breaks += book_mid_breaks
        total_page_nums += book_page_nums

        if empty_ch > 0:
            failures.append(f"{slug}: {empty_ch} empty chapters")
        if bad_chars_found:
            failures.append(f"{slug}: forbidden chars in HTML: {sorted(bad_chars_found)}")
        if retention < 98.5:
            failures.append(f"{slug}: word retention {retention:.2f}% < 98.5% (src={src_words}, out={out_words})")
        if b.get("wordCount") != out_words:
            failures.append(f"{slug}: catalog wordCount mismatch ({b.get('wordCount')} != {out_words})")

        rows.append(
            f"| {slug:<28} | {len(chapters):>8} | {src_words:>9,d} | {out_words:>9,d} | {retention:>8.2f}% | {book_mid_breaks:>6} | {book_page_nums:>5} | {empty_ch:>5} | {len(bad_chars_found):>3} |"
        )

    # Validate symposium.json
    valid_themes = set(ic.THEMES)
    for sp in symposium:
        if sp.get("theme") not in valid_themes:
            failures.append(f"Invalid symposium theme: {sp.get('slug')} -> {sp.get('theme')}")
        expected_href = f"/kutuphane/{sp['bookSlug']}/{sp['slug']}/"
        if sp.get("href") != expected_href:
            failures.append(f"Symposium href mismatch: {sp.get('href')} != {expected_href}")

    overall_ret = (total_out_words / total_src_words * 100.0) if total_src_words > 0 else 0.0

    if total_mid_breaks >= 600:
        failures.append(f"Total mid-sentence <p> breaks {total_mid_breaks} >= 600")
    if total_page_nums >= 30:
        failures.append(f"Total standalone page-number <p>s {total_page_nums} >= 30")

    print("| Book Slug                    | Chapters | Src Words | Out Words | Retention | MidBrk | PgNum | Empty | Bad |")
    print("|------------------------------|----------|-----------|-----------|-----------|--------|-------|-------|-----|")
    for r in rows:
        print(r)
    print(f"\nTotals: {len(books)} books | {total_chapters} chapters | src={total_src_words:,d} | out={total_out_words:,d} | retention={overall_ret:.2f}% | mid_breaks={total_mid_breaks} | page_nums={total_page_nums} | symposium_papers={len(symposium)}")

    if failures:
        print("\n[FAIL] Verification errors:")
        for f in failures:
            print("  -", f)
        return 1

    print("\n[PASS] All coverage, hygiene, and schema assertions passed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Hz. Ömer corpus ingestion coverage and hygiene.")
    parser.add_argument("--allow-missing-fayda", action="store_true", help="Allow 14/15 books if fayda-ocr.txt is not yet staged.")
    args = parser.parse_args()
    return verify(allow_missing_fayda=args.allow_missing_fayda)


if __name__ == "__main__":
    raise SystemExit(main())
