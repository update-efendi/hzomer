#!/usr/bin/env python3
"""Data ingestion pipeline for Hz. Ömer Akademik Portalı.

Reads the 14 source Markdown books in the workspace root plus
`site/data-raw/fayda-ocr.txt` (15 sources total), normalizes OCR/encoding
artifacts without altering substantive text, splits each work into logical
chapters with pre-rendered safe HTML, and writes:
  - site/src/data/books/<book-slug>/<chapter-slug>.json
  - site/src/data/catalog.json
  - site/src/data/symposium.json
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import email
import html as html_lib
from html.parser import HTMLParser
import json
import os
import re
import shutil
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Tuple


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.dirname(SCRIPT_DIR)
CORPUS_DIR = os.path.dirname(SITE_DIR)
DATA_RAW_DIR = os.path.join(SITE_DIR, "data-raw")
OUT_DATA_DIR = os.path.join(SITE_DIR, "src", "data")
OUT_BOOKS_DIR = os.path.join(OUT_DATA_DIR, "books")
FAYDA_OCR_PATH = os.path.join(DATA_RAW_DIR, "fayda-ocr.txt")
TDV_MHTML_PATH = os.path.join(DATA_RAW_DIR, "tdv-omer.mhtml")

TR_LOWER_MAP = str.maketrans("IİŞĞÜÖÇÂÎÛ", "ıişğüöçâîû")

THEMES = [
    "Hayatı & Siyer",
    "Yönetim & Devlet",
    "İktisat & Toprak",
    "Fıkıh & Hukuk",
    "Toplum & İlişkiler",
    "İlim & Kültür",
]

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
ARABIC_RUN_RE = re.compile(
    r"([\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\uFD3E\uFD3F]"
    r"(?:[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\uFD3E\uFD3F\s\u060C\u061B\u061F\u0640\u0660-\u0669]*"
    r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\uFD3E\uFD3F])?)"
)


def tr_lower(text: str) -> str:
    return text.translate(TR_LOWER_MAP).lower()


def slugify(text: str, max_len: int = 72) -> str:
    s = unicodedata.normalize("NFC", tr_lower(text))
    repl = {
        "ç": "c",
        "ğ": "g",
        "ı": "i",
        "ö": "o",
        "ş": "s",
        "ü": "u",
        "â": "a",
        "î": "i",
        "û": "u",
        "é": "e",
        "ê": "e",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        s = "bolum"
    if len(s) > max_len:
        s = s[:max_len].rstrip("-")
    return s or "bolum"


def unique_slug(base: str, used: set) -> str:
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}-{n}"
        n += 1
    used.add(cand)
    return cand


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def html_to_plain(html_str: str) -> str:
    block_spaced = re.sub(r"</?(?:p|h[1-6]|li|blockquote|hr|ul|ol|br)\b[^>]*>", " ", html_str)
    no_tags = re.sub(r"<[^>]+>", "", block_spaced)
    return html_lib.unescape(no_tags)


def resolve_corpus_files() -> Dict[str, str]:
    """Return NFC-normalized filename -> full path mapping for macOS NFD/NFC safety."""
    mapping: Dict[str, str] = {}
    for fname in os.listdir(CORPUS_DIR):
        full = os.path.join(CORPUS_DIR, fname)
        if os.path.isfile(full):
            mapping[unicodedata.normalize("NFC", fname)] = full
    return mapping


def rejoin_soft_hyphens(text: str) -> str:
    # Handle **...word\xad**\n\n**cont...** (e.g. Bursalı bolded Takdim lines)
    def _join_bold_hyph(m: re.Match) -> str:
        w1, w2, c1, c2 = m.group(1), m.group(2) or "", m.group(3) or "", m.group(4)
        if w2 and w2 == c2:
            return w1 + c2 if False else w1 + c1
        return w1 + w2 + c2 + c1

    text = re.sub(
        r"([a-zçğıöşüA-ZÇĞİÖŞÜâîûÂÎÛ’'])[ \t]*\xad[ \t]*(\*{1,2}|_{1,2})[ \t]*\r?\n+"
        r"(?:[ \t]*---[ \t]*\r?\n+|[ \t]*\d{1,4}[ \t]*\r?\n+)*"
        r"[ \t]*(\*{1,2}|_{1,2})[ \t]*([a-zçğıöşüâîûA-ZÇĞİÖŞÜ])",
        lambda m: (
            m.group(1) + m.group(4)
            if m.group(2) == m.group(3)
            else m.group(1) + m.group(2) + m.group(3) + m.group(4)
        ),
        text,
    )
    # Cross-blank-line / cross-page-break soft-hyphen rejoin
    text = re.sub(
        r"([a-zçğıöşüA-ZÇĞİÖŞÜâîûÂÎÛ’'])[ \t]*\xad[ \t]*\r?\n+"
        r"(?:[ \t]*---[ \t]*\r?\n+|[ \t]*\d{1,4}[ \t]*\r?\n+)*"
        r"[ \t]*([a-zçğıöşüâîûA-ZÇĞİÖŞÜ])",
        r"\1\2",
        text,
    )
    text = re.sub(r"(\S)[ \t]*\xad[ \t]*\r?\n+[ \t]*(\S)", r"\1\2", text)
    return text.replace("\xad", "")


def clean_pua_symbols(text: str, *, preserve_section_hr: bool = False) -> str:
    hr_tok = "<<<SECTION_HR>>>" if preserve_section_hr else "---"
    text = text.replace("\uf065\uf066", hr_tok).replace("\uf065", hr_tok).replace("\uf066", "")
    text = text.replace("\uf02a", "*").replace("\uf0b7", "•").replace("\uf0fc", "•")
    text = text.replace("\uf0e0", "•").replace("\uf0d8", "•").replace("\uf0ad", "-")
    text = text.replace("\x07", "")
    return text


TURKISH_WRAP_SUFFIXES = (
    "manları", "manların", "manlara", "manlar", "manlık", "manlı", "man",
    "larını", "lerini", "larına", "lerine", "lardan", "lerden", "larda", "lerde", "ların", "lerin", "ları", "leri",
    "masıyla", "mesiyle", "masını", "mesini", "masına", "mesine", "maları", "meleri", "ması", "mesi",
    "maktadır", "mektedir", "makta", "mekte", "mıştır", "miştir", "muştur", "müştür",
    "dığını", "diğini", "duğunu", "düğünü", "dığında", "diğinde", "duğunda", "düğünde",
    "tığını", "tiği", "tığı", "tiği", "tuğu", "tüğü", "dığı", "diği", "duğu", "düğü",
    "sından", "sinden", "sında", "sinde", "sını", "sini", "sunu", "sünü", "sına", "sine",
    "lığını", "liğini", "lığına", "liğine", "lığı", "liği", "luğu", "lüğü", "lık", "lik", "luk", "lük",
    "ğında", "ğinde", "ğına", "ğine", "ğını", "ğini", "ğı", "ği", "ğu", "ğü",
    "acaktır", "ecektir", "acak", "ecek", "ınca", "ince", "unca", "ünce", "arak", "erek",
    "mıştır", "miştir", "mış", "miş", "muş", "müş", "dır", "dir", "dur", "dür", "tır", "tir", "tur", "tür",
    "yla", "yle", "sız", "siz", "suz", "süz", "ulması", "ülmesi", "ılması", "ilmesi",
)
TURKISH_WRAP_RX = re.compile(
    r"([a-zçğıöşüâîû]{2,})[ \t]*\r?\n+[ \t]*("
    + "|".join(sorted(TURKISH_WRAP_SUFFIXES, key=len, reverse=True))
    + r")\b"
)


def rejoin_turkish_suffix_wraps(text: str) -> str:
    return TURKISH_WRAP_RX.sub(r"\1\2", text)


def is_book_running_header(line: str, slug: str, line_idx: int) -> bool:
    s = line.strip()
    plain = strip_md_markers(s)
    if not plain:
        return False
    if slug == "sallabi":
        return bool(is_sallabi_running_header(line) or plain == "boş sayfa")
    if slug.startswith("sempozyum-"):
        return is_symposium_running_header(line)
    if slug == "balci-diplomasi":
        return bool(
            re.match(r"^\d{1,3}\s+Hz\.\s*[ÖOöoô]mer\s+Döneminde\s+Diplomas[iı]$", plain)
            or re.match(r"^Hz\.\s*[ÖOöoô]mer\s+Döneminde\s+Diplomatik\s+(?:İlişkiler|Organizasyon|ilişkiler|İlişkileri)\s+\d{1,3}$", plain)
            or re.match(r"^(?:G[iı]r[iııt][şs]|Sonuç|Kaynakça|İçindekiler|Dizin)\s+\d{1,3}$", plain, re.I)
            or (plain in ("Sonuç", "Kaynakça") and re.match(r"^\*\*.*\*\*$", s) and line_idx < 19000)
        )
    if slug == "bursali-adalet":
        return bool(
            re.match(r"^Hak ve Ad[aâ]let Güneşi Hazret-i Ömer$", plain)
            or (line_idx > 180 and re.match(r"^Mustafa Necati Bursal[ıI]$", plain))
        )
    if slug == "azimli-farkli-okumak":
        return bool(
            re.match(r"^(?:\d{1,3}\s+){1,2}Hz\.\s*Ömer$", plain)
            or re.match(
                r"^(?:Hilafeti|Fetihler|Şam Cephesi|İslam Öncesi|İçindekiler|Önsöz|Giriş|Mısır'ın Fethi|Vefatı|Bibliyografya|Dizin)\s+\d{1,3}(?:\s+\d{1,3})?$",
                plain,
            )
            or re.match(r"^\d{1,3},\s*\d{1,3}$", plain)
        )
    if slug == "numani-hz-omer":
        return bool(
            re.match(r"^Bütün Yönleriy[lIı]e(?:\s+Hz\.\s*Ömer\s+ve\s+Devlet\s+[İI]daresi\s*-\s*F:\s*\d+)?$", plain)
            or re.match(r"^Hz\.\s*[ÖOöoô]mer\s+ve\s+Devlet\s+[İIı]dares[iı]$", plain)
        )
    if slug == "temmavi-sistemler":
        return "Facebook / ücretsiz islami e-kitap indir" in line
    return False


def strip_page_noise_lines(lines: List[str], slug: str) -> List[str]:
    """Strip standalone page numbers (1..999), PDF page-break '---', and running headers."""
    out: List[str] = []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s == "<<<SECTION_HR>>>":
            out.append("---")
            continue
        if re.match(r"^-{3,}$", s):
            continue
        if is_book_running_header(ln, slug, i):
            continue
        plain = strip_md_markers(s)
        # Standalone page number lines (1-3 digits, e.g. '30', '85', '86'), preserving 4-digit years
        if re.match(r"^\d{1,3}$", plain):
            continue
        out.append(ln)
    return out


def wrap_arabic_in_escaped(escaped_html_fragment: str) -> str:
    """Wrap Arabic script runs in <span lang="ar" dir="rtl">...</span> outside HTML tags."""
    parts = re.split(r"(<[^>]+>)", escaped_html_fragment)
    out: List[str] = []
    for part in parts:
        if not part or part.startswith("<"):
            out.append(part)
        elif ARABIC_CHAR_RE.search(part):
            out.append(ARABIC_RUN_RE.sub(r'<span lang="ar" dir="rtl">\1</span>', part))
        else:
            out.append(part)
    return "".join(out)


def format_inline_md(raw_text: str) -> str:
    """Escape raw HTML safely, apply basic inline markdown, and wrap Arabic spans."""
    escaped = html_lib.escape(raw_text, quote=False)
    escaped = re.sub(r"\*\*([^\n*]+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"(?<!\w)_([^_\n]+?)_(?!\w)", r"<em>\1</em>", escaped)
    return wrap_arabic_in_escaped(escaped)


def strip_md_markers(text: str) -> str:
    s = re.sub(r"\*\*([^*]+?)\*\*", r"\1", text)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"\1", s)
    s = re.sub(r"(?<!\w)_([^_]+?)_(?!\w)", r"\1", s)
    s = s.replace("**", "").replace("*", "").replace("__", "")
    return re.sub(r"\s+", " ", s).strip()


def normalize_heading_title(raw: str) -> str:
    s = strip_md_markers(raw)
    s = re.sub(r"^#{1,6}\s*", "", s).strip()
    return re.sub(r"\s+", " ", s).strip()


def _is_special_nonmerge_para(plain: str) -> bool:
    if not plain:
        return True
    if re.match(r"^(?:\[\d{1,4}\]|\d{1,4}[\.\)]\s+|\d{1,4}\s+[A-ZÇĞİÖŞÜ\"\“‘\(]|[*]+\s)", plain):
        return True
    if re.search(r"(?:\.{4,}\s*\d*\s*$|\.{3,}\s+\d+\s*$)", plain) or re.search(r"\(s\.\s*\d+\)\s*$", plain):
        return True
    if re.match(r"^[^:]{2,55}:\s*\d", plain):
        return True
    return False


def _merge_para_strings(a: str, b: str) -> str:
    a_s, b_s = a.strip(), b.strip()
    if a_s.startswith("**") and a_s.endswith("**") and b_s.startswith("**") and b_s.endswith("**"):
        inner_a = a_s[2:-2].strip()
        inner_b = b_s[2:-2].strip()
        if "**" not in inner_a and "**" not in inner_b:
            return f"**{inner_a} {inner_b}**"
    if a_s.startswith("_") and a_s.endswith("_") and b_s.startswith("_") and b_s.endswith("_"):
        inner_a = a_s[1:-1].strip()
        inner_b = b_s[1:-1].strip()
        if "_" not in inner_a and "_" not in inner_b:
            return f"_{inner_a} {inner_b}_"
    return f"{a_s} {b_s}"


ABBREV_END_RE = re.compile(
    r"(?:\b(?:Hz|b|Dr|Prof|Doç|Arş|Gör|bkz|bk|s|c|krş|vd|ö|v|trc|nşr|thk|bs|haz|ed|çev|vs|vb|st|m|h|a\.s|r\.a|s\.a\.v|s\.a\.s|c\.c)\.|[,;]|"
    r"\b(?:ve|ile|veya|ya da|ki|için|gibi|olarak|olan|ancak|fakat|ama|lakin|çünkü|zira|hem|ne))$",
    re.I,
)


def _should_merge_paragraphs(a_raw: str, b_raw: str, *, aggressive_ocr: bool) -> bool:
    a_plain = strip_md_markers(a_raw).strip()
    b_plain = strip_md_markers(b_raw).strip()
    if not a_plain or not b_plain:
        return False
    if _is_special_nonmerge_para(b_plain):
        return False
    if b_plain.startswith(("-", "–", "—", "•")):
        return False
    # Never merge TOC or index entries
    if re.search(r"(?:\.{4,}\s*\d*\s*$|\.{3,}\s+\d+\s*$)", a_plain) or re.search(r"\(s\.\s*\d+\)\s*$", a_plain) or re.match(r"^[^:]{2,55}:\s*\d", a_plain):
        return False

    a_no_fn = re.sub(r"(?:\s*\[\d{1,4}\]|\s*\(\d{1,4}\))+\s*$", "", a_plain).strip()
    if not a_no_fn:
        return False

    # Merge consecutive short Arabic-only harakat fragments (sempozyum-3 PDF quirk)
    if (
        ARABIC_CHAR_RE.search(a_plain)
        and ARABIC_CHAR_RE.search(b_plain)
        and len(a_plain) <= 18
        and len(b_plain) <= 18
        and not re.search(r"[a-zçğıöşüA-ZÇĞİÖŞÜ]", a_plain + b_plain)
    ):
        return True

    # Universal rule: broken mid-sentence continuation
    if a_no_fn[-1] not in ".!?:;…\"”’)]-" and (b_plain[0].islower() or b_plain[0] in ",;:.!?)]”’»"):
        return True

    if ABBREV_END_RE.search(a_no_fn) and not b_plain.isupper():
        return True

    # Double-spaced OCR books: merge wrapped prose lines even when B starts uppercase (e.g. proper noun)
    if aggressive_ocr and len(a_plain) >= 28 and not b_plain.isupper():
        if a_no_fn[-1] not in ".!?:;…\"”’»":
            if a_no_fn[-1] == ")" and len(a_plain) < 42 and b_plain[0].isupper():
                return False
            return True

    return False


def reflow_blocks(
    blocks: List[Tuple[str, Any]],
    *,
    aggressive_ocr: bool = False,
) -> List[Tuple[str, Any]]:
    """Merge broken mid-sentence paragraphs while preserving headings, lists, quotes, and <hr>."""
    if not blocks:
        return blocks
    out: List[Tuple[str, Any]] = []
    for kind, val in blocks:
        if kind == "para" and out and out[-1][0] == "para":
            if _should_merge_paragraphs(out[-1][1], val, aggressive_ocr=aggressive_ocr):
                out[-1] = ("para", _merge_para_strings(out[-1][1], val))
                continue
        out.append((kind, val))
    return out


def render_lines_to_html(
    lines: List[str],
    *,
    heading_level_offset: int = 0,
    allow_bold_subheadings: bool = False,
    bold_heading_min_words: int = 1,
    bold_heading_max_len: int = 95,
    aggressive_ocr: bool = False,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Convert normalized markdown lines into safe HTML and TOC entries."""
    raw_blocks: List[Tuple[str, Any]] = []
    para_buf: List[str] = []
    list_buf: List[str] = []
    list_tag: Optional[str] = None
    quote_buf: List[str] = []

    def flush_para() -> None:
        if not para_buf:
            return
        joined = " ".join(p.strip() for p in para_buf if p.strip())
        para_buf.clear()
        if joined:
            raw_blocks.append(("para", joined))

    def flush_list() -> None:
        nonlocal list_tag
        if not list_buf:
            list_tag = None
            return
        raw_blocks.append(("list", (list_tag or "ul", list(list_buf))))
        list_buf.clear()
        list_tag = None

    def flush_quote() -> None:
        if not quote_buf:
            return
        joined = " ".join(q.strip() for q in quote_buf if q.strip())
        quote_buf.clear()
        if joined:
            raw_blocks.append(("quote", joined))

    for raw in lines:
        s = raw.strip()
        if not s:
            flush_para()
            flush_list()
            flush_quote()
            continue

        if re.match(r"^-{3,}$", s) or re.match(r"^\*{3,}$", s):
            flush_para()
            flush_list()
            flush_quote()
            raw_blocks.append(("hr", ""))
            continue

        m_head = re.match(r"^(#{1,6})\s+(.+)$", s)
        if m_head:
            flush_para()
            flush_list()
            flush_quote()
            hashes = len(m_head.group(1))
            htext = m_head.group(2).strip()
            lvl = 2 if hashes <= 3 else 3
            raw_blocks.append(("heading", (htext, lvl)))
            continue

        if allow_bold_subheadings and re.match(r"^(?:\*\*[^*]+\*\*\s*)+$", s):
            clean_b = strip_md_markers(s)
            if (
                len(clean_b) <= bold_heading_max_len
                and count_words(clean_b) >= bold_heading_min_words
                and not clean_b.endswith((",", ";"))
                and not re.match(r"^\d+[\.,]\s*$", clean_b)
                and not ARABIC_CHAR_RE.search(clean_b)
            ):
                flush_para()
                flush_list()
                flush_quote()
                raw_blocks.append(("heading", (clean_b, 3)))
                continue

        if s.startswith("> "):
            flush_para()
            flush_list()
            quote_buf.append(s[2:].strip())
            continue

        m_ul = re.match(r"^[-•]\s+(.+)$", s)
        if m_ul:
            flush_para()
            flush_quote()
            if list_tag == "ol":
                flush_list()
            list_tag = "ul"
            list_buf.append(m_ul.group(1).strip())
            continue

        flush_list()
        flush_quote()
        para_buf.append(s)

    flush_para()
    flush_list()
    flush_quote()

    reflowed = reflow_blocks(raw_blocks, aggressive_ocr=aggressive_ocr)

    html_blocks: List[str] = []
    toc: List[Dict[str, Any]] = []
    used_ids: set = set()

    for kind, val in reflowed:
        if kind == "hr":
            html_blocks.append("<hr>")
        elif kind == "heading":
            htext, level = val
            clean_title = strip_md_markers(htext)
            if not clean_title:
                continue
            lvl = max(2, min(3, level + heading_level_offset))
            hid = unique_slug(slugify(clean_title, max_len=56), used_ids)
            toc.append({"id": hid, "text": clean_title, "level": lvl})
            html_blocks.append(f'<h{lvl} id="{hid}">{format_inline_md(clean_title)}</h{lvl}>')
        elif kind == "quote":
            html_blocks.append(f"<blockquote><p>{format_inline_md(val)}</p></blockquote>")
        elif kind == "list":
            tag, items_list = val
            items = "".join(f"<li>{format_inline_md(item)}</li>" for item in items_list)
            html_blocks.append(f"<{tag}>{items}</{tag}>")
        elif kind == "para":
            html_blocks.append(f"<p>{format_inline_md(val)}</p>")

    return "\n".join(html_blocks), toc


