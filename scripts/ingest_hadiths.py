#!/usr/bin/env python3
"""Ingest Hz. Ömer b. Hattâb (r.a.) hadiths from 5 GitHub repositories into Astro JSON data.

Sources (in site/data-raw/hadith/):
1. fawazahmed0/hadith-api (fawaz/tur-*.json + fawaz/ara-*.json)
2. HasanEksi/Riyazus-Salihin-Veritabani-HadisKitaplari.com (riyazus-salihin/riyazus-salihin-hadisleri.json)
3. 03tekno/hadis-akademi (hadis-akademi/hdslr.json)
4. AhmedBaset/hadith-json (hadith-json/db/by_book/...)
5. mhashim6/Open-Hadith-Data (open-hadith-data/*/*.csv)
"""

from __future__ import annotations

import csv
import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SITE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = SITE_DIR / "data-raw" / "hadith"
OUT_INDEX = SITE_DIR / "src" / "data" / "hadiths-index.json"
OUT_COLLECTIONS_DIR = SITE_DIR / "src" / "data" / "hadiths"


SOURCE_REPOS_META = [
    {
        "name": "fawazahmed0/hadith-api",
        "url": "https://github.com/fawazahmed0/hadith-api",
        "description": "Kütüb-i Sitte, Muvatta ve Nevevî Kırk Hadis Türkçe ve Arapça eşleştirilmiş edisyonları",
    },
    {
        "name": "HasanEksi/Riyazus-Salihin-Veritabani-HadisKitaplari.com",
        "url": "https://github.com/HasanEksi/Riyazus-Salihin-Veritabani-HadisKitaplari.com",
        "description": "Riyâzü's-Sâlihîn Türkçe ve Arapça paralel hadis veritabanı",
    },
    {
        "name": "03tekno/hadis-akademi",
        "url": "https://github.com/03tekno/hadis-akademi",
        "description": "İbrâhim Canan Kütüb-i Sitte Muhtasarı, Sünen-i Nesâî ve Rezîn Türkçe hadis derlemesi",
    },
    {
        "name": "AhmedBaset/hadith-json",
        "url": "https://github.com/AhmedBaset/hadith-json",
        "description": "Bölüm/kitâb üst verileri, Riyâzü's-Sâlihîn bâb eşleştirmeleri, Müsned-i Ahmed ve Sünen-i Dârimî Arapça metinleri",
    },
    {
        "name": "mhashim6/Open-Hadith-Data",
        "url": "https://github.com/mhashim6/Open-Hadith-Data",
        "description": "Müsned-i Ahmed b. Hanbel ve Sünen-i Dârimî tam Arapça hadis külliyatı",
    },
]