# ---------------------------------------------------------------------------
# Book-specific cleaners and splitters
# ---------------------------------------------------------------------------

def is_sallabi_running_header(line: str) -> bool:
    return bool(re.match(r"^\s*#{1,6}\s*(\d+\s*\|\s*Prof\.|.*\|\s*\d+\s*$)", line))


def fix_sallabi_spaced_caps(s: str) -> str:
    repls = {
        "MU KAD Dİ ME": "Mukaddime",
        "ÖMER (RA)’IN MEK KE HA YA TI": "Ömer (r.a.)'ın Mekke Hayatı",
        "MA Lİ MÜ ES SE SE LER, YAR GI SİS TE Mİ VE YAR GI NIN GE LİŞ Tİ RİL ME Sİ": "Malî Müesseseler, Yargı Sistemi ve Yargının Geliştirilmesi",
        "MA Lİ MÜ ES SE SE LER VE MA Lİ YE NİN GE LİŞ Tİ RİL ME Sİ": "Malî Müesseseler ve Maliyenin Geliştirilmesi",
        "YAR GI MÜ ESSE SE Sİ": "Yargı Müessesesi",
        "HA Lİ FE HZ. ÖMER’İN VA Lİ LER LE İLİŞ Kİ Sİ": "Halife Hz. Ömer'in Valilerle İlişkisi",
        "VA Lİ LE RİN KONT RO LÜ VE HE SA BA ÇE KİL ME LE Rİ": "Valilerin Kontrolü ve Hesaba Çekilmeleri",
        "DO ĞU DA VE IRAK BÖL GE SİN DE Kİ FE TİH LER": "Doğu'da ve Irak Bölgesindeki Fetihler",
        "KA Dİ Sİ YE MEY DAN SA VA ŞI": "Kadisiye Meydan Savaşı",
        "Nİ HA VENT SA VA ŞI (Fe tih ler Fe ti hi H. 21.)": "Nihavent Savaşı (Fetihler Fetihi H. 21)",
        "ACEM Dİ YAR LA RI NA YA YIL MA (Be şin ci Mer ha le)": "Acem Diyarlarına Yayılma (Beşinci Merhale)",
        "IRAK VE DO ĞU DA Kİ FE TİH LER DEN ÇI KAN DERS LER VE İB RET LER": "Irak ve Doğu'daki Fetihlerden Çıkan Dersler ve İbretler",
        "ŞAM, MI SIR VE LİB YA’NIN FET Hİ": "Şam, Mısır ve Libya'nın Fethi",
        "ŞAM FE TİH LE Rİ": "Şam Fetihleri",
        "HZ.ÖMER DÖ NE MİN DE GER ÇEK LE ŞEN FE TİH LER DEN ÇI KA RI LAN DERS LER VE İB RET LER": "Hz. Ömer Döneminde Gerçekleşen Fetihlerden Çıkarılan Dersler ve İbretler",
    }
    for k, v in repls.items():
        if k.lower() in s.lower():
            return v
    return s.title() if s.isupper() and len(s) > 12 else s