# Turkish scholarly kitâb / bölüm title mapping for fawaz section names
SECTION_TR_MAP: dict[str, str] = {
    "revelation": "Bed'ü'l-Vahy (Vahyin Başlangıcı)",
    "belief": "Îmân",
    "faith": "Îmân",
    "the book of faith": "Îmân",
    "the book of faith and its signs": "Îmân ve Alâmetleri",
    "knowledge": "İlim",
    "chapters on knowledge": "İlim",
    "ablutions (wudu')": "Vudû (Abdest)",
    "the book of purification": "Tahâret (Temizlik)",
    "purification": "Tahâret",
    "purification (kitab al-taharah)": "Tahâret",
    "the book of purification and its sunnah": "Tahâret ve Sünnetleri",
    "the book of water": "Sular (Miyâh)",
    "bathing (ghusl)": "Gusül",
    "menstrual periods": "Hayız",
    "the book of menstruation and istihadah": "Hayız ve İstihâza",
    "rubbing hands and feet with dust (tayammum)": "Teyemmüm",
    "the book of ghusl and tayammum": "Gusül ve Teyemmüm",
    "prayers (salat)": "Salât (Namaz)",
    "the book of salah": "Salât (Namaz)",
    "the book of the prayer": "Salât (Namaz)",
    "times of the prayers": "Namaz Vakitleri (Mevâkît)",
    "the book of the times (of prayer)": "Namaz Vakitleri",
    "call to prayers (adhaan)": "Ezân",
    "the book of the adhan (the call to prayer)": "Ezân",
    "the book of the masjids": "Mescidler",
    "the book of the qiblah": "Kıble",
    "the book of leading the prayer (al-imamah)": "İmâmet",
    "the book of the Friday prayer": "Cuma Namazı",
    "friday prayer": "Cuma Namazı",
    "the two festivals": "Bayram Namazları (Îdeyn)",
    "fear prayer": "Korku Namazı",
    "witr prayer": "Vitir Namazı",
    "invoking Allah for rain (istisqaa)": "Yağmur Duası (İstiskâ)",
    "asking for rain": "Yağmur Duası (İstiskâ)",
    "eclipses": "Küsûf (Güneş ve Ay Tutulması)",
    "prostration during recital of qur'an": "Tilâvet Secdesi",
    "shortening the prayers (at-taqseer)": "Sefer Namazı (Taksîr)",
    "prayer at night (tahajjud)": "Teheccüd",
    "virtues of prayer at masjid makkah and madinah": "Mekke ve Medine Mescidlerinin Fazîleti",
    "actions while praying": "Namazda Amel",
    "forgetfulness in prayer": "Sehiv Secdesi",
    "funerals (al-janaa'iz)": "Cenâiz (Cenaze)",
    "burials": "Cenâiz",
    "chapters regarding funerals": "Cenâiz",
    "the book of funerals": "Cenâiz",
    "obligatory charity tax (zakat)": "Zekât",
    "zakat": "Zekât",
    "the book of zakah": "Zekât",
    "hajj (pilgrimage)": "Hac",
    "chapters on hajj rituals": "Hac Menâsiki",
    "the book of hajj": "Hac",
    "the book of the rituals of hajj": "Hac Menâsiki",
    "`umrah (minor pilgrimage)": "Umre",
    "pilgrims prevented from completing the pilgrimage": "İhsâr",
    "penalty of hunting while on pilgrimage": "Hacda Av Cezası",
    "virtues of madinah": "Medîne'nin Fazîleti",
    "fasting": "Oruç (Savm)",
    "the book of fasting": "Oruç (Savm)",
    "praying at night in ramadaan (taraweeh)": "Terâvih",
    "virtues of the night of qadr": "Kadir Gecesi",
    "retiring to a mosque for remembrance of allah (i'tikaf)": "İ'tikâf",
    "sales and trade": "Alışveriş (Büyû')",
    "business transactions": "Alışveriş (Büyû')",
    "commercial transactions (kitab al-buyu)": "Alışveriş (Büyû')",
    "the book of financial transactions": "Büyû' (Alışveriş)",
    "sales in which a price is paid for goods to be delivered later (as-salam)": "Selem",
    "shuf'a": "Şuf'a",
    "hiring": "İcâre (Kira)",
    "transference of a debt from one person to another (al-hawaala)": "Havâle",
    "kafalah": "Kefâlet",
    "representation, authorization, business by proxy": "Vekâlet",
    "agriculture": "Müzâraa ve Ziraat",
    "distribution of water": "Müsâkât ve Su Taksimi",
    "loans, payment of loans, freezing of property, bankruptcy": "İstikrâz ve İflâs",
    "khusoomaat": "Husûmât",
    "lost things picked up by someone (luqatah)": "Lukata (Buluntu Mal)",
    "oppressions": "Mezâlim (Haksızlıklar)",
    "partnership": "Şirket",
    "mortgaging": "Rehin",
    "manumission of slaves": "Itk (Köle Âzâdı)",
    "makaatib": "Mükâteb",
    "gifts": "Hibe",
    "witnesses": "Şehâdet",
    "chapters on witnesses": "Şehâdet",
    "peacemaking": "Sulh",
    "conditions": "Şurut (Şartlar)",
    "wills and testaments (wasaayaa)": "Vesâyâ (Vasiyetler)",
    "chapters on wasaya (wills and testament)": "Vesâyâ (Vasiyetler)",
    "fighting for the cause of allah (jihaad)": "Cihâd ve Siyer",
    "jihad (kitab al-jihad)": "Cihâd",
    "the book of jihad": "Cihâd",
    "one-fifth of booty to the cause of allah (khumus)": "Humus ve Ganimet",
    "jizyah and mawaada'ah": "Cizye ve Müvâdaa",
    "beginning of creation": "Bed'ü'l-Halk (Yaratılışın Başlangıcı)",
    "prophets": "Enbiyâ (Peygamberler)",
    "virtues and merits of the prophet (pbuh) and his companions": "Menâkıb",
    "companions of the prophet": "Fedâilü's-Sahâbe",
    "merits of the helpers in madinah (ansaar)": "Menâkıbu'l-Ensâr",
    "military expeditions led by the prophet (pbuh) (al-maghaazi)": "Megâzî (Gazveler)",
    "prophetic commentary on the qur'an (tafsir of the prophet (pbuh))": "Tefsîr",
    "chapters on tafsir": "Tefsîr",
    "virtues of the qur'an": "Fedâilü'l-Kur'ân",
    "chapters on the virtues of the qur'an": "Fedâilü'l-Kur'ân",
    "wedlock, marriage (nikaah)": "Nikâh",
    "marriage (kitab al-nikah)": "Nikâh",
    "the book of marriage": "Nikâh",
    "divorce": "Talâk (Boşanma)",
    "divorce (kitab al-talaq)": "Talâk",
    "the book of divorce": "Talâk",
    "supporting the family": "Nafaka",
    "food, meals": "Et'ime (Yiyecekler)",
    "chapters on food": "Et'ime (Yiyecekler)",
    "sacrifice on occasion of birth (`aqiqah)": "Akîka",
    "hunting, slaughtering": "Sayd ve Zebâih",
    "chapters on hunting": "Sayd (Av)",
    "chapters on slaughtering": "Zebâih (Kesim)",
    "al-adha festival sacrifice (adaahi)": "Edâhî (Kurban)",
    "chapters on sacrifices": "Edâhî (Kurban)",
    "drinks": "Eşribe (İçecekler)",
    "chapters on drinks": "Eşribe (İçecekler)",
    "patients": "Merdâ (Hastalar)",
    "medicine": "Tıp",
    "chapters on medicine": "Tıp",
    "dress": "Libâs (Giyim)",
    "chapters on dress": "Libâs (Giyim)",
    "clothing (kitab al-libas)": "Libâs (Giyim)",
    "good manners and form (al-adab)": "Edeb",
    "chapters on manners": "Edeb",
    "general behavior (kitab al-adab)": "Edeb",
    "asking permission": "İsti'zân (İzin İsteme)",
    "chapters on seeking permission": "İsti'zân",
    "invocations": "Deavât (Dualar)",
    "chapters on supplication": "Deavât (Dualar)",
    "to make the heart tender (ar-riqaq)": "Rikâk (Kalbi Yumuşatan Hususlar)",
    "chapters on zuhd": "Zühd",
    "divine will (al-qadar)": "Kader",
    "chapters on al-qadar": "Kader",
    "oaths and vows": "Eymân ve Nüzûr (Yemin ve Adaklar)",
    "expiation for unfulfilled oaths": "Yemin Kefâreti",
    "laws of inheritance (al-faraa'id)": "Ferâiz (Miras)",
    "chapters on inheritance": "Ferâiz (Miras)",
    "chapters on shares of inheritance": "Ferâiz (Miras)",
    "limits and punishments set by allah (hudood)": "Hudûd (Had Cezaları)",
    "prescribed punishments (kitab al-hudud)": "Hudûd",
    "punishment of disbelievers at war with allah and his messenger": "Muhâriblerin Cezası",
    "blood money (ad-diyat)": "Diyetler",
    "blood-money": "Diyetler",
    "apostates": "Mürtedler",
    "(statements made under) coercion": "İkrâh (Zorlama)",
    "tricks": "Hiyel",
    "interpretation of dreams": "Rüya Tabiri (Ta'bîr)",
    "chapters on dreams": "Rüya",
    "afflictions and the end of the world": "Fiten",
    "chapters on al-fitan": "Fiten",
    "judgments (ahkaam)": "Ahkâm (Yargı ve Yönetim)",
    "the office of the judge (kitab al-aqdiyah)": "Akdiye (Kaza/Yargı)",
    "wishes": "Temennî",
    "accepting information given by a truthful person": "Haber-i Vâhid",
    "holding fast to the qur'an and sunnah": "İ'tisâm bi'l-Kitâb ve's-Sünne",
    "oneness, uniqueness of allah (tawheed)": "Tevhîd",
    "chapters on virtues": "Menâkıb",
    "chapters on righteousness and maintaining good relations with relatives": "Birr ve Sıla",
    "chapters on parables": "Emsâl",
    "chapters on recitation": "Kırâat",
    "combing the hair (kitab al-tarajjul)": "Tereccül (Saç ve Bakım)",
    "battles (kitab al-malahim)": "Melâhim",
    "divination and omens (kitab al-kahanah wa al-tatayyur)": "Kihânet ve Tıyere",
    "the book of leadership (al-imarah)": "İmâre (Yönetim)",
    "the book of the merits of the companions": "Fedâilü's-Sahâbe",
    "the book of heart-melting traditions": "Rikâk",
    "the book of repentance": "Tevbe",
    "the book of paradise, its description, its bounties and its inhabitants": "Cennet ve Nimetleri",
    "the book of tribulations and portents of the last hour": "Fiten ve Eşrâtü's-Sâa",
    "the book of asceticism and softening of hearts": "Zühd ve Rikâk",
    "the book of drinks": "Eşribe",
    "the book of food": "Et'ime",
    "the book of clothing and adornment": "Libâs ve Zînet",
    "the book of oaths": "Eymân",
    "the book of vows": "Nüzûr",
    "the book of judicial decisions": "Akdiye",
    "the book of jihad and expeditions": "Cihâd ve Siyer",
    "the book of virtue, enjoining good manners, and joining of the ties of kinship": "Birr, Sıla ve Âdâb",
    "the book of destiny": "Kader",
    "the book of knowledge": "İlim",
    "the book of remembrance of allah, supplication, repentance and seeking forgiveness": "Zikir, Dua ve Tevbe",
    "the book of tafsir": "Tefsîr",
    "the book of gifts": "Hibe",
    "the book of wills": "Vesâyâ",
    "the book of inheritance": "Ferâiz",
    "the book of emancipation of slaves": "Itk",
    "the book of transactions": "Büyû'",
    "the book of agriculture": "Müsâkât",
    "the book of marriage (nikah)": "Nikâh",
    "the book of suckling": "Radâ (Süt Emme)",
    "the book of li'an": "Liân",
    "the book of fasting (sawm)": "Oruç",
    "the book of i'tikaf": "İ'tikâf",
    "the book of prayer": "Salât (Namaz)",
    "the book of mosques and places of prayer": "Mescidler",
    "the book of prayer - travellers": "Müsâfir Namazı",
    "the book of prayer - friday": "Cuma Namazı",
    "the book of prayer - two eids": "Bayram Namazları",
    "the book of prayer - rain": "İstiskâ",
    "the book of prayer - eclipses": "Küsûf",
    "the book of prayer - funerals": "Cenâiz",
    "the book of legal punishments": "Hudûd",
    "the book of oaths, muharibin, qisas (retaliation), and diyat (bloodwit)": "Kasâme, Muhâribler ve Kısas",
    "the book of peace (sulh)": "Sulh",
    "the book of virtues": "Fedâil",
    "the book of salutation": "Selâm",
    "the book of poetry": "Şiir",
    "the book of vision": "Rüya",
    "the book of general behaviour": "Edeb",
    "introduction": "Mukaddime",
    "the book on al-witr": "Vitir Namazı",
    "the book on business": "Alışveriş (Büyû')",
    "the book on faith": "Îmân",
    "the book on suckling": "Radâ (Süt Emme)",
    "the book on traveling": "Sefer Namazı",
    "the book on the day of friday": "Cuma",
    "the book on the two eids": "Bayramlar (Îdeyn)",
    "the two festivals (eids)": "Bayramlar (Îdeyn)",
    "the two 'ids": "Bayramlar (Îdeyn)",
    "the decree": "Kaza ve Hükümler (Akdiye)",
    "the description of the prophet, may allah bless him and grant him peace": "Şemâil ve Sıfat-ı Nebî",
    "the qibla": "Kıble",
    "the book of forgiveness": "İstiğfar ve Tevbe",
    "the book of greetings": "Selâm",
    "the book of miscellaneous ahadith of significant values": "Muhtelif Fazîletli Hadisler (Mensûrât)",
    "the book of miscellany": "Mukaddimât ve Muhtelif Konular",
    "the book of praise and gratitude to allah": "Hamd ve Şükür",
    "the book of visiting the sick": "Hasta Ziyareti",
    "the book of the prohibited actions": "Yasaklanan Fiiller (Menhîyyât)",
    "characteristics of the hypocrites and rulings concerning them": "Münâfıkların Sıfatları",
    "the book of menstruation": "Hayız",
    "the book of musaqah": "Müsâkât",
    "the book of zuhd and softening of hearts": "Zühd ve Rikâk",
    "the book on government": "İmâre (Yönetim)",
    "model behavior of the prophet (kitab al-sunnah)": "Sünnet (Kitâbü's-Sünne)",
    "the book of lost and found items": "Lukata (Buluntu Mal)",
    "the promised deliverer (kitab al-mahdi)": "Mehdî ve Fiten",
    "the book of the adhan and the sunnah regarding it": "Ezân ve Sünnetleri",
    "the book of the sunnah": "Mukaddime (Sünnet)",
    "the chapters on charity": "Sadaka ve Zekât",
    "the chapters on expiation": "Kefâretler",
    "the chapters on pawning": "Rehin",
    "the chapters on rulings": "Ahkâm",
    "سنن الدارمي": "Sünen-i Dârimî",
    "كِتَاب الصَّلَاةِ": "Salât (Namaz)",
    "كِتَاب الطَّهَارَةِ": "Tahâret",
    "كِتَاب الْجِهَادِ": "Cihâd",
    "مِنْ كِتَابِ الزَّكَاةِ": "Zekât",
    "مِنْ كِتَابِ الْفَرَائِضِ": "Ferâiz (Miras)",
    "مِنْ كِتَابِ الْمَنَاسِكِ": "Menâsik (Hac)",
    "مِنْ كِتَابِ الْوَصَايَا": "Vesâyâ",
    "وَمِنْ كِتَابِ الدِّيَاتِ": "Diyetler",
    "وَمِنْ كِتَابِ الرُّؤْيَا": "Rüya",
    "وَمِنْ كِتَابِ الرِّقَاقِ": "Rikâk",
    "وَمِنْ كِتَابِ السِّيَرِ": "Siyer",
    "وَمِنْ كِتَابِ الصَّوْمِ": "Oruç (Savm)",
    "وَمِنْ كِتَابِ الطَّلَاقِ": "Talâk",
    "وَمِنْ كِتَابِ النُّذُورِ وَالْأَيْمَانِ": "Eymân ve Nüzûr",
    "وَمِنْ كِتَابِ النِّكَاحِ": "Nikâh",
    "وَمِنْ كِتَابِ الِاسْتِئْذَانِ": "İsti'zân",
    "وَمِنْ كِتَابِ الْأَشْرِبَةِ": "Eşribe (İçecekler)",
    "وَمِنْ كِتَابِ الْبُيُوعِ": "Büyû' (Alışveriş)",
    "وَمِنْ كِتَابِ الْحُدُودِ": "Hudûd",
    "وَمِنْ كِتَابِ فَضَائِلِ الْقُرْآنِ": "Fedâilü'l-Kur'ân",
    "وَمِنْ كِتَابِ الأَطْعِمَةِ": "Et'ime (Yiyecekler)",
    "وَمِنْ كِتَابِ الصَّيْدِ": "Sayd ve Zebâih",
    "وَمِنْ كِتَابِ الأَضَاحِي": "Edâhî (Kurban)",
    "المقدمة": "Mukaddime",
}