def parse_sallabi(text: str) -> List[Dict[str, Any]]:
    text = clean_pua_symbols(text, preserve_section_hr=True)
    cleaned = strip_page_noise_lines(text.splitlines(), "sallabi")

    split_indices: List[Tuple[int, str]] = []
    i = 0
    while i < len(cleaned):
        s = cleaned[i].strip()
        m = re.match(r"^####\s+(.+)$", s)
        if m and i > 70:
            title_raw = strip_md_markers(m.group(1))
            if re.search(r"Sal\s*lâ\s*bi|İkinci Halife", title_raw, re.I):
                i += 1
                continue
            if re.match(r"^(Bİ\s*RİN\s*Cİ|İ\s*KİN\s*Cİ|ÜÇÜN\s*CÜ|DÖR\s*DÜN\s*CÜ|BE\s*ŞİN\s*Cİ|YE\s*DİN\s*Cİ)\s+BÖ\s*LÜM", title_raw, re.I):
                j = i + 1
                while j < min(i + 6, len(cleaned)) and not cleaned[j].strip():
                    j += 1
                if j < len(cleaned) and re.match(r"^####\s+", cleaned[j].strip()):
                    i += 1
                    continue
            if split_indices and (i - split_indices[-1][0]) < 25:
                prev_norm = re.sub(r"\s+", "", tr_lower(split_indices[-1][1]))
                curr_norm = re.sub(r"\s+", "", tr_lower(title_raw))
                if prev_norm[:12] == curr_norm[:12]:
                    i += 1
                    continue
            split_indices.append((i, fix_sallabi_spaced_caps(title_raw)))
        i += 1

    return split_by_markers(cleaned, split_indices, first_title="Ön Söz ve Künye")


def classify_symposium_theme(title: str, abstract: str) -> str:
    t_low = tr_lower(title)
    a_low = tr_lower(abstract[:400])

    def match_theme(blob: str) -> Optional[str]:
        if any(k in blob for k in ["hukuk", "fıkıh", "fıkh", "ictihad", "içtihad", "ictihat", "ceza", "recm", "kazâ", "kaza", "yargı", "hanefî", "hanefi", "mezhep", "bid'at", "bidat", "evlenmeyi", "şurût", "şurut", "re'y", "mubah"]):
            return "Fıkıh & Hukuk"
        if any(k in blob for k in ["toprak", "sevad", "mâli", "mali", "zekât", "zekat", "miskin", "müellefe", "tarım", "harac", "fey", "kıtlık", "ramâde"]):
            return "İktisat & Toprak"
        if any(k in blob for k in ["kurumsallaşma", "valiler", "vali", "yürütme", "personel", "dîvân", "divan", "şûrâ", "şura", "meclis", "merkez-taşra", "liderlik", "yönetim", "diplomasi", "güvenlik", "adlî", "adli", "askeri", "bayındırlık", "şehir kurucusu", "siyasetnâme", "siyasetname", "halife", "devlet", "sosyal hizmet", "evveliyyât"]):
            return "Yönetim & Devlet"
        if any(k in blob for k in ["aile", "eşleri", "ümmü külsûm", "cariye", "çocuk", "yahudi", "hıristiyan", "ehli kitap", "kamuoyu", "sosyal kesim", "mizah", "geçmiş din"]):
            return "Toplum & İlişkiler"
        if any(k in blob for k in ["hadis", "kur'ân", "kuran", "muvâfakât", "muvafakat", "ayet", "sûfî", "sufi", "mevlânâ", "mevlana", "ibnü'l-arabî", "edebiyat", "şiir", "roman", "kader", "şehristanî", "şiî", "şii", "psikolojik", "pedagoji", "kişilik", "sorumluluk", "iskenderiye", "tarih yazıcılığı", "metodoloji", "risâle fî", "yazma eser"]):
            return "İlim & Kültür"
        return None

    return match_theme(t_low) or match_theme(a_low) or "Hayatı & Siyer"


def clean_symposium_author(raw: str) -> str:
    s = re.sub(r"\[\s*\*+\s*\]|\[\s*\]", "", raw)
    s = strip_md_markers(s)
    s = re.sub(r"^\s*[-•]\s*", "", s)
    return re.sub(r"\s+", " ", s).strip(" ,;-")


def format_person_name(name: str) -> str:
    parts = name.split()
    out = []
    for p in parts:
        if p.isupper() and len(p) >= 2 and not re.match(r"^(RA|SAV|AS|B\.)$", p):
            out.append(p[0] + tr_lower(p[1:]))
        else:
            out.append(p)
    return " ".join(out)


def is_symposium_running_header(line: str) -> bool:
    s = line.strip()
    return bool(
        re.match(r"^\d+\s*[•·]\s*Hz\.\s*Ömer\s*Sempozyumu\s*$", s, re.I)
        or re.match(r"^Hz\.\s*Ömer\s*Sempozyumu\s*[•·]\s*\d+\s*$", s, re.I)
    )


def demote_symposium_broken_h4(line: str) -> str:
    m = re.match(r"^####\s+(.+)$", line.strip())
    if not m:
        return line
    body = m.group(1).strip()
    plain = strip_md_markers(body)
    if (
        len(plain) > 100
        or ARABIC_CHAR_RE.search(plain)
        or (plain and plain[0].islower())
        or (plain and plain[0] in "([.,;»‚‛'\"")
        or re.match(r"^\d+", plain)
    ):
        return body
    return f"### {body}"


def format_title_turkish(s: str) -> str:
    if ARABIC_CHAR_RE.search(s):
        return s
    words = s.split()
    small = {"ve", "ile", "ya", "da", "de", "bir", "için", "göre", "karşı", "üzerine", "hakkında", "bağlamında", "açısından", "yönüyle", "arasındaki", "olan", "b."}
    out = []
    for idx, w in enumerate(words):
        if re.match(r"^[IVXLCDM]+[\.:]?$", w):
            out.append(w)
        elif w in ("HZ.", "HZ.ÖMER", "RA", "(RA)", "(S.A.V.)"):
            out.append("Hz." if w == "HZ." else ("Hz. Ömer" if w == "HZ.ÖMER" else w))
        else:
            lw = tr_lower(w)
            if idx > 0 and lw in small:
                out.append(lw)
            else:
                # Capitalize first alphabetic char and after hyphens (e.g., El-Eş'arî)
                chars = list(lw)
                cap_next = True
                for ci, ch in enumerate(chars):
                    if cap_next and ch.isalpha():
                        chars[ci] = "İ" if ch == "i" else ("I" if ch == "ı" else ch.upper())
                        cap_next = False
                    elif ch == "-":
                        cap_next = True
                out.append("".join(chars))
    return " ".join(out)


def parse_symposium(text: str, volume: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    text = text.replace("‚", "“").replace("‛", "”")
    text = clean_pua_symbols(text)
    stripped = strip_page_noise_lines(text.splitlines(), f"sempozyum-{volume}")
    raw_lines = rejoin_turkish_suffix_wraps("\n".join(stripped)).splitlines()

    markers: List[Tuple[int, str, Optional[str], bool]] = []
    for i, ln in enumerate(raw_lines):
        s = ln.strip()
        if re.match(r"^#####\s+", s):
            raw_title = normalize_heading_title(s)
            is_front = tr_lower(raw_title) in ("takdim", "sunuş")
            markers.append((i, raw_title, None, not is_front))
        elif volume == 1 and s == "**PROTOKOL KONUŞMALARI**":
            markers.append((i, "Protokol Konuşmaları", "Sempozyum Protokolü", False))
        elif volume == 1 and re.match(r"^_\*\*Muhammet Hanefi PALABIYIK\*\*_", s):
            markers.append((i, "Hz. Ebu Bekir'in Hilafeti Zamanında Hz. Ömer", "Prof. Dr. Muhammet Hanefi Palabıyık", True))
        elif volume == 2 and s.startswith("Tetkîke açtığımız bu risâle Millî Kütüphane"):
            markers.append((
                i,
                "“Risâle Fî Mecîi Aşrate Min Yehûdi Hayber İlâ Ömer (Ra) Fî Suâli Mesâil” İsimli Yazma Eserin Tahkîk, Tahlîl ve İçerik Açısından Tenkîdi",
                "Arş. Gör. Osman Aydın",
                True,
            ))
        elif volume == 3 and re.match(r"^_\*\*Selim ÖZARSLAN\*\*_", s):
            markers.append((
                i,
                "Mezhepler Tarihi Kaynaklarından Şehristanî'nin El-Milel ve'n-Nihal'inde Hz. Ömer",
                "Prof. Dr. Selim Özarslan",
                True,
            ))

    chapters: List[Dict[str, Any]] = []
    papers_meta: List[Dict[str, Any]] = []

    if markers and markers[0][0] > 0:
        chapters.append({
            "title": f"Cilt {volume} Ön Söz, Kurullar ve İçindekiler",
            "chapterAuthor": "Prof. Dr. Ali Aksu (Ed.)",
            "lines": raw_lines[: markers[0][0]],
            "is_paper": False,
            "abstract": "",
        })

    for idx, (start, title, override_author, is_paper) in enumerate(markers):
        end = markers[idx + 1][0] if idx + 1 < len(markers) else len(raw_lines)
        seg = raw_lines[start:end]

        authors: List[str] = []
        subtitle: Optional[str] = None
        if override_author:
            authors = [override_author]
        else:
            scan_start = 1 if seg and re.match(r"^#####\s+", seg[0].strip()) else 0
            for ln in seg[scan_start : scan_start + 8]:
                ls = ln.strip()
                if not ls:
                    continue
                if re.match(r"^\*\*ÖZET\*\*|\*\*GİRİŞ\*\*|\*\*1\.|ملخص البحث", ls):
                    break
                if re.match(r"^\*\*\(.*\)\*\*$", ls):
                    subtitle = strip_md_markers(ls)
                    continue
                if re.match(r"^_\*\*.*\*\*_", ls) or (len(authors) == 0 and re.match(r"^\*\*Prof\.|\*\*Doç\.|\*\*Dr\.|Musab HAMOD", ls)):
                    a_clean = format_person_name(clean_symposium_author(ls))
                    if a_clean:
                        authors.append(a_clean)
                elif "zit lddbi ihta ddiA" in ls:
                    authors.append("Dr. Öğr. Üyesi Eid Fathi Abdellatif Abdelaziz")
                    break
                elif authors:
                    break

        if subtitle and subtitle not in title:
            title = f"{title} {subtitle}"
        display_title = re.sub(r"\[\s*\*+\s*\]|\[\s*\]", "", title)
        display_title = strip_md_markers(display_title)
        if not ARABIC_CHAR_RE.search(display_title):
            # Title-case uppercase main part (even if followed by lowercase parenthetical subtitle)
            if display_title.isupper() or (len(display_title) > 15 and sum(1 for c in display_title if c.isupper()) > sum(1 for c in display_title if c.islower()) * 2):
                if "(" in display_title and not display_title.isupper():
                    head, rest = display_title.split("(", 1)
                    display_title = f"{format_title_turkish(head.strip())} ({rest}"
                else:
                    display_title = format_title_turkish(display_title)

        author_str = " & ".join(authors) if authors else "Komisyon"
        if display_title == "Hz. Ömer" and "Fayda" in author_str:
            display_title = "Açılış Konferansı: Hz. Ömer"

        abstract_parts: List[str] = []
        in_abs = False
        for ln in seg[:120]:
            ls = ln.strip()
            if re.match(r"^(\*\*)?(ÖZET|ملخص البحث)(\*\*)?$", ls, re.I):
                in_abs = True
                continue
            if in_abs:
                if re.match(r"^(\*\*)?(Anahtar\s*[Kk]elimeler|GİRİŞ|Abstract|Keywords|1\.|---)", ls, re.I) or re.match(r"^####", ls):
                    if abstract_parts:
                        break
                    continue
                if ls:
                    abstract_parts.append(strip_md_markers(ls))
        abstract = re.sub(r"\s+", " ", " ".join(abstract_parts)).strip()
        if not abstract:
            for ln in seg[2:40]:
                ls = strip_md_markers(ln.strip())
                if len(ls) > 60 and not ls.startswith(("---", "-", "•")):
                    abstract = ls
                    break
        if len(abstract) > 520:
            abstract = abstract[:517].rsplit(" ", 1)[0] + "..."

        proc_lines: List[str] = []
        for l_idx, ln in enumerate(seg):
            if l_idx == 0 and re.match(r"^#####\s+", ln.strip()):
                continue
            proc_lines.append(demote_symposium_broken_h4(ln))

        chapters.append({
            "title": display_title,
            "chapterAuthor": author_str,
            "lines": proc_lines,
            "is_paper": is_paper,
            "abstract": abstract,
            "theme": classify_symposium_theme(display_title, abstract),
        })

    return chapters, papers_meta


def demote_broken_heading(line: str, *, allow_all_caps: bool = True) -> str:
    m = re.match(r"^(#{1,6})\s+(.+)$", line.strip())
    if not m:
        return line
    hashes, body = m.group(1), m.group(2).strip()
    plain = strip_md_markers(body)
    if not plain:
        return ""
    if (
        len(plain) > 100
        or plain[0].islower()
        or plain[0] in "([.,;»'\"”"
        or re.match(r"^\d{2,4}\s+", plain)
        or (not allow_all_caps and plain.isupper())
    ):
        return body
    return f"{hashes} {body}"


def split_by_markers(
    lines: List[str],
    markers: List[Tuple[int, str]],
    *,
    first_title: str = "Ön Söz ve Giriş",
    allow_bold_subheadings: bool = True,
) -> List[Dict[str, Any]]:
    chapters: List[Dict[str, Any]] = []
    if not markers:
        return [{"title": first_title, "lines": lines, "allow_bold_subheadings": allow_bold_subheadings}]
    if markers[0][0] > 0:
        chapters.append({"title": first_title, "lines": lines[: markers[0][0]], "allow_bold_subheadings": allow_bold_subheadings})
    for idx, (start, title) in enumerate(markers):
        end = markers[idx + 1][0] if idx + 1 < len(markers) else len(lines)
        chapters.append({"title": title, "lines": lines[start:end], "allow_bold_subheadings": allow_bold_subheadings})
    return chapters


def find_sequential_markers(
    lines: List[str],
    specs: List[Tuple[str, str]],
    start_idx: int = 0,
) -> List[Tuple[int, str]]:
    """Find (line_index, display_title) sequentially using regex patterns."""
    markers: List[Tuple[int, str]] = []
    pos = start_idx
    for pat, label in specs:
        rx = re.compile(pat)
        for i in range(pos, len(lines)):
            s = strip_md_markers(lines[i].strip())
            if rx.match(s) and len(s) < 90:
                markers.append((i, label))
                pos = i + 5
                break
    return markers


def parse_balci(text: str) -> List[Dict[str, Any]]:
    text = rejoin_soft_hyphens(text)
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "balci-diplomasi")

    cleaned: List[str] = []
    for ln in raw_lines:
        s = ln.strip()
        m = re.match(r"^(#{1,6})\s+(.+)$", s)
        if m:
            body = m.group(2).strip()
            plain = strip_md_markers(body)
            if len(plain) > 85 or (plain and plain[0].islower()) or re.match(r"^\d+\s+", plain) or "tir." in plain[:10]:
                cleaned.append(body)
            else:
                cleaned.append(f"### {body}")
        else:
            cleaned.append(ln)

    specs = [
        (r"^(ÔNSÔZ|ÖNSÖZ)$", "Ön Söz"),
        (r"^GİRİŞ$", "Giriş: Kaynaklar ve Diplomasi Kavramı"),
        (r"^D\.\s*Kurum Olarak Diplomasinin Doğuşu", "Giriş (Devam): Kurum Olarak Diplomasinin Doğuşu"),
        (r"^I\.\s*BÖLÜM$", "I. Bölüm: Diplomasi Kurumu — Elçiler"),
        (r"^b\.\s*Antlaşmalar$", "I. Bölüm: Antlaşmalar ve Diplomatik Belgeler"),
        (r"^B\.\s*BARIŞA", "I. Bölüm: Barışa Yönelik Dış Politika Uygulamaları"),
        (r"^C\.\s*SAVAŞ", "I. Bölüm: Savaş ve Barış Diplomasisinin İşleyişi"),
        (r"^(il|II)\.\s*BÖLÜM$", "II. Bölüm: İran (Sâsânî) İmparatorluğu ile İlişkiler"),
        (r"^B\.\s*BİZANS", "II. Bölüm: Bizans İmparatorluğu ile İlişkiler"),
        (r"^C\.\s*AFRİKA", "II. Bölüm: Afrika ile İlişkiler"),
        (r"^D\.\s*ASYA", "II. Bölüm: Asya ile İlişkiler"),
        (r"^SONUÇ$", "Sonuç"),
        (r"^KAYNAKÇA$", "Kaynakça ve Dizin"),
    ]
    markers = find_sequential_markers(cleaned, specs, start_idx=120)
    return split_by_markers(cleaned, markers, first_title="Künye ve İçindekiler")