def translate_section(name: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return "Genel Bölüm"
    if raw in SECTION_TR_MAP:
        return SECTION_TR_MAP[raw]
    norm_raw = norm_ar(raw).strip()
    for k, v in SECTION_TR_MAP.items():
        if norm_ar(k).strip() == norm_raw:
            return v
    key = raw.lower().strip()
    if key in SECTION_TR_MAP:
        return SECTION_TR_MAP[key]
    # Try stripping common prefixes
    stripped = re.sub(r"^(?:the\s+book\s+of\s+|chapters?\s+on\s+|chapters?\s+regarding\s+)", "", key).strip()
    if stripped in SECTION_TR_MAP:
        return SECTION_TR_MAP[stripped]
    # Fallback keyword mapping for remaining long titles
    keyword_map = [
        ("purification", "Tahâret"),
        ("wudu", "Abdest"),
        ("prayer", "Namaz (Salât)"),
        ("salah", "Namaz (Salât)"),
        ("salat", "Namaz (Salât)"),
        ("mosque", "Mescidler"),
        ("zakat", "Zekât"),
        ("zakah", "Zekât"),
        ("fasting", "Oruç"),
        ("ramadan", "Ramazan ve Oruç"),
        ("hajj", "Hac"),
        ("pilgrim", "Hac"),
        ("marriage", "Nikâh"),
        ("nikah", "Nikâh"),
        ("divorce", "Talâk"),
        ("transaction", "Büyû' (Alışveriş)"),
        ("sale", "Büyû' (Alışveriş)"),
        ("jihad", "Cihâd"),
        ("funeral", "Cenâiz"),
        ("inheritance", "Ferâiz (Miras)"),
        ("wills", "Vesâyâ"),
        ("oath", "Eymân (Yeminler)"),
        ("vow", "Nüzûr (Adaklar)"),
        ("food", "Et'ime (Yiyecekler)"),
        ("drink", "Eşribe (İçecekler)"),
        ("dress", "Libâs (Giyim)"),
        ("cloth", "Libâs (Giyim)"),
        ("adorn", "Zînet"),
        ("medicine", "Tıp"),
        ("dream", "Rüya"),
        ("vision", "Rüya"),
        ("manner", "Edeb"),
        ("etiquette", "Edeb"),
        ("judg", "Ahkâm ve Kaza"),
        ("punish", "Hudûd"),
        ("hudud", "Hudûd"),
        ("blood", "Diyetler"),
        ("tafsir", "Tefsîr"),
        ("qur'an", "Kur'ân Fazîletleri"),
        ("virtue", "Fedâil ve Menâkıb"),
        ("merit", "Fedâil ve Menâkıb"),
        ("companion", "Sahâbe Fazîletleri"),
        ("expedition", "Megâzî"),
        ("tribulation", "Fiten"),
        ("fitan", "Fiten"),
        ("paradise", "Cennet"),
        ("hell", "Cehennem"),
        ("repentance", "Tevbe"),
        ("supplication", "Deavât (Dualar)"),
        ("knowledge", "İlim"),
        ("destiny", "Kader"),
        ("qadar", "Kader"),
        ("gift", "Hibe"),
        ("hunting", "Av ve Kesim"),
        ("sacrific", "Kurban (Edâhî)"),
        ("slaves", "Itk (Köle Âzâdı)"),
    ]
    for kw, tr in keyword_map:
        if kw in key:
            return tr
    return raw


def norm_ar(s: str) -> str:
    s = re.sub(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u200f\u200e\u0640]", "", s or "")
    return s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")


def mask_non_hattab_ar(s: str) -> str:
    # Abu Dawud's sheikh: عمر بن الخطاب أبو حفص السجستاني
    s = re.sub(r"عمر\s+(?:بن|ابن)\s+الخطاب\s+(?:ابو\s+حفص\s+)?السجستاني", " _OTHER_ ", s)
    # Descendants/relatives of Umar: ابن عمر, عبد الله بن عمر, حفصة بنت عمر, etc.
    s = re.sub(
        r"(?:عبد\s*الله|عبيد\s*الله|سالم|عاصم|حمزة|زيد|بلال|واقد|حفصة|فاطمة|ابو\s+بكر|نافع\s+مولي)\s+(?:بن|ابن|بنت|مولي)\s+عمر(?:\s+(?:بن|ابن)\s+الخطاب)?",
        " _OTHER_ ",
        s,
    )
    s = re.sub(
        r"(?:^|[\s،؛.:\"'\(\[«])(?:و|ف|ب|ل)?(?:ابن|بن|بنت|ابني|بني|بنو|ال|ابو|ابي|ابا|ام)\s+عمر(?:\s+(?:بن|ابن)\s+الخطاب)?(?=\s|$|[،؛.:\"'\)\]»])",
        " _OTHER_ ",
        s,
    )
    # Other Umars: عمر بن عبد العزيز, عمر بن أبي سلمة, عمر بن سعد, etc.
    s = re.sub(
        r"(?:^|[\s،؛.:\"'\(\[«])(?:و|ف|ب|ل)?عمر\s+(?:بن|ابن)\s+(?!الخطاب\b)\S+(?:\s+(?:بن|ابن)\s+\S+)?",
        " _OTHER_ ",
        s,
    )
    s = re.sub(r"(?:^|[\s،؛.:\"'\(\[«])لعمر\s+الله", " _OTHER_ ", s)
    return s


def has_umar_ar(raw: str) -> bool:
    if not raw or not raw.strip():
        return False
    s = norm_ar(raw)
    has_other_umar_story = bool(
        re.search(r"عمر\s+(?:بن|ابن)\s+(?:عبد\s*العزيز|ابي\s+سلمة|سعد|الوليد|اسحاق|يونس|حفص)", s)
    )
    m = mask_non_hattab_ar(s)
    if re.search(r"(?:^|[\s،؛.:\"'\(\[«])(?:و|ف|ب|ل)?عمر\s+(?:بن|ابن)\s+الخطاب\b", m):
        return True
    if re.search(
        r"امير\s+المؤمنين\s+عمر|يا\s+ابن\s+الخطاب|يابن\s+الخطاب|الفاروق|ابي\s+بكر\s+وعمر|ابا\s+بكر\s+وعمر|ابو\s+بكر\s+وعمر",
        m,
    ):
        return True
    if not has_other_umar_story and re.search(
        r"(?:^|[\s،؛.:\"'\(\[«])(?:و|ف|ب|ل)?عمر(?=\s|$|[،؛.:\"'\)\]»])", m
    ):
        return True
    return False


def mask_non_hattab_tr(txt: str) -> str:
    m = re.sub(
        r"(?:Abdullah\s+(?:b\.|bin|İbnu|İbni)\s+)?(?:[İIıi]bn[uüi'\-]*\s*)?Ömer\s*(?:b\.|bin|ibn|ibni|ibnü|İbnu|İbni)['’]?[luü]?-?\s*(?:Abdilaziz|Abdülaziz|Abd[üu]l[- ]?az[îi]z|Eb[iî]\s+Seleme|Sa'd|Saib|es-Saib|Yunus|Muhammed|Ali|Hafs|Hakem|Ata|Atâ|Dinar|Nafi|Abdurrahman|Sabit|Süleym|Kays|Halde|Ka'b|Meymun|Ferruh|Hasan|Hüseyin|Talha|Ubeyd|Hamza|Eb[iî]\s+Bekir|Osman|Musa|Ömer|es-Sicistânî|el-Hattâb\s+es-Sicistânî)",
        " _OTHER_ ",
        txt,
        flags=re.I,
    )
    m = re.sub(
        r"(?:Abdullah|Ubeydullah|Salim|Sâlim|Asım|Hamza|Zeyd|Bilal|Hafsa|Fatıma|Ebu\s+Bekir|Ebû\s+Bekir|Nafi)\s+(?:b\.|bin|ibn|ibni|ibnü|bint|binti|mevla|oğlu|kızı|torunu)\s*(?:b\.)?\s*Ömer(?:\s+(?:b\.|bin|ibn|İbnu|İbni)['’]?[luü]?-?\s*(?:el-)?Hatt[aâ]b)?",
        " _OTHER_ ",
        m,
        flags=re.I,
    )
    m = re.sub(
        r"(?:[İIıi]bn[uüi\-']*|\bb\.)\s*Ömer(?:\s+(?:b\.|bin|ibn|İbnu|İbni)['’]?[luü]?-?\s*(?:el-)?Hatt[aâ]b)?",
        " _OTHER_ ",
        m,
        flags=re.I,
    )
    m = re.sub(r"Eb[uû]\s+Ömer|Eb[iî]\s+Ömer|Ümmü\s+Ömer|İbn\s+Eb[iî]\s+Ömer", " _OTHER_ ", m, flags=re.I)
    return m


def has_umar_tr(txt: str) -> bool:
    if not txt or not txt.strip():
        return False
    m = mask_non_hattab_tr(txt)
    return bool(re.search(r"\bÖmer\b|\bHatt[aâ]b\b|\bF[aâ]r[uû]k\b", m))


def clean_tur_sharh(txt: str) -> str:
    # Strip appended scraped sharh / UI click markers while keeping full hadith + tahric
    parts = re.split(
        r"(?:A\.DAVUDOĞLU\s+AÇIKLAMASI\s+İÇİN\s+BURAYA\s+TIKLA|NEVEVİ\s+ŞERHİ:|Fethu['’]l-B[aâ]ri\s+Açıklaması:|Açıklama\s*:)",
        txt,
        maxsplit=1,
    )
    cleaned = parts[0].strip() if parts[0].strip() else txt.strip()
    cleaned = cleaned.replace("\xad", "").replace("\u200f", "").replace("\u200e", "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


def clean_html_text(raw_html: str) -> str:
    txt = raw_html.replace("\r\n", "\n")
    txt = re.sub(r"</p>\s*<p[^>]*>", "\n\n", txt)
    txt = re.sub(r"<br\s*/?>", "\n", txt)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt)
    txt = txt.replace("\u200f", "").replace("\u200e", "").replace("\xad", "")
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def clean_arabic_text(raw: str) -> str:
    txt = raw.replace("\r\n", "\n")
    txt = re.sub(r"</p>\s*<p[^>]*>", "\n\n", txt)
    txt = re.sub(r"<br\s*/?>", "\n", txt)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt)
    txt = txt.replace("\u200f", "").replace("\u200e", "")
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def classify_role(tur: str, ara: str, ha_ravi: str = "") -> str:
    ar_m = mask_non_hattab_ar(norm_ar(ara)) if ara else ""
    is_ravi = False
    is_mentioned = False

    if ha_ravi:
        hr = ha_ravi.lower()
        if ("ömer" in hr or "hattab" in hr) and not re.search(
            r"ibn|abdullah|sele|saib|abdilaziz|mevla|kölesi", hr
        ):
            is_ravi = True

    if ar_m:
        split_m = re.search(
            r'(?:"|«|قال\s+(?:رسول\s+الله|النبي)|ان\s+(?:رسول\s+الله|النبي)|سمعت\s+(?:رسول\s+الله|النبي)|كان\s+(?:رسول\s+الله|النبي)|نهي\s+(?:رسول\s+الله|النبي)|صلي\s+الله\s+عليه\s+وسلم\s+(?:قال|ان|انه|كان|نهي))',
            ar_m,
        )
        isnad_part = ar_m[: split_m.start()] if split_m else ar_m[:650]
        matn_part = ar_m[split_m.start() :] if split_m else ar_m

        isnad_m = None
        if re.search(
            r"(?:^|[\s،؛.:\(\[])(?:عن|سمعت|سمع|حدثنا|حدثني|اخبرنا|اخبرني|وعن)\s+(?:امير\s+المؤمنين\s+)?(?:ابي\s+حفص\s+)?(?:و|ف)?عمر(?:\s+(?:بن|ابن)\s+الخطاب)?(?=\s|$|[،؛.:\)\]])",
            isnad_part,
        ):
            is_ravi = True
            isnad_m = re.search(
                r"(?:^|[\s،؛.:\(\[])(?:عن|سمعت|سمع|حدثنا|حدثني|اخبرنا|اخبرني|وعن)\s+(?:امير\s+المؤمنين\s+)?(?:ابي\s+حفص\s+)?(?:و|ف)?عمر(?:\s+(?:بن|ابن)\s+الخطاب)?",
                isnad_part,
            )
        elif re.search(
            r"(?:^|[\s،؛.:\(\[])ان\s+عمر(?:\s+(?:بن|ابن)\s+الخطاب)?\s*(?:،\s*)?(?:قال|كتب|خطب|انه\s+قال)",
            isnad_part[:350],
        ):
            is_ravi = True
            isnad_m = re.search(
                r"(?:^|[\s،؛.:\(\[])ان\s+عمر(?:\s+(?:بن|ابن)\s+الخطاب)?",
                isnad_part[:350],
            )
        elif re.match(
            r"^\s*(?:وعن\s+)?(?:امير\s+المؤمنين\s+)?(?:ابي\s+حفص\s+)?عمر(?:\s+(?:بن|ابن)\s+الخطاب)?(?:\s+رضي\s+الله\s+عنه)?\s*(?:قال|انه|ان|عن)",
            ar_m,
        ):
            is_ravi = True
            isnad_m = re.match(
                r"^\s*(?:وعن\s+)?(?:امير\s+المؤمنين\s+)?(?:ابي\s+حفص\s+)?عمر(?:\s+(?:بن|ابن)\s+الخطاب)?",
                ar_m,
            )

        if not split_m and isnad_m:
            matn_part = ar_m[isnad_m.end() :]

        if re.search(
            r'(?:^|[\s،؛.:"\'\(\[«])(?:و|ف|ب|ل)?عمر(?:\s+(?:بن|ابن)\s+الخطاب)?(?=\s|$|[،؛.:"\'\)\]»])',
            matn_part,
        ):
            is_mentioned = True
        if re.search(r"يا\s+عمر|يا\s+ابن\s+الخطاب|يابن\s+الخطاب|الفاروق", matn_part):
            is_mentioned = True
        if is_ravi and re.search(
            r"(?:قلت|فسالت|فاتيت|فجئت|فدخلت)\s+(?:يا\s+رسول\s+الله|على\s+رسول\s+الله|رسول\s+الله|النبي)|قال\s+لي\s+(?:رسول\s+الله|النبي)|فقال\s+(?:رسول\s+الله|النبي)\s+لي",
            matn_part,
        ):
            is_mentioned = True

    if tur:
        tur_head = tur[:280]
        if re.search(
            r"(?:^|:\s*)(?:[\w\s'’\-,.()]+?(?:kanalıyla|rivayetine\s+göre|naklettiğine\s+göre)\s*:\s*)?(?:Mü['’]?minlerin\s+em[îi]ri\s+)?(?:Eb[ûu]\s+Hafs\s+)?(?:Hz\.\s*|Hazreti\s+)?Ömer(?:\s+(?:b\.|bin|ibn|ibni|ibnü|İbnu|İbni)['’]?[luü]?-?\s*Hatt[aâ]b)?(?:\s*(?:\(?r\.a\.?\)?|rad[ıi]yallahu\s+anh[a-z]*))?['’]?(?:[dt][ae]n\s+rivayet|['’]?(?:ın|in|un|ün)\s+(?:minberde\s+)?şöyle\s+dediğini|\s+şöyle\s+(?:dedi|demiştir|buyurdu|anlatıyor|yazdı)|['’]?(?:den|dan|ten|tan)\s*:|\s*:\s*«)",
            tur_head,
            re.I,
        ):
            is_ravi = True

        m_tur = mask_non_hattab_tr(tur)
        if not is_ravi and re.search(r"\bÖmer\b|\bHatt[aâ]b\b|\bF[aâ]r[uû]k\b", m_tur):
            is_mentioned = True
        if is_ravi and re.search(
            r"Ey\s+Ömer|Ya\s+Ömer|İbnü'l-Hattab|Hattab['’]ın\s+oğlu|bana\s+şöyle\s+buyurdu|Res[ûu]lullah['’]?a\s+.*?(?:dedim|sordum)",
            m_tur[80:],
            re.I,
        ):
            is_mentioned = True

    if is_ravi and is_mentioned:
        return "her-ikisi"
    if is_ravi:
        return "ravi"
    return "bahsedilen"


ARABIC_NARRATOR_MAP: dict[str, str] = {
    "ابن عمر": "Abdullah b. Ömer (r.a.)",
    "عبد الله بن عمر": "Abdullah b. Ömer (r.a.)",
    "ابي هريرة": "Ebû Hüreyre (r.a.)",
    "ابو هريرة": "Ebû Hüreyre (r.a.)",
    "عائشة": "Hz. Âişe (r.anhâ)",
    "انس": "Enes b. Mâlik (r.a.)",
    "انس بن مالك": "Enes b. Mâlik (r.a.)",
    "ابن عباس": "Abdullah b. Abbâs (r.a.)",
    "عبد الله بن عباس": "Abdullah b. Abbâs (r.a.)",
    "ابي موسي": "Ebû Mûsâ el-Eş'arî (r.a.)",
    "جابر": "Câbir b. Abdullah (r.a.)",
    "جابر بن عبد الله": "Câbir b. Abdullah (r.a.)",
    "ابي سعيد": "Ebû Saîd el-Hudrî (r.a.)",
    "ابي سعيد الخدري": "Ebû Saîd el-Hudrî (r.a.)",
    "ابن مسعود": "Abdullah b. Mes'ûd (r.a.)",
    "عبد الله": "Abdullah b. Mes'ûd (r.a.)",
    "عبد الله بن مسعود": "Abdullah b. Mes'ûd (r.a.)",
    "علي": "Hz. Ali (r.a.)",
    "ابي بكر": "Hz. Ebû Bekir (r.a.)",
    "سعد": "Sa'd b. Ebî Vakkâs (r.a.)",
    "زيد بن اسلم": "Zeyd b. Eslem",
    "نافع": "Nâfi",
    "ابيه": "Babası (Sahâbî)",
    "شقيق": "Şakîk b. Seleme",
    "ابي سلمة بن عبد الرحمن": "Ebû Seleme b. Abdurrahman",
    "عبد الله بن سرجس": "Abdullah b. Sercis (r.a.)",
    "المسور بن مخرمة": "Misver b. Mahreme (r.a.)",
    "ابراهيم": "İbrâhim en-Nehaî",
    "زياد بن حدير": "Ziyâd b. Hudeyr",
    "ابي الزبير المكي": "Ebû Zübeyr el-Mekkî",
}