def parse_saricik(text: str) -> List[Dict[str, Any]]:
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "saricik-adalet")

    h1_indices = [(i, normalize_heading_title(ln)) for i, ln in enumerate(raw_lines) if re.match(r"^#\s+", ln.strip())]
    h2_indices = [(i, normalize_heading_title(ln)) for i, ln in enumerate(raw_lines) if re.match(r"^##\s+", ln.strip())]

    markers: List[Tuple[int, str]] = []
    for i, t in h1_indices:
        if t in ("HZ. ÖMER", "Jenerik", "Prof. Dr. Murat Sarıcık"):
            continue
        if "Önsöz" in t:
            markers.append((i, "Önsöz"))
        elif "Giriş" in t:
            markers.append((i, "Giriş"))
        elif "BİRİNCİ BÖLÜM" in t:
            markers.append((i, "I. Bölüm: Müslüman Oluşu ve Mekke Yılları"))
        elif "İKİNCİ BÖLÜM" in t:
            markers.append((i, "II. Bölüm: Medine Dönemi ve Hilafeti (1. Kısım)"))
        elif "ÜÇÜNCÜ BÖLÜM" in t:
            markers.append((i, "III. Bölüm: Adalet ve Devlet Yönetimi (1. Kısım)"))
        elif "DÖRDÜNCÜ BÖLÜM" in t:
            markers.append((i, "IV. Bölüm: Şahsiyeti, Ailesi ve Şehadeti"))
        elif "Sonuç" in t:
            markers.append((i, "Sonuç"))

    extra_splits: List[Tuple[int, str]] = []
    b2 = next((i for i, t in markers if "II. Bölüm" in t), None)
    b3 = next((i for i, t in markers if "III. Bölüm" in t), None)
    b4 = next((i for i, t in markers if "IV. Bölüm" in t), None)
    if b2 is not None and b3 is not None:
        b2_h2 = [(i, t) for i, t in h2_indices if b2 < i < b3]
        if len(b2_h2) >= 12:
            for k, part_idx in enumerate([len(b2_h2) // 3, (2 * len(b2_h2)) // 3], start=2):
                pos, sub_t = b2_h2[part_idx]
                extra_splits.append((pos, f"II. Bölüm ({k}. Kısım): {sub_t}"))
    if b3 is not None and b4 is not None:
        b3_h2 = [(i, t) for i, t in h2_indices if b3 < i < b4]
        if len(b3_h2) >= 12:
            for k, part_idx in enumerate([len(b3_h2) // 3, (2 * len(b3_h2)) // 3], start=2):
                pos, sub_t = b3_h2[part_idx]
                extra_splits.append((pos, f"III. Bölüm ({k}. Kısım): {sub_t}"))

    all_markers = sorted(markers + extra_splits, key=lambda x: x[0])
    norm_lines: List[str] = []
    for ln in raw_lines:
        s = ln.strip()
        if re.match(r"^#\s+", s):
            norm_lines.append("## " + s[2:].strip())
        elif re.match(r"^##\s+", s):
            norm_lines.append("### " + s[3:].strip())
        else:
            norm_lines.append(ln)

    return split_by_markers(norm_lines, all_markers, first_title="Künye ve Takdim")


def parse_temmavi(text: str) -> List[Dict[str, Any]]:
    text = text.replace("Ġ", "İ").replace("ġ", "Ş").replace("Ģ", "ş")
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "temmavi-sistemler")

    specs = [
        (r"^TAKDİM$", "Takdim ve Mütercimin Notu"),
        (r"^ÖNSÖZ$", "Önsöz"),
        (r"^BİRİNCİ\s+BOL[UÜ]M$", "I. Bölüm: Lider ve Liderlik (Giriş ve Sıfatlar)"),
        (r"^İKİNCİ FASIL$", "I. Bölüm, 2. Fasıl: Liderlik Metodu"),
        (r"^ÜÇÜNCÜ KISIM$", "I. Bölüm, 2. Fasıl: İslâmî İlkeler ve Şahsî Örnekliği"),
        (r"^İKİNCİ\s+BOL[UÜ]M$", "II. Bölüm: İslâm İdaresi ve Halife Seçimi"),
        (r"^İKİNCİ FASIL$", "II. Bölüm, 2. Fasıl: İdarî Teşkilat ve Şûrâ"),
        (r"^İKİNCİ KISIM$", "II. Bölüm, 2. Fasıl: Valiler ve İdarî Denetim"),
        (r"^ÜÇÜNC[UÜ] FASIL$", "II. Bölüm, 3–4. Fasıl: Malî ve Askerî Sistem"),
        (r"^ÜÇÜNCÜ\s+BOL[UÜ]M$", "III. Bölüm: Ömer'in İdaresi ve Modern Sistemler (1–2. Fasıl)"),
        (r"^ÜÇÜNCÜ FASIL$", "III. Bölüm, 3–4. Fasıl: Yargı Bağımsızlığı ve Haklar"),
        (r"^ÜÇÜNCÜ KISIM$", "III. Bölüm, 4. Fasıl: Sosyal Adalet ve Devlet Sorumluluğu"),
        (r"^SONUÇ$", "Sonuç"),
    ]
    markers = find_sequential_markers(raw_lines, specs, start_idx=3)
    return split_by_markers(raw_lines, markers, first_title="Kapak ve Künye")


def parse_haksal(text: str) -> List[Dict[str, Any]]:
    text = rejoin_soft_hyphens(text)
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "haksal-hak-dilli")

    cleaned: List[str] = []
    for ln in raw_lines:
        s = ln.strip()
        m = re.match(r"^#{4,6}\s+(.+)$", s)
        if m:
            body = m.group(1).strip()
            plain = strip_md_markers(body)
            if plain.startswith("(") or len(plain) > 85 or (plain and plain[0].islower()):
                cleaned.append(body)
            else:
                cleaned.append(f"### {body}")
        else:
            cleaned.append(ln)

    mekke_i = next((i for i, l in enumerate(cleaned) if i > 300 and "MEKKE DÖNEMİ" in l), 500)
    medine_i = next((i for i, l in enumerate(cleaned) if i > mekke_i and "MEDİNE DÖNEMİ" in l), mekke_i + 100)
    hilafet_i = next((i for i, l in enumerate(cleaned) if i > medine_i and "HİLAFET DÖNEMİ" in l), medine_i + 100)

    bold_secs: List[Tuple[int, str]] = []
    for i in range(mekke_i, len(cleaned)):
        s = cleaned[i].strip()
        if re.match(r"^(?:\*\*[^*]+\*\*\s*)+$", s):
            title = strip_md_markers(s)
            if 4 <= len(title) <= 85 and not title.endswith((",", ";")) and not title.isupper():
                bold_secs.append((i, title))

    def pick_splits(start: int, end: int, prefix: str, parts: int) -> List[Tuple[int, str]]:
        cands = [(i, t) for i, t in bold_secs if start < i < end]
        res: List[Tuple[int, str]] = [(start, f"{prefix} (1. Kısım)")]
        if len(cands) >= parts * 2:
            for k in range(1, parts):
                pos, sub_t = cands[(k * len(cands)) // parts]
                res.append((pos, f"{prefix} ({k + 1}. Kısım): {sub_t}"))
        return res

    markers = (
        pick_splits(mekke_i, medine_i, "Mekke Dönemi", 2)
        + pick_splits(medine_i, hilafet_i, "Medine Dönemi", 4)
        + pick_splits(hilafet_i, len(cleaned), "Hilafet Dönemi", 6)
    )
    return split_by_markers(cleaned, markers, first_title="Künye, İçindekiler ve Giriş")


def parse_bursali(text: str) -> List[Dict[str, Any]]:
    text = rejoin_soft_hyphens(text)
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "bursali-adalet")

    cleaned: List[str] = []
    for ln in raw_lines:
        s = ln.strip()
        m_dc = re.match(r"^#{1,6}\s+([A-ZÇĞİÖŞÜ])\s+([a-zçğıöşü].*)$", s)
        if m_dc:
            cleaned.append(m_dc.group(1) + m_dc.group(2))
            continue
        m_h = re.match(r"^#{1,6}\s+(.+)$", s)
        if m_h:
            body = m_h.group(1).strip()
            plain = strip_md_markers(body)
            if len(plain) > 80 or (plain and plain[0].islower()) or len(plain) <= 2:
                cleaned.append(body)
            else:
                cleaned.append(f"## {body}")
        else:
            cleaned.append(ln)

    markers: List[Tuple[int, str]] = []
    toc_targets = [
        ("BU KİTAP İÇİN", "Takdim: Bu Kitap İçin (Hekimoğlu İsmail)"),
        ("HAK VE ADÂLET GÜNEŞİ", "Hak ve Adalet Güneşi Hz. Ömer"),
        ("MUKADDES İSLÂM İLE ŞEREFLENİŞİ", "Mukaddes İslâm ile Şereflenişi"),
        ("HAZRETİ ÖMER (r.a.)", "Hazret-i Ömer Medine'de"),
        ("HENDEK SAVAŞINDA", "Hendek Savaşı ve Fetihler"),
        ("HALİFE SEÇİMİ", "Halife Seçimi"),
        ("HAKİKATİN", "Hakikatin En Parlak Aynası"),
        ("FETİHLER BOYUNCA", "Fetihler Boyunca"),
        ("BİR ÎMÂN ZAFERİ Kİ", "Kadisiye Zaferi ve İran'ın Hazineleri"),
        ("BİLLUR TABLO", "Billur Tablo ve Yermük Hazırlığı"),
        ("İMAN ORDUSU YÜRÜYÜŞE GEÇİYOR", "Yermük ve Şam Yolculuğu"),
        ("İSLÂM MEDENİYETİNE HİZMETİ", "İslâm Medeniyetine Hizmeti ve Şehadeti"),
    ]
    used_pos = 120
    for needle, label in toc_targets:
        for i in range(used_pos, len(cleaned)):
            plain = strip_md_markers(cleaned[i].strip())
            if needle in plain and len(plain) < 70:
                markers.append((i, label))
                used_pos = i + 50
                break

    return split_by_markers(cleaned, markers, first_title="Künye ve İçindekiler", allow_bold_subheadings=False)


def clean_fayda_ocr_text(text: str) -> str:
    """Deterministic cleanup for OCR glyph errors, hyphen wraps, spaced words, and TOC dot-leaders."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"([a-zçğıöşüA-ZÇĞİÖŞÜ])\s*-\s*\n+\s*1e\s*r", r"\1ler", text)
    text = re.sub(r"([a-zçğıöşüA-ZÇĞİÖŞÜ])\s*-\s*\n+\s*([a-zçğıöşü])", r"\1\2", text)

    # Known OCR glyph/symbol corruptions
    text = re.sub(r"tak\$im", "taksim", text)
    text = re.sub(r"e\$-\s*Şafit", "eş-Şâfiî", text)
    text = re.sub(r"\$7\.", "57.", text)
    text = re.sub(r"\bct!\"", "et!\"", text)
    text = text.replace("önev!lidir", "önemlidir").replace("anlaşı!lmaktır", "anlaşılmaktır")
    text = text.replace("el-/sabe", "el-İsâbe").replace("mükelle/lerini", "mükelleflerini")
    text = re.sub(r"(?<!\S)/slâm", "İslâm", text)
    text = re.sub(r"(?<!\S)/sfahan", "İsfahan", text)
    text = re.sub(r"(?<!\w)f\s*©\s*y\b", "fey", text)
    text = re.sub(r"(?<!\w)f?\s*£\s*[ec]\s*y\b", "fey", text)
    text = re.sub(r"(?<!\w)©\s*i\s*z\s*y?\s*e\b", "cizye", text)
    text = re.sub(r"\bciz\s*y\s*€", "cizye", text)
    text = re.sub(r"(?<!\w)©\s*e\s*r\s*1\s*b\b", "cerîb", text)
    text = re.sub(r"\bh\s*a\s*r\s*a\s*©", "harac", text)
    text = re.sub(r"(?<!\w)©\s*zaman\b", "o zaman", text)
    text = re.sub(r"(?<!\w)\(?©\)", "c)", text)
    text = re.sub(r"—\s*©\s*dirhem", "— 6 dirhem", text)

    # Exact spaced-out OCR emphasis words (safe dictionary, zero false joins)
    spaced_map = [
        (r"\bir[ \t]+t[ \t]+i[ \t]+d[ \t]+a[ \t]+d\b", "irtidad"),
        (r"\bS[ \t]+a[ \t]+v[ \t]+â[ \t]+f[ \t]+[iî]\b", "Savâfî"),
        (r"\bS[ \t]+e[ \t]+v[ \t]+a[ \t]+d\b", "Sevad"),
        (r"\bH[ \t]+a[ \t]+r[ \t]+a[ \t]+c\b", "Harac"),
        (r"\bh[ \t]+a[ \t]+r[ \t]+a[ \t]+c\b", "harac"),
        (r"\bC[ \t]+i[ \t]+z[ \t]+y[ \t]+e\b", "Cizye"),
        (r"\bc[ \t]+i[ \t]+[zZ][ \t]+y[ \t]+[ec]\b", "cizye"),
        (r"\bF[ \t]+[ec][ \t]+y\b", "Fey"),
        (r"\bf[ \t]+[ec][ \t]+y\b", "fey"),
        (r"\bt[ \t]+a[ \t]+s[ \t]+k\b", "task"),
        (r"\bş[ \t]+ü[ \t]+r[ \t]+a\b", "şûrâ"),
        (r"\bv[ \t]+e[ \t]+r[ \t]+g[ \t]+i\b", "vergi"),
        (r"\bs[ \t]+a[ \t]+d[ \t]+a[ \t]+k[ \t]+a\b", "sadaka"),
        (r"\bz[ \t]+i[ \t]+m[ \t]+m[ \t]+e\b", "zimme"),
        (r"\bÖ[ \t]+ş[ \t]+ü[ \t]+r\b", "Öşür"),
        (r"\bö[ \t]+ş[ \t]+ü[ \t]+r\b", "öşür"),
        (r"\bm[ \t]+u[ \t]+d[ \t]+d\b", "mudd"),
        (r"\bm[ \t]+e[ \t]+k[ \t]+k[ \t]+u[ \t]+k\b", "mekkuk"),
        (r"\bc[ \t]+e[ \t]+r[ \t]+[iî1][ \t]+b\b", "cerîb"),
        (r"\ba[ \t]+t[ \t]+i[ \t]+y[ \t]+y[ \t]+e\b", "atiyye"),
        (r"\bF[ \t]+u[ \t]+s[ \t]+t[ \t]+a[ \t]+t\b", "Fustat"),
        (r"\be[ \t]+m[ \t]+â[ \t]+n\b", "emân"),
        (r"\be[ \t]+f[ \t]+â[ \t]+e\b", "efâe"),
        (r"\bf[ \t]+i[ \t]+d[ \t]+y[ \t]+e\b", "fidye"),
        (r"\bg[ \t]+a[ \t]+n[ \t]+i[ \t]+m[ \t]+e[ \t]+t\b", "ganimet"),
        (r"\bA[ \t]+r[ \t]+z\b", "Arz"),
    ]
    for pat, repl in spaced_map:
        text = re.sub(pat, repl, text)

    # Clean dot-leader OCR noise inside İÇİNDEKİLER (before GİRİŞ)
    ic_pos = text.find("\nİÇİNDEKİLER\n")
    giris_pos = text.find("\nGİRİŞ\n")
    if ic_pos != -1 and giris_pos != -1 and ic_pos < giris_pos:
        head = text[:ic_pos]
        toc_part = text[ic_pos:giris_pos]
        tail = text[giris_pos:]
        toc_lines = []
        for ln in toc_part.splitlines():
            ln = ln.replace("Sa Vâİ Tİ", "Savâfî")
            ln = re.sub(r"\.{2,}[^\d\n]*?(\d+)\s*$", r" (s. \1)", ln)
            ln = re.sub(r"\.{2,}.*$", "", ln).rstrip()
            toc_lines.append(ln)
        text = head + "\n".join(toc_lines) + tail

    return text


def parse_fayda_ocr(text: str) -> List[Dict[str, Any]]:
    text = clean_pua_symbols(text)
    text = clean_fayda_ocr_text(text)
    text = "\n".join(strip_page_noise_lines(text.splitlines(), "fayda-gayrimuslimler"))

    blocks = re.split(r"\n\s*\n", text)
    unwrapped_lines: List[str] = []
    major_heading_pat = re.compile(
        r"^(ÖNSÖZ|ÖN\s*SÖZ|GİRİŞ|İÇİNDEKİLER|BİBLİYOGRAFYA|KAYNAKÇA|SONUÇ|İNDEKS|DİZİN|"
        r"(?:BİRİNCİ|İKİNCİ|ÜÇÜNCÜ|DÖRDÜNCÜ)\s+BÖLÜM\b.*|"
        r"FETİHLERDEN SONRA ELE GEÇEN.*|HARAC$|CİZYE VE DİĞER ŞARTLAR$|NECRAN İLE HAYBER.*)",
        re.I,
    )
    sub_heading_pat = re.compile(r"^[1-7]\.\s+[A-ZÇĞİÖŞÜ]")
    for blk in blocks:
        lines = [l.strip() for l in blk.splitlines() if l.strip()]
        if not lines:
            continue
        joined = re.sub(r"\s+", " ", " ".join(lines)).strip()
        if major_heading_pat.match(joined) and len(joined) < 110:
            unwrapped_lines.append(f"## {joined}")
        elif (
            sub_heading_pat.match(joined)
            and len(joined) < 110
            and not joined.endswith((".", ",", ";", ":"))
            and not any(tok in joined for tok in ("bkz.", "İLA.", "ss.", "Târîh", "s. "))
        ):
            unwrapped_lines.append(f"### {joined}")
        else:
            unwrapped_lines.append(joined)
        unwrapped_lines.append("")

    specs = [
        (r"^GİRİŞ$", "Giriş"),
        (r"^BİRİNCİ BÖLÜM\b", "I. Bölüm: Fetihlerden Sonra Ele Geçen Topraklar ve Gayr-i Müslimlerin Durumu"),
        (r"^İKİNCİ BÖLÜM\b", "II. Bölüm (1): Sevâd, Suriye, el-Cezire ve Mısır Haracı"),
        (r"^3\.\s*Haracın Anlamı", "II. Bölüm (2): Haracın Anlamı, Müsteşrik İddiaları ve Harac-Fey Münasebeti"),
        (r"^ÜÇÜNCÜ BÖLÜM\b", "III. Bölüm (1): Hz. Peygamber ve Hz. Ebû Bekir Zamanında Cizye"),
        (r"^3\.\s*Hz\.\s*Ömer Zamanında Cizye", "III. Bölüm (2): Hz. Ömer Zamanında Cizye ve Diğer Şartlar"),
        (r"^4\.\s*Cizye ve Diğer Şartların Genel", "III. Bölüm (3): Cizye, Diğer Şartlar ve Şurût-u Ömeriyye Değerlendirmesi"),
        (r"^DÖRDÜNCÜ BÖLÜM\b", "IV. Bölüm: Necran ile Hayber ve Çevresindeki Gayr-i Müslimlerin Yerlerinden Çıkarılışı"),
        (r"^SONUÇ$", "Sonuç"),
        (r"^BİBLİYOGRAFYA$", "Bibliyografya ve İndeks"),
    ]
    markers: List[Tuple[int, str]] = []
    pos = 0
    for pat, label in specs:
        rx = re.compile(pat, re.I)
        for i in range(pos, len(unwrapped_lines)):
            s = re.sub(r"^#{2,3}\s+", "", unwrapped_lines[i].strip())
            if i < 35:
                continue
            if rx.match(s) and len(s) < 110:
                markers.append((i, label))
                pos = i + 2
                break

    return split_by_markers(unwrapped_lines, markers, first_title="Künye, Önsöz ve İçindekiler", allow_bold_subheadings=False)


def parse_azimli(text: str) -> List[Dict[str, Any]]:
    text = rejoin_soft_hyphens(text)
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "azimli-farkli-okumak")

    specs = [
        (r"^ÖNSÖZ$", "Önsöz ve Giriş"),
        (r"^1\.\s*BÖLÜM$", "I. Bölüm: İslam Öncesi ve Mekke-Medine Yılları"),
        (r"^(il|II)\.\s*BÖLÜM$", "II. Bölüm: Hilafeti ve Faziletleri"),
        (r"^MUVAFAKAT", "II. Bölüm: Muvafakat-ı Ömer"),
        (r"^(111|III)\.\s*BÖLÜM$", "III. Bölüm: Fetihler — Irak Cephesi"),
        (r"^(DİÖER|DİĞER)\s+FETİHLER$", "III. Bölüm: Diğer Fetihler ve Sosyal Meseleler"),
        (r"^(iV|IV)\.\s*BÖLÜM$", "IV. Bölüm: Şam Cephesi"),
        (r"^V\.\s*BÖLÜM$", "V. Bölüm: Mısır'ın Fethi"),
        (r"^VI\.\s*BÖLÜM$", "VI. Bölüm: Vefatı"),
        (r"^BİBLİYOGR", "Bibliyografya ve Dizin"),
    ]
    markers = find_sequential_markers(raw_lines, specs, start_idx=240)
    return split_by_markers(raw_lines, markers, first_title="Künye ve İçindekiler", allow_bold_subheadings=False)


def parse_numani(text: str) -> List[Dict[str, Any]]:
    text = rejoin_soft_hyphens(text)
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "numani-hz-omer")

    cleaned: List[str] = []
    for i, ln in enumerate(raw_lines):
        s = ln.strip()
        if i < 15 and re.match(r"^#{1,6}\s*(1=|J l)\s*$", s):
            continue
        if re.match(r"^#{1,6}\s+", s):
            cleaned.append(demote_broken_heading(ln))
        else:
            cleaned.append(ln)

    specs = [
        (r"^MUKADD[İi]ME$", "Mukaddime: İslâm Tarihçiliği ve Usûlü"),
        (r"^BİRİNCİ BÖLÜM$", "I–III. Bölüm: Nesebi, Müslüman Oluşu ve Hicreti"),
        (r"^DÖRDÜNCÜ BÖLÜM$", "IV. Bölüm: Gazveler ve Medine Yılları"),
        (r"^BEŞİNCİ BÖLÜM$", "V–VI. Bölüm: Sakife, Hilafet ve İlk Fetihler"),
        (r"^YEDİNCİ BÖLÜM$", "VII–VIII. Bölüm: Irak Fetihleri ve Büveyb"),
        (r"^DOKUZUNCU BÖLÜM$", "IX. Bölüm (1): Kadisiye ve Celûlâ Fetihleri"),
        (r"^Suriye'nin Fethi$", "IX. Bölüm (2): Suriye, Şam, Yermük ve Kudüs"),
        (r"^Halid'in Azledilmesi$", "IX. Bölüm (3): Halid'in Azli, Emvas ve Cezire"),
        (r"^Acem - Irak'ın Fethi", "IX. Bölüm (4): İran, Azerbaycan ve Horasan"),
        (r"^Mısır'ın Fethi", "IX. Bölüm (5): Mısır'ın Fethi ve Şehadeti"),
        (r"^MUKADD[İi]ME$", "İçindekiler"),
    ]
    markers = find_sequential_markers(cleaned, specs, start_idx=150)
    return split_by_markers(cleaned, markers, first_title="Kapak ve Takdim", allow_bold_subheadings=False)


def parse_agirakca(text: str) -> List[Dict[str, Any]]:
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "agirakca-hz-omer")
    markers: List[Tuple[int, str]] = []
    for i, ln in enumerate(raw_lines):
        s = ln.strip()
        if re.match(r"^##\s+_Doğumundan", s):
            markers.append((i, "I. Bölüm: Doğumundan Hilâfetine Kadar Ömer İbnü'l-Hattab"))
        elif re.match(r"^##\s+_Hz\. Ömer’in Hilâfet Dönemi_", s):
            markers.append((i, "II. Bölüm: Hz. Ömer'in Hilâfet Dönemi (1. Kısım)"))
        elif re.match(r"^##\s+_Hz\. Ömer’in Şahsiyeti", s):
            markers.append((i, "III. Bölüm: Hz. Ömer'in Şahsiyeti, İdâresi ve Adaleti"))

    b2 = next((i for i, t in markers if "II. Bölüm" in t), None)
    b3 = next((i for i, t in markers if "III. Bölüm" in t), None)
    if b2 is not None and b3 is not None:
        for i in range(b2 + 900, b3 - 300):
            s = raw_lines[i].strip()
            if re.match(r"^\*\*[^*]{4,60}\*\*$", s):
                markers.append((i, f"II. Bölüm (2. Kısım): {strip_md_markers(s)}"))
                break
    markers.sort(key=lambda x: x[0])
    return split_by_markers(raw_lines, markers, first_title="Künye ve Yazar Biyografisi")


def parse_kose(text: str) -> List[Dict[str, Any]]:
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "kose-hz-omer")
    h2s = [(i, normalize_heading_title(ln)) for i, ln in enumerate(raw_lines) if re.match(r"^##\s+_", ln.strip())]
    group_starts = {
        "Takdim": "Takdim ve Önsöz",
        "1. Kabilesi": "1–2. Kabilesi, Ailesi ve İslam Öncesi Hayatı",
        "3. İslamiyet": "3–5. İslamiyet'i Kabulü, Mekke ve Hicreti",
        "6. Medine": "6–7. Medine Dönemi ve Katıldığı Savaşlar",
        "8. Hz. Ebu Bekir": "8. Hz. Ebu Bekir Dönemi",
        "9. Hilafeti": "9. Hilafeti",
        "10. Eşleri": "10–11. Eşleri, Çocukları ve Vefatı",
        "12. Hakkında": "12–13. Ayetler, Hadisler, Sonuç ve Kaynakça",
    }
    markers: List[Tuple[int, str]] = []
    for i, title in h2s:
        for prefix, label in group_starts.items():
            if title.startswith(prefix):
                markers.append((i, label))
                break
    return split_by_markers(raw_lines, markers, first_title="Künye ve Yazar Biyografisi")


def extract_tdv_mcontent_html(raw_mhtml_bytes: bytes) -> List[str]:
    """Decode MHTML via email stdlib and extract inner HTML of each <div class='m-content'>."""
    msg = email.message_from_bytes(raw_mhtml_bytes)
    html_bytes = b""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    html_bytes = payload
                    break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            html_bytes = payload

    html_str = html_bytes.decode("utf-8", errors="replace")
    blocks: List[str] = []
    for m in re.finditer(r'<div\s+class="m-content"[^>]*>', html_str):
        start = m.end()
        pos = start
        depth = 1
        while depth > 0 and pos < len(html_str):
            nxt_open = html_str.find("<div", pos)
            nxt_close = html_str.find("</div>", pos)
            if nxt_close == -1:
                break
            if nxt_open != -1 and nxt_open < nxt_close:
                depth += 1
                pos = nxt_open + 4
            else:
                depth -= 1
                if depth == 0:
                    blocks.append(html_str[start:nxt_close])
                    break
                pos = nxt_close + 6
    return blocks


class TDVParagraphExtractor(HTMLParser):
    """Stdlib HTMLParser extracting clean safe HTML paragraphs from TDV m-content."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.body_paras: List[str] = []
        self.bibl_paras: List[str] = []
        self._in_p = False
        self._in_bibl = False
        self._in_bibl_title = False
        self._buf: List[str] = []
        self._tag_stack: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = dict(attrs)
        cls = (attr_map.get("class") or "").split()
        if t == "bibl":
            self._in_bibl = True
            return
        if t == "span" and "bibliyografya" in cls:
            self._in_bibl = True
            self._in_bibl_title = True
            return
        if t == "p":
            self._in_p = True
            self._buf = []
            self._tag_stack = []
            return
        if not self._in_p:
            return
        if t in ("i", "em") or (t == "span" and "eser" in cls):
            self._buf.append("<em>")
            self._tag_stack.append("em")
        elif t in ("b", "strong"):
            self._buf.append("<strong>")
            self._tag_stack.append("strong")
        elif t == "sup":
            self._buf.append("<sup>")
            self._tag_stack.append("sup")
        elif t == "br":
            self._buf.append(" ")
        else:
            self._tag_stack.append("")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "bibl":
            self._in_bibl = False
            return
        if t == "span" and self._in_bibl_title:
            self._in_bibl_title = False
            return
        if t == "p" and self._in_p:
            self._in_p = False
            inner = "".join(self._buf)
            inner = re.sub(r"\s+", " ", inner).strip()
            # Clean empty <strong></strong> / <em></em>
            inner = re.sub(r"<(em|strong|sup)>\s*</\1>", "", inner).strip()
            if inner:
                if self._in_bibl:
                    self.bibl_paras.append(inner)
                else:
                    self.body_paras.append(inner)
            self._buf = []
            self._tag_stack = []
            return
        if self._in_p and self._tag_stack:
            mapped = self._tag_stack.pop()
            if mapped:
                self._buf.append(f"</{mapped}>")

    def handle_data(self, data: str) -> None:
        if self._in_p and not self._in_bibl_title:
            # Normalize İSAM transliteration Ġ/ġ -> Ğ/ğ so output has 0 Temmavi-flagged chars
            cleaned = data.replace("Ġ", "Ğ").replace("ġ", "ğ")
            cleaned = clean_pua_symbols(cleaned)
            self._buf.append(html_lib.escape(cleaned, quote=False))


def _tdv_wrap_paras(paras: List[str], heading_id: Optional[str] = None, heading_text: Optional[str] = None, level: int = 2) -> Tuple[str, List[Dict[str, Any]]]:
    out: List[str] = []
    toc: List[Dict[str, Any]] = []
    if heading_id and heading_text:
        out.append(f'<h{level} id="{heading_id}">{html_lib.escape(heading_text, quote=False)}</h{level}>')
        toc.append({"id": heading_id, "text": heading_text, "level": level})
    for p in paras:
        out.append(f"<p>{wrap_arabic_in_escaped(p)}</p>")
    return "\n".join(out), toc


def parse_tdv_mhtml(raw_bytes: bytes) -> List[Dict[str, Any]]:
    blocks = extract_tdv_mcontent_html(raw_bytes)
    if len(blocks) < 2:
        raise ValueError(f"Expected 2 m-content blocks in TDV MHTML, found {len(blocks)}")

    p1 = TDVParagraphExtractor()
    p1.feed(blocks[0])
    p1.close()

    p2 = TDVParagraphExtractor()
    p2.feed(blocks[1])
    p2.close()

    # Split Part 1 (Mustafa Fayda, 33 body paras + 59 bibl paras) into 4 thematic sections + bibliography
    b1 = p1.body_paras
    slices = [
        ("Hayatı, İslâm'a Girişi, Hicreti ve Medine Yılları", "Prof. Dr. Mustafa Fayda", b1[0:6], "hayati-ve-medine", "Hayatı, İslâm'a Girişi ve Medine Dönemi"),
        ("Halife Seçilmesi, Fetihler ve Şehadeti", "Prof. Dr. Mustafa Fayda", b1[6:11], "hilafeti-ve-fetihler", "Halife Seçilmesi, Fetihler ve Şehadeti"),
        ("Şahsiyeti, Faziletleri ve İlmî Kişiliği", "Prof. Dr. Mustafa Fayda", b1[11:18], "sahsiyeti-ve-ilmi", "Şahsiyeti, Faziletleri ve İlmî Kişiliği"),
        ("Devlet İdaresi, Malî Düzen ve Fetih Siyaseti", "Prof. Dr. Mustafa Fayda", b1[18:], "devlet-idaresi-ve-maliye", "Devlet İdaresi, Malî Düzen ve Fetih Siyaseti"),
    ]

    chapters: List[Dict[str, Any]] = []
    for ch_title, ch_author, paras, hid, htxt in slices:
        if not paras:
            continue
        ch_html, ch_toc = _tdv_wrap_paras(paras, heading_id=hid, heading_text=htxt, level=2)
        chapters.append({
            "title": ch_title,
            "chapterAuthor": ch_author,
            "lines": [],
            "pre_html": ch_html,
            "pre_toc": ch_toc,
        })

    if p1.bibl_paras:
        bib_html, bib_toc = _tdv_wrap_paras(p1.bibl_paras, heading_id="bibliyografya", heading_text="Bibliyografya (Genel Tarih ve Siyer)", level=2)
        chapters.append({
            "title": "Bibliyografya (Genel Tarih ve Siyer)",
            "chapterAuthor": "Prof. Dr. Mustafa Fayda",
            "lines": [],
            "pre_html": bib_html,
            "pre_toc": bib_toc,
        })

    # Part 2 (Muhsin Koçak - Fıkıh + Bibliyografya)
    f_html_body, f_toc_body = _tdv_wrap_paras(p2.body_paras, heading_id="fikih-ve-ictihad", heading_text="Fıkıh: İctihad Usûlü ve Hukukî Uygulamaları", level=2)
    f_html_bib, f_toc_bib = _tdv_wrap_paras(p2.bibl_paras, heading_id="fikih-bibliyografya", heading_text="Bibliyografya (Fıkıh)", level=3)
    chapters.append({
        "title": "Fıkıh: İctihad Usûlü ve Hukukî Uygulamaları",
        "chapterAuthor": "Prof. Dr. Muhsin Koçak",
        "lines": [],
        "pre_html": f_html_body + ("\n" + f_html_bib if f_html_bib else ""),
        "pre_toc": f_toc_body + f_toc_bib,
    })

    return chapters


def parse_ramazanoglu(text: str) -> List[Dict[str, Any]]:
    text = rejoin_soft_hyphens(text)
    text = clean_pua_symbols(text)
    raw_lines = strip_page_noise_lines(text.splitlines(), "ramazanoglu-hz-omer")

    cleaned: List[str] = []
    for ln in raw_lines:
        s = ln.strip()
        m_narr = re.match(r"^#{1,3}\s+([A-ZÇĞİÖŞÜ])\s+([a-zçğıöşü].*)$", s)
        if m_narr:
            cleaned.append(m_narr.group(1) + m_narr.group(2))
            continue
        m_h = re.match(r"^(#{1,6})\s+(.+)$", s)
        if m_h:
            body = m_h.group(2).strip()
            body = re.sub(r"\b([A-ZÇĞİÖŞÜÂÎÛ])\s+([a-zçğıöşüA-ZÇĞİÖŞÜÂÎÛ]{2,}|Z\.)", r"\1\2", body)
            if len(strip_md_markers(body)) <= 2:
                cleaned.append(body)
            else:
                cleaned.append(f"## {body}")
            continue
        if s.startswith("3 ") and len(s) > 5 and not s[2].isdigit():
            cleaned.append("- " + s[2:].strip())
        else:
            cleaned.append(ln)

    specs = [
        (r"^(?:##\s*)?HAZRET-İ ÖMER", "Hazret-i Ömer: Nesebi, Müslümanlığı ve Medine Devri"),
        (r"^(?:##\s*)?HZ\.\s*ÖMER DEVRİ VAKÂYİİ", "Hz. Ömer Devri Vakâyii ve Şehâdeti"),
        (r"^(?:##\s*)?HZ\.\s*ÖMER’İN AİLESİ", "Ailesi, Fezâili ve Hükümet Nizâmı"),
    ]
    markers = find_sequential_markers(cleaned, specs, start_idx=50)
    return split_by_markers(cleaned, markers, first_title="Takdim, Hikmetli Sözler ve İçindekiler")


# ---------------------------------------------------------------------------
# Book Registry (All 15 Sources)
# ---------------------------------------------------------------------------

BOOKS_CONFIG: List[Dict[str, Any]] = [
    {
        "slug": "sallabi",
        "filename": "Hz.Ömer - Ali Muhammed Sallabi.md",
        "title": "Hz. Ömer (r.a.): Hayatı, Şahsiyeti ve Dönemi",
        "author": "Prof. Ali Muhammed Sallâbî",
        "editorOrTranslator": "Dr. Mehmet Akbaş (Trc.)",
        "publisher": "Ravza Yayınları",
        "year": "2006",
        "category": "Kapsamlı Biyografi",
        "approach": "Klasik Siyer ve Tarih Sentezi",
        "description": "Hz. Ömer'in Mekke yıllarından şehadetine kadar hayatını, idarî ve malî kurumlarını, valilerle ilişkilerini ve fetihleri kapsamlı biçimde inceleyen temel biyografi eseri.",
        "parser": parse_sallabi,
    },
    {
        "slug": "sempozyum-1",
        "filename": "Hz Omer 1_ Cilt-compressed.md",
        "title": "Uluslararası Hz. Ömer Sempozyumu (1. Cilt)",
        "author": "Komisyon (28 Bildiri)",
        "editorOrTranslator": "Prof. Dr. Ali Aksu (Ed.)",
        "publisher": "Cumhuriyet Üniversitesi Yayınları",
        "year": "2018",
        "category": "Akademik Sempozyum",
        "approach": "Siyer, Liderlik, Kurumsallaşma ve Fetihler",
        "description": "2018 Sivas Uluslararası Hz. Ömer Sempozyumu birinci cildi: İslam öncesi hayatı, ihtidası, hicreti, liderlik anlayışı, devlet kurumları ve fetihlere dair 28 akademik tebliğ.",
        "parser": lambda txt: parse_symposium(txt, 1)[0],
        "volume": 1,
    },
    {
        "slug": "sempozyum-2",
        "filename": "Hz Omer 2_ Cilt-compressed.md",
        "title": "Uluslararası Hz. Ömer Sempozyumu (2. Cilt)",
        "author": "Komisyon (34 Bildiri)",
        "editorOrTranslator": "Prof. Dr. Ali Aksu (Ed.)",
        "publisher": "Cumhuriyet Üniversitesi Yayınları",
        "year": "2018",
        "category": "Akademik Sempozyum",
        "approach": "Yönetim, Toprak Rejimi, Toplum ve Edebiyat",
        "description": "2018 Sivas Uluslararası Hz. Ömer Sempozyumu ikinci cildi: sahabe ilişkileri, toprak ve tarım rejimi, gayrimüslimlerle münasebetler, aile, suikast ve edebiyatta Hz. Ömer üzerine 34 tebliğ.",
        "parser": lambda txt: parse_symposium(txt, 2)[0],
        "volume": 2,
    },
    {
        "slug": "sempozyum-3",
        "filename": "Hz Omer 3_ Cilt-min.md",
        "title": "Uluslararası Hz. Ömer Sempozyumu (3. Cilt)",
        "author": "Komisyon (29 Bildiri)",
        "editorOrTranslator": "Prof. Dr. Ali Aksu (Ed.)",
        "publisher": "Cumhuriyet Üniversitesi Yayınları",
        "year": "2018",
        "category": "Akademik Sempozyum",
        "approach": "Fıkıh, Kur'ân, Hadis, Tasavvuf ve Mezhepler",
        "description": "2018 Sivas Uluslararası Hz. Ömer Sempozyumu üçüncü cildi: içtihat ve re'y metodolojisi, zekât ve ceza uygulamaları, Kur'ân ve hadis ilimleri, tasavvuf ve mezhepler tarihinde Hz. Ömer konulu 29 tebliğ.",
        "parser": lambda txt: parse_symposium(txt, 3)[0],
        "volume": 3,
    },
    {
        "slug": "balci-diplomasi",
        "filename": "İsrafil Balcı - Hz. Ömer Döneminde Diplomasi.md",
        "title": "Hz. Ömer Döneminde Diplomasi",
        "author": "Prof. Dr. İsrafil Balcı",
        "editorOrTranslator": None,
        "publisher": "Ankara Okulu Yayınları",
        "year": "2006",
        "category": "Tematik Araştırma",
        "approach": "Diplomasi ve Uluslararası İlişkiler Tarihi",
        "description": "Hz. Ömer devrinde elçilik kurumu, antlaşmalar, diplomatik yazışmalar ile Sâsânî, Bizans, Afrika ve Asya devletleriyle yürütülen dış politika süreçlerini inceleyen monografi.",
        "parser": parse_balci,
    },
    {
        "slug": "saricik-adalet",
        "filename": "_MConverter.eu_Adalet Timsali Hz. Omer (r.a.) - Murat Saricik.md",
        "title": "Adalet Timsali Hz. Ömer (r.a.)",
        "author": "Prof. Dr. Murat Sarıcık",
        "editorOrTranslator": None,
        "publisher": "Nesil Yayınları",
        "year": "2015",
        "category": "Tematik Biyografi",
        "approach": "Adalet ve Ahlâk Eksenli Tarih Anlatımı",
        "description": "Hz. Ömer'in ihtidasından hilafet yıllarındaki adalet ve idare ilkelerine uzanan, 120'yi aşkın tematik başlık altında kaleme alınmış biyografik inceleme.",
        "parser": parse_saricik,
    },
    {
        "slug": "temmavi-sistemler",
        "filename": "S.Muhammed et Temmavi - Hz.Ömer ve Modern Sistemler.md",
        "title": "Hz. Ömer ve Modern Sistemler",
        "author": "Prof. Dr. Süleyman Muhammed et-Temmâvî",
        "editorOrTranslator": "Kayıhan Yayınları Tercümesi",
        "publisher": "Kayıhan Yayınları",
        "year": "1988",
        "category": "Devlet ve İdare",
        "approach": "Anayasa Hukuku ve İdare Bilimi Karşılaştırması",
        "description": "Mısırlı anayasa ve idare hukukçusu et-Temmâvî'nin, Hz. Ömer'in devlet teşkilatını, yargı bağımsızlığını ve denetim mekanizmalarını modern hukuk sistemleriyle mukayese ettiği klasik eser.",
        "parser": parse_temmavi,
    },
    {
        "slug": "haksal-hak-dilli",
        "filename": "Ali_Haydar_Haksal_Hz_Ömer_r_a_Sevgili'nin_Hak_Dili_Arkadaşı.md",
        "title": "Sevgili'nin Hak Dili Arkadaşı: Hz. Ömer (r.a.)",
        "author": "Ali Haydar Haksal",
        "editorOrTranslator": None,
        "publisher": "Semerkand Yayınları",
        "year": "2016",
        "category": "Edebî Biyografi",
        "approach": "Siyer ve Edebiyat Anlatısı",
        "description": "Mekke, Medine ve Hilafet dönemleri ekseninde Hz. Ömer'in Hz. Peygamber ile yakınlığını ve iç dünyasını edebî bir üslupla anlatan kapsamlı siyer eseri.",
        "parser": parse_haksal,
    },
    {
        "slug": "bursali-adalet",
        "filename": "Mustafa_Necati_Bursalı_Hz_Ömer_r_a_Hak_ve_Adalet_Güneşi.md",
        "title": "Hak ve Adalet Güneşi Hz. Ömer (r.a.)",
        "author": "Mustafa Necati Bursalı",
        "editorOrTranslator": None,
        "publisher": "Çelik Yayınevi",
        "year": "2012",
        "category": "Klasik Anlatı",
        "approach": "Menkıbevi ve Edebî Siyer",
        "description": "Hekimoğlu İsmail'in takdimiyle yayımlanan, Hz. Ömer'in hayatını, fetihlerini ve adalet hassasiyetini anlatan klasik edebî biyografi.",
        "parser": parse_bursali,
    },
    {
        "slug": "fayda-gayrimuslimler",
        "filename": "__FAYDA_OCR__",
        "title": "Hz. Ömer Zamanında Gayr-ı Müslimler",
        "author": "Prof. Dr. Mustafa Fayda",
        "editorOrTranslator": None,
        "publisher": "Marmara Üniversitesi İlahiyat Fakültesi Yayınları",
        "year": "1989",
        "category": "Tematik Araştırma",
        "approach": "Zimmî Hukuku ve Sosyal Tarih",
        "description": "Hz. Ömer döneminde fethedilen topraklardaki gayrimüslimlerin hukukî statüsünü, cizye ve haraç uygulamalarını, ahidnâmeleri ve toplumsal hakları inceleyen öncü akademik çalışma.",
        "parser": parse_fayda_ocr,
    },
    {
        "slug": "azimli-farkli-okumak",
        "filename": "Mehmet_Azimli_Dört_Halife'yi_Farklı_Okumak_2_Hz_Ömer_Ankara_Okulu.md",
        "title": "Dört Halife'yi Farklı Okumak 2: Hz. Ömer",
        "author": "Prof. Dr. Mehmet Azimli",
        "editorOrTranslator": None,
        "publisher": "Ankara Okulu Yayınları",
        "year": "2013",
        "category": "Eleştirel Tarih",
        "approach": "Tarihsel Tenkit ve Rivayet Analizi",
        "description": "Hz. Ömer dönemine dair yerleşik rivayetleri tarihsel bağlam ve kaynak tenkidi perspektifiyle yeniden değerlendiren eleştirel İslam tarihi çalışması.",
        "parser": parse_azimli,
    },
    {
        "slug": "numani-hz-omer",
        "filename": "Şibli Numani - Hz.Ömer.md",
        "title": "Bütün Yönleriyle Hz. Ömer ve Devlet İdaresi",
        "author": "Şiblî Nu'mânî",
        "editorOrTranslator": "Dr. Talip Yaşar Alp (Trc.)",
        "publisher": "Hikmet-Dava-Çağ Yayınları",
        "year": "1975",
        "category": "Klasik Tarih ve İdare",
        "approach": "Klasik İslâm Tarihçiliği ve İdare Analizi",
        "description": "Büyük Hintli İslam tarihçisi Şiblî Nu'mânî'nin tarih metodolojisi mukaddimesiyle başlayıp fetihler ve devlet idaresini ele aldığı klasik eseri.",
        "parser": parse_numani,
    },
    {
        "slug": "agirakca-hz-omer",
        "filename": "Hz. Omer - Ahmed Agirakca.md",
        "title": "Hz. Ömer",
        "author": "Prof. Dr. Ahmed Ağırakça",
        "editorOrTranslator": None,
        "publisher": "Beyan Yayınları",
        "year": "2019",
        "category": "Özlü Biyografi",
        "approach": "Tarihsel Biyografi",
        "description": "Hz. Ömer'in doğumundan hilafetine, fetihlerinden şahsiyet ve adalet anlayışına kadar temel tarihî çizgileri özetleyen akademik biyografi.",
        "parser": parse_agirakca,
    },
    {
        "slug": "kose-hz-omer",
        "filename": "Hz. Omer - Feyza Betul Kose.md",
        "title": "Hz. Ömer",
        "author": "Doç. Dr. Feyza Betül Köse",
        "editorOrTranslator": None,
        "publisher": "Beyan Yayınları",
        "year": "2020",
        "category": "Özlü Biyografi",
        "approach": "Akademik Biyografi",
        "description": "Kabilesi, ailesi, İslam öncesi hayatı, Medine dönemi, hilafeti ve hakkında nâzil olan ayetler başlıklarıyla hazırlanmış derli toplu biyografi.",
        "parser": parse_kose,
    },
    {
        "slug": "ramazanoglu-hz-omer",
        "filename": "Hz Ömer Ra- Mahmud Sami Ramazanoğlu.md",
        "title": "Hz. Ömerü'l-Fârûk (r.a.)",
        "author": "Mahmud Sâmî Ramazanoğlu",
        "editorOrTranslator": None,
        "publisher": "Erkam Yayınları",
        "year": "2018",
        "category": "Klasik Anlatı",
        "approach": "Tasavvufî ve İrşad Eksenli Siyer",
        "description": "Hz. Ömer'in hikmetli sözleri, faziletleri, halifelik dönemi olayları ve hükümet nizamını irşad üslubuyla aktaran klasik eser.",
        "parser": parse_ramazanoglu,
    },
    {
        "slug": "tdv-islam-ansiklopedisi-omer",
        "filename": "__TDV_MHTML__",
        "title": "TDV İslâm Ansiklopedisi: ÖMER Maddesi",
        "author": "Prof. Dr. Mustafa Fayda & Prof. Dr. Muhsin Koçak",
        "editorOrTranslator": None,
        "publisher": "Türkiye Diyanet Vakfı İslâm Araştırmaları Merkezi (İSAM)",
        "year": "2007",
        "category": "Ansiklopedi Maddesi",
        "approach": "Akademik Başvuru Maddesi",
        "description": "TDV İslâm Ansiklopedisi 34. ciltte yayımlanan 'Ömer' maddesi: Prof. Dr. Mustafa Fayda'nın kaleminden hayatı, hilafeti, fetihleri, idarî-malî teşkilatı ve bibliyografyası ile Prof. Dr. Muhsin Koçak'ın kaleminden fıkıh ve içtihat anlayışı.",
        "parser": parse_tdv_mhtml,
    },
]


def build_citations(book: Dict[str, Any], chapter_title: str, chapter_author: str) -> Dict[str, str]:
    is_symp = book["slug"].startswith("sempozyum-")
    pub = book["publisher"]
    year = book["year"]
    if is_symp:
        vol = book["volume"]
        isnad = (
            f'{chapter_author}, "{chapter_title}", Uluslararası Hz. Ömer Sempozyumu, '
            f'ed. Ali Aksu (Sivas: {pub}, {year}), {vol}. Cilt.'
        )
        apa = (
            f"{chapter_author} ({year}). {chapter_title}. İçinde A. Aksu (Ed.), "
            f"Uluslararası Hz. Ömer Sempozyumu (C. {vol}). {pub}."
        )
        footnote = (
            f'{chapter_author}, "{chapter_title}", Uluslararası Hz. Ömer Sempozyumu, '
            f"ed. Ali Aksu, {pub}, Sivas {year}, C. {vol}."
        )
    else:
        author = book["author"]
        tr_part = f", {book['editorOrTranslator']}" if book.get("editorOrTranslator") else ""
        isnad = f'{author}, {book["title"]}{tr_part} ({pub}, {year}), "{chapter_title}".'
        apa = f"{author} ({year}). {chapter_title}. İçinde {book['title']}. {pub}."
        footnote = f'{author}, {book["title"]}{tr_part}, {pub}, {year}, "{chapter_title}".'
    return {"isnad": isnad, "apa": apa, "footnote": footnote}


def ingest(allow_missing_fayda: bool = False) -> int:
    corpus_files = resolve_corpus_files()
    os.makedirs(OUT_BOOKS_DIR, exist_ok=True)

    catalog_books: List[Dict[str, Any]] = []
    symposium_papers: List[Dict[str, Any]] = []
    total_chapters = 0
    total_words = 0

    for book in BOOKS_CONFIG:
        slug = book["slug"]
        fname = book["filename"]
        if fname == "__FAYDA_OCR__":
            if not os.path.isfile(FAYDA_OCR_PATH):
                msg = f"Missing Fayda OCR source: {FAYDA_OCR_PATH}"
                if not allow_missing_fayda:
                    print(f"[ERROR] {msg}", file=sys.stderr)
                    return 1
                print(f"[WARN] {msg} (skipped due to --allow-missing-fayda)")
                continue
            with open(FAYDA_OCR_PATH, "r", encoding="utf-8", errors="replace") as fh:
                raw_chapters = book["parser"](fh.read())
        elif fname == "__TDV_MHTML__":
            if not os.path.isfile(TDV_MHTML_PATH):
                print(f"[ERROR] Missing TDV MHTML source: {TDV_MHTML_PATH}", file=sys.stderr)
                return 1
            with open(TDV_MHTML_PATH, "rb") as fh:
                raw_chapters = book["parser"](fh.read())
        else:
            norm_name = unicodedata.normalize("NFC", fname)
            if norm_name not in corpus_files:
                print(f"[ERROR] Missing source file: {norm_name}", file=sys.stderr)
                return 1
            with open(corpus_files[norm_name], "r", encoding="utf-8", errors="replace") as fh:
                raw_chapters = book["parser"](fh.read())

        aggressive_ocr = slug in (
            "haksal-hak-dilli",
            "bursali-adalet",
            "azimli-farkli-okumak",
            "numani-hz-omer",
            "balci-diplomasi",
            "sempozyum-1",
            "sempozyum-2",
            "sempozyum-3",
            "temmavi-sistemler",
            "fayda-gayrimuslimler",
        )
        non_empty_chapters = []
        for ch in raw_chapters:
            if "pre_html" in ch:
                rendered_html = ch["pre_html"]
                toc = ch.get("pre_toc", [])
            else:
                rendered_html, toc = render_lines_to_html(
                    ch["lines"],
                    allow_bold_subheadings=ch.get("allow_bold_subheadings", True),
                    aggressive_ocr=aggressive_ocr,
                )
            plain = html_to_plain(rendered_html)
            wc = count_words(plain)
            if wc == 0:
                continue
            ch["html"] = rendered_html
            ch["toc"] = toc
            ch["wordCount"] = wc
            non_empty_chapters.append(ch)

        book_out_dir = os.path.join(OUT_BOOKS_DIR, slug)
        if os.path.isdir(book_out_dir):
            shutil.rmtree(book_out_dir)
        os.makedirs(book_out_dir, exist_ok=True)

        used_ch_slugs: set = set()
        prepared: List[Dict[str, Any]] = []
        for ch in non_empty_chapters:
            ch_slug = unique_slug(slugify(ch["title"], max_len=64), used_ch_slugs)
            ch["slug"] = ch_slug
            prepared.append(ch)

        book_word_count = 0
        catalog_chapters: List[Dict[str, Any]] = []

        for idx, ch in enumerate(prepared):
            prev_ref = {"slug": prepared[idx - 1]["slug"], "title": prepared[idx - 1]["title"]} if idx > 0 else None
            next_ref = {"slug": prepared[idx + 1]["slug"], "title": prepared[idx + 1]["title"]} if idx + 1 < len(prepared) else None
            ch_author = ch.get("chapterAuthor") or book["author"]
            wc = ch["wordCount"]
            reading_min = max(1, round(wc / 200))
            book_word_count += wc

            ch_payload = {
                "bookSlug": slug,
                "bookTitle": book["title"],
                "author": book["author"],
                "slug": ch["slug"],
                "title": ch["title"],
                "chapterAuthor": ch_author,
                "wordCount": wc,
                "readingMinutes": reading_min,
                "html": ch["html"],
                "toc": ch["toc"],
                "citation": build_citations(book, ch["title"], ch_author),
                "prev": prev_ref,
                "next": next_ref,
            }
            ch_path = os.path.join(book_out_dir, f"{ch['slug']}.json")
            with open(ch_path, "w", encoding="utf-8") as fh:
                json.dump(ch_payload, fh, ensure_ascii=False, indent=2)

            catalog_chapters.append({
                "slug": ch["slug"],
                "title": ch["title"],
                "author": ch_author,
                "wordCount": wc,
                "readingMinutes": reading_min,
                "headings": ch["toc"],
            })

            if slug.startswith("sempozyum-") and ch.get("is_paper"):
                symposium_papers.append({
                    "volume": book["volume"],
                    "slug": ch["slug"],
                    "bookSlug": slug,
                    "title": ch["title"],
                    "author": ch_author,
                    "theme": ch.get("theme", "Hayatı & Siyer"),
                    "abstract": ch.get("abstract", ""),
                    "wordCount": wc,
                    "href": f"/kutuphane/{slug}/{ch['slug']}/",
                })

        total_chapters += len(prepared)
        total_words += book_word_count

        catalog_books.append({
            "slug": slug,
            "title": book["title"],
            "author": book["author"],
            "editorOrTranslator": book.get("editorOrTranslator"),
            "publisher": book["publisher"],
            "year": book["year"],
            "category": book["category"],
            "approach": book["approach"],
            "description": book["description"],
            "wordCount": book_word_count,
            "chapterCount": len(prepared),
            "chapters": catalog_chapters,
        })
        print(f"Ingested {slug:22s} | chapters={len(prepared):2d} | words={book_word_count:7d}")

    catalog_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "totalBooks": len(catalog_books),
        "totalChapters": total_chapters,
        "totalWords": total_words,
        "books": catalog_books,
    }
    with open(os.path.join(OUT_DATA_DIR, "catalog.json"), "w", encoding="utf-8") as fh:
        json.dump(catalog_payload, fh, ensure_ascii=False, indent=2)

    with open(os.path.join(OUT_DATA_DIR, "symposium.json"), "w", encoding="utf-8") as fh:
        json.dump(symposium_papers, fh, ensure_ascii=False, indent=2)

    print(f"\nDONE: {len(catalog_books)} books, {total_chapters} chapters, {total_words} words, {len(symposium_papers)} symposium papers.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest Hz. Ömer corpus into structured JSON chapters.")
    parser.add_argument("--allow-missing-fayda", action="store_true", help="Proceed with 14 books if fayda-ocr.txt is not yet staged.")
    args = parser.parse_args()
    return ingest(allow_missing_fayda=args.allow_missing_fayda)


if __name__ == "__main__":
    raise SystemExit(main())