def extract_narrator(tur: str, ara: str, role: str, ha_ravi: str = "") -> str:
    if ha_ravi:
        hr = ha_ravi.strip()
        if role in ("ravi", "her-ikisi"):
            return "Hz. Ömer b. Hattâb (r.a.)"
        return hr
    if role in ("ravi", "her-ikisi"):
        return "Hz. Ömer b. Hattâb (r.a.)"
    # Extract opening narrator or end of chain ("o da X'den") from Turkish text
    if tur:
        chain_m = re.findall(
            r"(?:o\s+da|ve)\s+([A-ZÇĞİÖŞÜ][A-Za-zÇĞİÖŞÜçğıöşüâîû'’\-\.\s]{2,42}?)(?:\s*\(?(?:r\.a\.?|rad[ıi]yallahu\s+anh[a-z]*)\)?)?['’]?(?:[dt][ae]n)\b",
            tur[:400],
        )
        if chain_m:
            cand = re.sub(r"\s+", " ", chain_m[-1]).strip(" ,:;")
            if 3 <= len(cand) <= 45:
                return cand
        m = re.match(
            r"^\s*([A-ZÇĞİÖŞÜ][A-Za-zÇĞİÖŞÜçğıöşüâîû'’\-\.\s]{2,48}?)(?:\s*\(?(?:r\.a\.?|r\.anh[aü]?m?[aâ]?|rad[ıi]yallahu\s+anh[a-z]*)\)?)?['’]?(?:[dt][ae]n|[dt][ae]n\s+rivayet|\s+şöyle|\s+anlatıyor|\s+demiştir|\s+dedi|\s+der\s+ki)",
            tur,
        )
        if m:
            cand = re.sub(r"\s+", " ", m.group(1)).strip(" ,:;")
            if 3 <= len(cand) <= 50 and not re.match(r"^(?:Bize|Bana|Nebi|Resulullah|Allah)", cand):
                return cand
    # Fallback: extract Sahabi from Arabic "عن ..." before قال رسول الله
    if ara:
        s = norm_ar(ara)
        matches = re.findall(r"عن\s+([^،؛:\"«]{3,35}?)(?=\s*(?:،|قال|ان\s+رسول|ان\s+النبي|سمعت|$))", s[:400])
        if matches:
            raw_ar = matches[-1].strip()
            if raw_ar in ARABIC_NARRATOR_MAP:
                return ARABIC_NARRATOR_MAP[raw_ar]
            return raw_ar
    return "Kaynak Senet"


def format_grade(grades: list[dict[str, Any]] | None, collection_slug: str) -> str:
    if grades:
        parts = []
        seen = set()
        for g in grades:
            gr = str(g.get("grade") or "").strip()
            nm = str(g.get("name") or "").strip()
            if gr and gr not in seen:
                seen.add(gr)
                parts.append(f"{gr} ({nm})" if nm else gr)
            if len(parts) >= 2:
                break
        if parts:
            return " · ".join(parts)
    if collection_slug in ("sahih-i-buhari", "sahih-i-muslim"):
        return "Sahîh"
    return ""


def make_citations(collection: str, author: str, book_name: str, hadith_num: str) -> dict[str, str]:
    bn = book_name or "Genel"
    num = str(hadith_num)
    return {
        "isnad": f'{collection}, "{bn}", Hadis No: {num}.',
        "apa": f"{author} (t.y.). {collection} ({bn}, Hadis No. {num}). Hz. Ömer Akademik Portalı.",
        "footnote": f"{collection}, {bn}, {num}.",
    }


def dedup_key(tur: str, ara: str) -> str:
    if ara:
        a = re.sub(r"\s+", "", norm_ar(ara))
        if len(a) >= 24:
            return "ar:" + a[:140]
    t = re.sub(r"\W+", "", (tur or "").lower())
    return "tr:" + t[:140]


def make_record(
    *,
    collection: str,
    collection_slug: str,
    author: str,
    book_name: str,
    hadith_num: str,
    turkish_text: str,
    arabic_text: str,
    grade: str,
    source_repo: str,
    ha_ravi: str = "",
) -> dict[str, Any]:
    role = classify_role(turkish_text, arabic_text, ha_ravi=ha_ravi)
    narrator = extract_narrator(turkish_text, arabic_text, role, ha_ravi=ha_ravi)
    safe_num = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(hadith_num)).strip("-") or "0"
    return {
        "id": f"{collection_slug}-{safe_num}",
        "collection": collection,
        "collectionSlug": collection_slug,
        "bookName": book_name or "Genel",
        "hadithNumber": str(hadith_num),
        "role": role,
        "turkishText": turkish_text,
        "arabicText": arabic_text,
        "narrator": narrator,
        "grade": grade,
        "sourceRepo": source_repo,
        "citation": make_citations(collection, author, book_name or "Genel", str(hadith_num)),
    }


def ingest_fawaz_collection(
    fawaz_key: str,
    collection_title: str,
    collection_slug: str,
    author: str,
) -> list[dict[str, Any]]:
    tur_path = RAW_DIR / "fawaz" / f"tur-{fawaz_key}.json"
    ara_path = RAW_DIR / "fawaz" / f"ara-{fawaz_key}.json"
    with open(tur_path, encoding="utf-8") as f:
        tur_data = json.load(f)
    with open(ara_path, encoding="utf-8") as f:
        ara_data = json.load(f)

    sections = tur_data.get("metadata", {}).get("sections", {})
    ara_map = {
        str(h.get("hadithnumber")): h
        for h in ara_data.get("hadiths", [])
        if str(h.get("text") or "").strip()
    }

    records: list[dict[str, Any]] = []
    seen_nums: set[str] = set()
    for h in tur_data.get("hadiths", []):
        hn = str(h.get("hadithnumber"))
        tur_raw = str(h.get("text") or "").strip()
        if not tur_raw:
            continue
        tur_clean = clean_tur_sharh(tur_raw)
        ara_entry = ara_map.get(hn)
        ara_text = clean_arabic_text(str(ara_entry.get("text") or "")) if ara_entry else ""

        # Primary gate: Arabic original if present; special handling for Malik numbering drift
        include = False
        if fawaz_key == "malik":
            # In tur-malik vs ara-malik some late chapters drift in numbering; require Turkish match
            # and only pair ara_text if ara_text ALSO passes has_umar_ar
            include = has_umar_tr(tur_clean)
            if include and ara_text and not has_umar_ar(ara_text):
                ara_text = ""
        elif ara_text:
            include = has_umar_ar(ara_text)
        else:
            include = has_umar_tr(tur_clean)

        if not include:
            continue
        if hn in seen_nums:
            continue
        seen_nums.add(hn)

        sec_id = str(h.get("reference", {}).get("book", ""))
        book_name = translate_section(sections.get(sec_id, ""))
        grades = h.get("grades") or (ara_entry.get("grades") if ara_entry else None)
        grade = format_grade(grades, collection_slug)

        records.append(
            make_record(
                collection=collection_title,
                collection_slug=collection_slug,
                author=author,
                book_name=book_name,
                hadith_num=hn,
                turkish_text=tur_clean,
                arabic_text=ara_text,
                grade=grade,
                source_repo="fawazahmed0/hadith-api",
            )
        )
    return records


def build_fawaz_arabic_lookup() -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    for key in ["bukhari", "muslim", "abudawud", "tirmidhi", "ibnmajah", "malik", "nasai"]:
        p = RAW_DIR / "fawaz" / f"ara-{key}.json"
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        by_num: dict[str, str] = {}
        for h in d.get("hadiths", []):
            txt = clean_arabic_text(str(h.get("text") or ""))
            if not txt:
                continue
            hn = str(h.get("hadithnumber"))
            by_num[hn] = txt
            an = str(h.get("arabicnumber") or "")
            if an and an not in by_num:
                by_num[an] = txt
        lookup[key] = by_num
    return lookup


def pair_hadis_akademi_arabic(kaynak: str, ara_lookup: dict[str, dict[str, str]]) -> str:
    if not kaynak:
        return ""
    patterns = [
        ("abudawud", r"Ebu\s+Davud[^(]*?\(\s*(\d+)"),
        ("ibnmajah", r"İbn[uü]?\s*Mace[^(]*?\(\s*(\d+)"),
        ("muslim", r"Müslim[^(]*?\(\s*(\d+)"),
        ("tirmidhi", r"Tirmizi[^(]*?\(\s*(\d+)"),
        ("bukhari", r"Buhari[^(]*?\(\s*(\d+)"),
    ]
    for slug, pat in patterns:
        m = re.search(pat, kaynak, re.I)
        if m:
            num = m.group(1)
            cand = ara_lookup.get(slug, {}).get(num, "")
            if cand and has_umar_ar(cand):
                return cand
    return ""


def ingest_hadis_akademi(
    ara_lookup: dict[str, dict[str, str]],
    existing_nesai: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (extra_nesai_records, kutub_i_sitte_canan_records)."""
    with open(RAW_DIR / "hadis-akademi" / "hdslr.json", encoding="utf-8") as f:
        hdslr = json.load(f)

    nesai_seen_keys = {dedup_key(r["turkishText"], r["arabicText"]) for r in existing_nesai}
    extra_nesai: list[dict[str, Any]] = []
    canan_records: list[dict[str, Any]] = []
    seen_canan_keys: set[str] = set()

    for x in hdslr:
        ravi = str(x.get("ravi") or "").strip()
        tur = clean_tur_sharh(str(x.get("hadis") or "").strip())
        if not tur:
            continue
        if not (has_umar_tr(ravi) or has_umar_tr(tur)):
            continue

        kaynak = str(x.get("kaynak") or "").strip()
        fasil = str(x.get("fasil") or "").strip()
        konu = str(x.get("konu") or "").strip()
        book_name = f"{fasil} — {konu}" if (fasil and konu) else (fasil or konu or "Genel")
        ara = pair_hadis_akademi_arabic(kaynak, ara_lookup)
        hid = str(x.get("_id") or "")

        is_nesai_only_target = str(x.get("nesai")) == "1"
        if is_nesai_only_target:
            dk = dedup_key(tur, ara)
            if dk not in nesai_seen_keys:
                nesai_seen_keys.add(dk)
                # Extract Nesai ref number if available for display
                nm = re.search(r"Nesai,\s*([^,(]+(?:\s+\d+)?)", kaynak, re.I)
                ref_num = f"HA-{hid}" if not nm else f"HA-{hid}"
                rec = make_record(
                    collection="Sünen-i Nesâî",
                    collection_slug="sunen-i-nesai",
                    author="en-Nesâî",
                    book_name=book_name,
                    hadith_num=ref_num,
                    turkish_text=tur,
                    arabic_text=ara,
                    grade=kaynak,
                    source_repo="03tekno/hadis-akademi",
                    ha_ravi=ravi,
                )
                extra_nesai.append(rec)
            continue

        dk = dedup_key(tur, "")
        if dk in seen_canan_keys:
            continue
        seen_canan_keys.add(dk)

        canan_records.append(
            make_record(
                collection="Kütüb-i Sitte Muhtasarı ve Rezîn",
                collection_slug="kutub-i-sitte-canan",
                author="İbrâhim Canan",
                book_name=book_name,
                hadith_num=hid,
                turkish_text=tur,
                arabic_text=ara,
                grade=kaynak,
                source_repo="03tekno/hadis-akademi",
                ha_ravi=ravi,
            )
        )

    return extra_nesai, canan_records


def ingest_riyazus_salihin() -> list[dict[str, Any]]:
    with open(RAW_DIR / "riyazus-salihin" / "riyazus-salihin-hadisleri.json", encoding="utf-8") as f:
        rs = json.load(f)
    # Enrich chapter/book names from hadith-json/other_books/riyad_assalihin.json
    with open(RAW_DIR / "hadith-json" / "db" / "by_book" / "other_books" / "riyad_assalihin.json", encoding="utf-8") as f:
        hj = json.load(f)

    chap_map = {c["id"]: translate_section(c.get("english") or c.get("arabic") or "") for c in hj.get("chapters", [])}
    id_to_chap = {str(h.get("idInBook")): chap_map.get(h.get("chapterId"), "Riyâzü's-Sâlihîn") for h in hj.get("hadiths", [])}

    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for h in rs:
        hid = str(h.get("hadith_id") or "")
        tur = clean_html_text(str(h.get("turkish") or ""))
        ara = clean_arabic_text(str(h.get("arabic") or ""))
        if not tur and not ara:
            continue

        # Cross-check Arabic + Turkish (catches RS#806 "وعنه قال" while avoiding Ibn Umar/Umar b. Abi Salama)
        if not (has_umar_ar(ara) or (has_umar_tr(tur) and not re.search(r"Eb[ûu]\s+Seleme|İbnü'l-Hattâb['’]ın\s+torunu", tur))):
            continue

        dk = dedup_key(tur, ara)
        if dk in seen:
            continue
        seen.add(dk)

        book_name = id_to_chap.get(hid, "Riyâzü's-Sâlihîn")
        records.append(
            make_record(
                collection="Riyâzü's-Sâlihîn",
                collection_slug="riyazus-salihin",
                author="İmam Nevevî",
                book_name=book_name,
                hadith_num=hid,
                turkish_text=tur,
                arabic_text=ara,
                grade="Riyâzü's-Sâlihîn",
                source_repo="HasanEksi/Riyazus-Salihin-Veritabani-HadisKitaplari.com",
            )
        )
    return records


def ingest_arabic_combined_book(
    *,
    collection_title: str,
    collection_slug: str,
    author: str,
    hadith_json_rel: str,
    open_hadith_csv_rel: str,
    chapter_tr_map: dict[int, str],
    include_all_chapter_id: int | None = None,
) -> list[dict[str, Any]]:
    with open(RAW_DIR / "hadith-json" / "db" / "by_book" / hadith_json_rel, encoding="utf-8") as f:
        hj = json.load(f)

    chap_lookup = {
        c["id"]: chapter_tr_map.get(c["id"], c.get("english") or c.get("arabic") or "Genel")
        for c in hj.get("chapters", [])
    }

    records: list[dict[str, Any]] = []
    seen_ar_keys: set[str] = set()

    for h in hj.get("hadiths", []):
        ara = clean_arabic_text(str(h.get("arabic") or ""))
        if not ara:
            continue
        cid = h.get("chapterId")
        if include_all_chapter_id is not None and cid == include_all_chapter_id:
            pass
        elif not has_umar_ar(ara):
            continue

        dk = dedup_key("", ara)
        if dk in seen_ar_keys:
            continue
        seen_ar_keys.add(dk)

        book_name = chap_lookup.get(cid, collection_title)
        hid = str(h.get("idInBook") or h.get("id"))
        rec = make_record(
            collection=collection_title,
            collection_slug=collection_slug,
            author=author,
            book_name=book_name,
            hadith_num=hid,
            turkish_text="",
            arabic_text=ara,
            grade="",
            source_repo="AhmedBaset/hadith-json",
        )
        # In Musnad Umar chapter, Hz. Ömer is always the Sahabi narrator unless explicitly about someone else
        if include_all_chapter_id is not None and cid == include_all_chapter_id and rec["role"] == "bahsedilen":
            # Check if Umar is narrated from in isnad
            if re.search(r"عن\s+عمر|سمع\s+عمر|حدثني\s+عمر", norm_ar(ara)[:300]):
                rec["role"] = "ravi"
                rec["narrator"] = "Hz. Ömer b. Hattâb (r.a.)"
        records.append(rec)

    # Supplement from Open-Hadith-Data CSV (deduplicated by normalized Arabic prefix)
    csv_path = RAW_DIR / "open-hadith-data" / open_hadith_csv_rel
    seen_num = {r["hadithNumber"] for r in records}
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            if len(row) < 2:
                continue
            num_raw = row[0].strip()
            ara = clean_arabic_text(row[1])
            if not ara or not has_umar_ar(ara):
                continue
            dk = dedup_key("", ara)
            if dk in seen_ar_keys:
                continue
            seen_ar_keys.add(dk)

            hnum = num_raw if num_raw not in seen_num else f"OHD-{num_raw}"
            seen_num.add(hnum)
            records.append(
                make_record(
                    collection=collection_title,
                    collection_slug=collection_slug,
                    author=author,
                    book_name=f"{collection_title} (Arapça Külliyat)",
                    hadith_num=hnum,
                    turkish_text="",
                    arabic_text=ara,
                    grade="",
                    source_repo="mhashim6/Open-Hadith-Data",
                )
            )
    return records


def main() -> None:
    OUT_COLLECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    ara_lookup = build_fawaz_arabic_lookup()

    collections_data: list[tuple[str, str, bool, list[dict[str, Any]]]] = []

    fawaz_specs = [
        ("bukhari", "Sahîh-i Buhârî", "sahih-i-buhari", "İmam Buhârî"),
        ("muslim", "Sahîh-i Müslim", "sahih-i-muslim", "İmam Müslim"),
        ("abudawud", "Sünen-i Ebû Dâvûd", "sunen-i-ebu-davud", "Ebû Dâvûd"),
        ("tirmidhi", "Câmiu't-Tirmizî", "camiut-tirmizi", "İmam Tirmizî"),
        ("ibnmajah", "Sünen-i İbn Mâce", "sunen-i-ibn-mace", "İbn Mâce"),
        ("muvatta" if False else "malik", "Muvatta", "muvatta", "İmam Mâlik"),
        ("nawawi", "Nevevî Kırk Hadis", "nevevi-kirk-hadis", "İmam Nevevî"),
    ]

    for key, title, slug, author in fawaz_specs:
        recs = ingest_fawaz_collection(key, title, slug, author)
        collections_data.append((slug, title, True, recs))

    # Nesâî = fawaz tur-nasai + hadis-akademi nesai supplementation
    nasai_base = ingest_fawaz_collection("nasai", "Sünen-i Nesâî", "sunen-i-nesai", "en-Nesâî")
    extra_nesai, canan_records = ingest_hadis_akademi(ara_lookup, nasai_base)
    nasai_combined = nasai_base + extra_nesai
    collections_data.append(("sunen-i-nesai", "Sünen-i Nesâî", True, nasai_combined))

    # Riyâzü's-Sâlihîn
    rs_records = ingest_riyazus_salihin()
    collections_data.append(("riyazus-salihin", "Riyâzü's-Sâlihîn", True, rs_records))

    # Kütüb-i Sitte Muhtasarı & Rezîn (İbrâhim Canan)
    collections_data.append(("kutub-i-sitte-canan", "Kütüb-i Sitte Muhtasarı ve Rezîn", True, canan_records))

    # Müsned-i Ahmed b. Hanbel (Arabic + chapter metadata from hadith-json + Open-Hadith-Data)
    ahmed_chapters = {
        1: "Müsned-i Ebû Bekir es-Sıddîk (r.a.)",
        2: "Müsned-i Ömer b. el-Hattâb (r.a.)",
        3: "Sakîfe Hadisi",
        4: "Müsned-i Osman b. Affân (r.a.)",
        5: "Müsned-i Ali b. Ebî Tâlib (r.a.)",
        6: "Müsned-i Talha b. Ubeydullah (r.a.)",
        7: "Müsned-i Zübeyr b. Avvâm (r.a.)",
        31: "Ebû Rimse Hadisi",
    }
    ahmed_records = ingest_arabic_combined_book(
        collection_title="Müsned-i Ahmed b. Hanbel",
        collection_slug="musned-i-ahmed",
        author="Ahmed b. Hanbel",
        hadith_json_rel="the_9_books/ahmed.json",
        open_hadith_csv_rel="Musnad_Ahmad_Ibn-Hanbal/musnad_ahmad_ibn-hanbal_ahadith.utf8.csv",
        chapter_tr_map=ahmed_chapters,
        include_all_chapter_id=2,
    )
    collections_data.append(("musned-i-ahmed", "Müsned-i Ahmed b. Hanbel", False, ahmed_records))

    # Sünen-i Dârimî
    darimi_records = ingest_arabic_combined_book(
        collection_title="Sünen-i Dârimî",
        collection_slug="sunen-i-darimi",
        author="İmam Dârimî",
        hadith_json_rel="the_9_books/darimi.json",
        open_hadith_csv_rel="Sunan_Al-Darimi/sunan_al-darimi_ahadith.utf8.csv",
        chapter_tr_map={},
        include_all_chapter_id=None,
    )
    collections_data.append(("sunen-i-darimi", "Sünen-i Dârimî", False, darimi_records))

    # Order collections: Turkish+Arabic canonical order first, then Arabic-original collections
    order = [
        "sahih-i-buhari",
        "sahih-i-muslim",
        "sunen-i-ebu-davud",
        "camiut-tirmizi",
        "sunen-i-nesai",
        "sunen-i-ibn-mace",
        "muvatta",
        "riyazus-salihin",
        "nevevi-kirk-hadis",
        "kutub-i-sitte-canan",
        "musned-i-ahmed",
        "sunen-i-darimi",
    ]
    by_slug = {slug: (title, has_tr, recs) for slug, title, has_tr, recs in collections_data}

    index_collections = []
    total_hadiths = 0
    total_ravi = 0
    total_bahsedilen = 0
    total_her_ikisi = 0

    for slug in order:
        title, has_tr, recs = by_slug[slug]
        # Ensure unique IDs within each collection
        seen_ids: dict[str, int] = {}
        for r in recs:
            base_id = r["id"]
            if base_id in seen_ids:
                seen_ids[base_id] += 1
                r["id"] = f"{base_id}-{seen_ids[base_id]}"
            else:
                seen_ids[base_id] = 1

        out_path = OUT_COLLECTIONS_DIR / f"{slug}.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(recs, f, ensure_ascii=False, indent=2)

        r_cnt = sum(1 for r in recs if r["role"] == "ravi")
        b_cnt = sum(1 for r in recs if r["role"] == "bahsedilen")
        h_cnt = sum(1 for r in recs if r["role"] == "her-ikisi")
        repos = sorted({r["sourceRepo"] for r in recs})

        total_hadiths += len(recs)
        total_ravi += r_cnt
        total_bahsedilen += b_cnt
        total_her_ikisi += h_cnt

        index_collections.append(
            {
                "slug": slug,
                "title": title,
                "hasTurkish": has_tr,
                "count": len(recs),
                "raviCount": r_cnt,
                "bahsedilenCount": b_cnt,
                "herIkisiCount": h_cnt,
                "sourceRepos": repos,
            }
        )
        print(
            f"  {slug:22s}: total={len(recs):4d} (ravi={r_cnt:4d}, bahsedilen={b_cnt:4d}, her-ikisi={h_cnt:3d}) repos={repos}"
        )

    index_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "totalHadiths": total_hadiths,
        "byRole": {
            "ravi": total_ravi,
            "bahsedilen": total_bahsedilen,
            "herIkisi": total_her_ikisi,
        },
        "collections": index_collections,
        "sourceRepos": SOURCE_REPOS_META,
    }
    with open(OUT_INDEX, "w", encoding="utf-8") as f:
        json.dump(index_payload, f, ensure_ascii=False, indent=2)

    print(
        f"\nTOTAL: {total_hadiths} hadiths across {len(index_collections)} collections "
        f"(ravi={total_ravi}, bahsedilen={total_bahsedilen}, her-ikisi={total_her_ikisi})"
    )


if __name__ == "__main__":
    main()
