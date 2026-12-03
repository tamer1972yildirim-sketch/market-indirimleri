#!/usr/bin/env python3
"""
BİM, A101, ŞOK ve Migros marketlerinin günlük indirimli ve aktüel ürünlerini
toplayarak products.json dosyasına kaydeden otomasyon betiği.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore[assignment]

# Windows konsollarında Türkçe karakterlerin sorunsuz yazdırılması için
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("market-scraper")

OUTPUT_PATH = Path(__file__).resolve().parent / "products.json"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

REQUEST_TIMEOUT = 20.0


def get_turkey_timestamp() -> str:
    """Türkiye saatine (UTC+3 / Europe/Istanbul) göre GG.AA.YYYY SS:DD döndürür."""
    tz: Any = timezone(timedelta(hours=3))
    if ZoneInfo is not None:
        try:
            tz = ZoneInfo("Europe/Istanbul")
        except Exception:
            pass
    return datetime.now(tz).strftime("%d.%m.%Y %H:%M")


def clean_whitespace(text: str | None) -> str:
    """Metindeki fazla boşlukları ve satır sonlarını temizler."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def parse_tr_price(raw: str | int | float | None) -> float | None:
    """
    Türkçe fiyat formatlarını ('1.299,90 ₺', '49,50', '165') float değere çevirir.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = round(float(raw), 2)
        return val if val > 0 else None

    s = str(raw).strip()
    if not s:
        return None

    m = re.search(r"(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)", s)
    if not m:
        return None

    num_str = m.group(1)
    if "," in num_str and "." in num_str:
        num_str = num_str.replace(".", "").replace(",", ".")
    elif "," in num_str:
        num_str = num_str.replace(",", ".")
    else:
        # "1.299" gibi binlik ayraçlı tam sayıları ayırt et
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num_str):
            num_str = num_str.replace(".", "")

    try:
        val = round(float(num_str), 2)
        return val if val > 0 else None
    except ValueError:
        return None


def make_stable_id(prefix: str, seed: str) -> str:
    """Verilen tohum metninden deterministik, benzersiz kısa ID üretir."""
    digest = hashlib.md5(seed.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}-{digest}"


def _tr_lower(text: str) -> str:
    """Türkçe büyük İ/I harflerini doğru şekilde küçük harfe çevirir."""
    return text.replace("İ", "i").replace("I", "ı").lower()


def normalize_category(raw_category: str = "", product_name: str = "") -> str:
    """
    Farklı marketlerden gelen kategori adlarını veya ürün isimlerini
    tutarlı ve sade Türkçe kategori başlıklarına dönüştürür.
    """
    cat_low = _tr_lower(raw_category)
    name_low = _tr_lower(product_name)
    combined = f"{cat_low} {name_low}"

    # Önce açık kategori eşleştirmeleri (Migros / ŞOK breadcrumb)
    category_rules: list[tuple[str, tuple[str, ...]]] = [
        ("Temizlik & Kağıt", (
            "deterjan", "temizlik", "kağıt", "kagit", "havlu", "tuvalet", "peçete",
            "pecete", "yumuşatıcı", "yumusatici", "bulaşık", "bulasik", "çamaşır",
            "camasir", "mendil", "çöp torbası", "sünger", "yüzey", "kireç",
            "asperox", "domestos", "cif", "fairy", "pril", "finish", "ariel",
            "omo", "persil", "perwoll", "bingo", "yumoş", "vernel", "porçöz",
        )),
        ("Kişisel Bakım & Kozmetik", (
            "kişisel bakım", "kisisel bakim", "kozmetik", "şampuan", "sampuan",
            "diş macunu", "diş fırçası", "deodorant", "parfüm", "losyon",
            "el kremi", "yüz kremi", "vücut kremi", "nemlendirici", "bakım kremi",
            "tıraş", "tiras", "makine", "yedek başlık", "jilet", "sabun", "duş jeli",
            "dus jeli", "maskara", "ruj", "cilt", "güneş", "saç boyası", "sağlık",
            "whey", "protein", "vitamin", "ped", "kolonya", "ağız bakım",
        )),
        ("Anne & Bebek", (
            "bebek", "bebelac", "aptamil", "mama", "bebek bezi", "emzik", "biberon",
            "anne", "pampers", "prima", "sleepy bio", "molfix",
        )),
        ("Evcil Hayvan", (
            "kedi", "köpek", "kopek", "pet", "evcil", "kedi kumu", "yaş mama", "kuru mama",
        )),
        ("Elektronik", (
            "elektronik", "televizyon", "tv", "telefon", "kulaklık", "kulaklik",
            "hoparlör", "şarj", "powerbank", "süpürge", "supurge", "ütüsü", "ütü",
            "blender", "mikser", "tost makinesi", "kahve makinesi", "airfryer",
            "fırın", "ocak", "çay makinesi", "kettle", "su ısıtıcı", "saç kurutma",
            "tablet", "bilgisayar", "klavye", "mouse", "oyun konsolu", "pil ", "led ampul",
            "akıllı saat", "klima", "vantilatör", "ısıtıcı", "ankastre", "buharlı",
        )),
        ("Giyim & Tekstil", (
            "giyim", "tekstil", "tişört", "pijama", "çorap", "corap", "mont", "kazak",
            "pantolon", "eşofman", "terlik", "ayakkabı", "nevresim", "yorgan", "yastık",
            "battaniye", "yatak", "çarşaf", "bornoz", "havlu seti", "polar", "hırka",
            "şal", "bere", "eldiven", "valiz", "çanta",
        )),
        ("Oyuncak & Kırtasiye", (
            "oyuncak", "kırtasiye", "kirtasiye", "kalem", "defter", "boya", "kitap",
            "puzzle", "lego", "peluş", "araba seti", "okul", "oyun hamuru",
        )),
        ("Ev & Yaşam", (
            "ev & yaşam", "ev yasam", "ev gereç", "züccaciye", "mutfak", "tencere",
            "tava", "bardak", "tabak", "çatal", "kaşık", "bıçak", "saklama kabı",
            "termos", "matara", "sürahi", "çaydanlık", "tepsi", "organizer",
            "hurç", "askı", "sandalye", "masa", "dolap", "raf", "halı", "kilim",
            "paspas", "bahçe", "hırdavat", "oto", "kamp", "valiz", "aydınlatma",
            "lamba", "mum", "vazo", "çerçeve",
        )),
        ("Süt & Kahvaltılık", (
            "süt", "sut", "kahvaltılık", "kahvaltilik", "peynir", "yoğurt", "yogurt",
            "tereyağı", "tereyagi", "margarin", "yumurta", "zeytin", "bal ", "reçel",
            "recel", "pekmez", "tahin", "helva", "krema", "kefir", "labne", "kaşar",
            "kaymak", "sucuk", "salam", "sosis", "pastırma", "fındık ezmesi",
        )),
        ("Et, Tavuk & Balık", (
            "et,", "et -", "et ürünleri", "kırmızı et", "tavuk", "balık", "balik",
            "kıyma", "kuşbaşı", "köfte", "piliç", "hindi", "ton balığı", "somon",
            "dana", "kuzu", "ciğer", "bonfile", "kavurma",
        )),
        ("Meyve & Sebze", (
            "meyve", "sebze", "domates", "patates", "soğan", "elma", "muz", "portakal",
            "mandalina", "limon", "salatalık", "biber", "marul", "maydanoz", "çilek",
            "avokado", "karpuz", "üzüm",
        )),
        ("İçecek", (
            "içecek", "icecek", "su ", "maden suyu", "soda", "kola", "gazoz", "meyve suyu",
            "çay", "cay", "kahve", "nescafe", "türk kahvesi", "filtre kahve", "ayran",
            "şalgam", "enerji içeceği", "soğuk çay", "limonata", "salep", "boza",
        )),
        ("Atıştırmalık & Tatlı", (
            "atıştırmalık", "atistirmalik", "çikolata", "cikolata", "bisküvi", "biskuvi",
            "gofret", "kek", "kraker", "cips", "kuruyemiş", "kuruyemis", "fındık",
            "fıstık", "badem", "ceviz", "çekirdek", "şekerleme", "sakız", "dondurma",
            "tatlı", "pasta", "puding", "lokum", "bar ", "eti ", "ülker",
        )),
        ("Temel Gıda", (
            "temel gıda", "temel gida", "gıda", "yağ", "yag", "ayçiçek", "zeytinyağı",
            "pirinç", "pirinc", "bulgur", "makarna", "un ", "şeker", "seker", "tuz",
            "salça", "salca", "bakliyat", "mercimek", "fasulye", "nohut", "konserve",
            "çorba", "corba", "sos", "ketçap", "mayonez", "sirke", "baharat", "ekmek",
            "yufka", "hamur", "maya", "dondurulmuş", "mantı", "pizza", "hazır yemek",
            "erişte", "şehriye", "yulaf", "gevrek", "mısır",
        )),
    ]

    # İlk geçişte ham kategori adına öncelik ver
    if cat_low:
        for normalized, keywords in category_rules:
            if any(k in cat_low for k in keywords):
                return normalized

    # İkinci geçişte ürün adına bak
    for normalized, keywords in category_rules:
        if any(k in combined for k in keywords):
            return normalized

    return "Aktüel Fırsatlar"


def build_product(
    *,
    product_id: str,
    market: str,
    name: str,
    category: str,
    price: float | None,
    old_price: float | None,
    image: str,
    url: str,
) -> dict[str, Any] | None:
    """Ürün kaydını doğrular ve hedef JSON şemasına uygun sözlük döndürür."""
    clean_name = clean_whitespace(name)
    if not clean_name or price is None or price <= 0:
        return None

    normalized_old: float | None = None
    if old_price is not None and old_price > price:
        normalized_old = round(float(old_price), 2)

    return {
        "id": clean_whitespace(product_id),
        "market": market,
        "name": clean_name,
        "category": clean_whitespace(category) or "Aktüel Fırsatlar",
        "price": round(float(price), 2),
        "old_price": normalized_old,
        "image": clean_whitespace(image),
        "url": clean_whitespace(url),
    }


# ---------------------------------------------------------------------------
# 1. BİM SCRAPER
# ---------------------------------------------------------------------------
def scrape_bim(client: httpx.Client) -> list[dict[str, Any]]:
    """BİM aktüel ve indirimli ürün sayfalarından ürünleri çeker."""
    base_url = "https://www.bim.com.tr"
    entry_url = f"{base_url}/Categories/100/aktuel-urunler.aspx"
    logger.info("[BİM] Aktüel sayfaları taranıyor...")

    resp = client.get(entry_url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")

    # Benzersiz Bim_AktuelTarihKey sekmelerini topla
    tab_urls: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for a in soup.select("a[href*='Bim_AktuelTarihKey']"):
        href = a.get("href", "").strip()
        m = re.search(r"Bim_AktuelTarihKey=(\d+)", href, re.IGNORECASE)
        if not m:
            continue
        key = m.group(1)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        label = clean_whitespace(a.get_text(" ", strip=True))
        full_url = urljoin(base_url, href)
        tab_urls.append((label, full_url))

    # Aylık / haftalık indirim aralığı içeren sekmeleri öne al, toplam en fazla 7 sekme tara
    range_tabs = [t for t in tab_urls if "-" in t[0]]
    other_tabs = [t for t in tab_urls if "-" not in t[0]]
    selected_tabs = (range_tabs + other_tabs)[:7]

    if not selected_tabs:
        selected_tabs = [("Aktüel", entry_url)]

    products: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for label, tab_url in selected_tabs:
        try:
            r = client.get(tab_url)
            r.raise_for_status()
        except Exception as exc:
            logger.warning("[BİM] Sekme alınamadı (%s): %s", label, exc)
            continue

        page_soup = BeautifulSoup(r.text, "lxml")
        for card in page_soup.select(".product"):
            title_el = card.select_one(".title")
            if not title_el:
                continue

            sub_el = card.select_one(".subTitle")
            gram_el = card.select_one(".gramajadet")

            title = clean_whitespace(title_el.get_text(" ", strip=True))
            subtitle = clean_whitespace(sub_el.get_text(" ", strip=True)) if sub_el else ""
            gram = clean_whitespace(gram_el.get_text(" ", strip=True)).lstrip("•·- ") if gram_el else ""

            parts: list[str] = []
            if subtitle and subtitle.lower() not in title.lower():
                parts.append(subtitle)
            parts.append(title)
            if gram and gram.lower() not in title.lower():
                parts.append(f"({gram})")
            full_name = " ".join(parts)

            # Eski fiyat (üstü çizili)
            old_price: float | None = None
            old_el = card.select_one(".strikethrough .quantify")
            if old_el:
                old_price = parse_tr_price(old_el.get_text(" ", strip=True))

            # Güncel fiyat (a.gButton içinden)
            price: float | None = None
            price_btn = card.select_one("a.gButton")
            if price_btn:
                int_el = price_btn.select_one(".quantify")
                dec_el = price_btn.select_one(".kusurArea .number") or price_btn.select_one(".number")
                if int_el:
                    int_part = clean_whitespace(int_el.get_text(" ", strip=True)).rstrip(",")
                    dec_part = clean_whitespace(dec_el.get_text(" ", strip=True)) if dec_el else "00"
                    price = parse_tr_price(f"{int_part},{dec_part}")
                if price is None:
                    price = parse_tr_price(price_btn.get_text(" ", strip=True))
            else:
                # Bazı kartlarda a.gButton dışında fiyat olabilir
                q_el = card.select_one(".priceArea .quantify")
                if q_el and not q_el.find_parent(class_="strikethrough"):
                    price = parse_tr_price(q_el.get_text(" ", strip=True))

            # Görsel URL (BİM sayfa altındaki ürünlerde lazy-load için xsrc kullanır)
            img_url = ""
            img_el = card.select_one(".imageArea img") or card.select_one("img")
            if img_el:
                raw_src = (
                    img_el.get("src")
                    or img_el.get("xsrc")
                    or img_el.get("data-src")
                    or img_el.get("data-original")
                    or ""
                )
                if raw_src and not raw_src.startswith("data:"):
                    img_url = urljoin(base_url, raw_src.strip())

            # Ürün URL
            link_el = price_btn if (price_btn and price_btn.get("href")) else card.select_one("a[href*='aktuel']")
            prod_url = urljoin(base_url, link_el["href"].strip()) if (link_el and link_el.get("href")) else tab_url

            # Benzersiz ID
            share_el = card.select_one("[data-id]")
            if share_el and share_el.get("data-id"):
                pid = f"bim-{share_el['data-id'].strip()}"
            else:
                pid = make_stable_id("bim", f"{full_name}|{prod_url}")

            if pid in seen_ids:
                continue

            item = build_product(
                product_id=pid,
                market="BİM",
                name=full_name,
                category=normalize_category("", full_name),
                price=price,
                old_price=old_price,
                image=img_url,
                url=prod_url,
            )
            if item:
                seen_ids.add(pid)
                products.append(item)

        time.sleep(0.25)

    logger.info("[BİM] %d ürün çekildi (%d sekme).", len(products), len(selected_tabs))
    return products


# ---------------------------------------------------------------------------
# 2. ŞOK SCRAPER
# ---------------------------------------------------------------------------
def _extract_balanced_json_object(text: str, marker: str) -> dict[str, Any] | None:
    """Next.js RSC metni içinden belirtilen anahtarın JSON nesnesini güvenle çıkarır."""
    idx = text.find(marker)
    if idx == -1:
        return None
    start = text.find("{", idx)
    if start == -1:
        return None

    depth = 0
    in_str = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : i + 1])
                    except json.JSONDecodeError:
                        return None
    return None


def _parse_sok_rsc_products(html_text: str) -> list[dict[str, Any]]:
    """ŞOK Next.js RSC payload içinden yapılandırılmış ürün verilerini ayrıştırır."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html_text)
    if not chunks:
        return []

    decoded_parts: list[str] = []
    for chunk in chunks:
        try:
            decoded_parts.append(json.loads(f'"{chunk}"'))
        except Exception:
            continue
    decoded = "".join(decoded_parts)

    search_obj = _extract_balanced_json_object(decoded, '"initialSearchResult":')
    if not search_obj or not isinstance(search_obj.get("results"), list):
        return []

    parsed: list[dict[str, Any]] = []
    for entry in search_obj["results"]:
        if not isinstance(entry, dict):
            continue
        prod = entry.get("product") or {}
        prices = entry.get("prices") or {}
        sku = entry.get("sku") or {}

        raw_id = prod.get("id") or entry.get("id")
        name = prod.get("name") or ""
        if not raw_id or not name:
            continue

        disc_price = (prices.get("discounted") or {}).get("value")
        orig_price = (prices.get("original") or {}).get("value")
        price = parse_tr_price(disc_price) or parse_tr_price(orig_price)
        old_price = parse_tr_price(orig_price)

        # Breadcrumb'dan kategori çıkar (ilk eleman genelde "Market")
        raw_cat = ""
        breadcrumbs = sku.get("breadCrumbs") or []
        if isinstance(breadcrumbs, list) and breadcrumbs:
            labels = [b.get("label", "") for b in breadcrumbs if isinstance(b, dict) and b.get("label")]
            non_root = [lbl for lbl in labels if lbl.lower() != "market"]
            raw_cat = non_root[0] if non_root else labels[-1]

        # Görsel URL
        img_url = ""
        images = prod.get("images") or []
        if isinstance(images, list) and images and isinstance(images[0], dict):
            host = (images[0].get("host") or "").rstrip("/")
            path = (images[0].get("path") or "").lstrip("/")
            if host and path:
                img_url = f"{host}/cdn-cgi/image/width=400,height=400,fit=pad,quality=80,format=webp/{path}"

        prod_path = (prod.get("path") or "").lstrip("/")
        prod_url = f"https://www.sokmarket.com.tr/{prod_path}" if prod_path else "https://www.sokmarket.com.tr/indirimli-urunler-cms-pl1"

        item = build_product(
            product_id=f"sok-{raw_id}",
            market="ŞOK",
            name=name,
            category=normalize_category(raw_cat, name),
            price=price,
            old_price=old_price,
            image=img_url,
            url=prod_url,
        )
        if item:
            parsed.append(item)

    return parsed


def _parse_sok_html_fallback(html_text: str) -> list[dict[str, Any]]:
    """RSC yapısı değişirse ŞOK HTML kartlarından yedek ayrıştırma yapar."""
    soup = BeautifulSoup(html_text, "lxml")
    parsed: list[dict[str, Any]] = []
    for a in soup.select("a[href*='-p-']"):
        href = a.get("href", "").strip()
        texts = [clean_whitespace(t) for t in a.stripped_strings if clean_whitespace(t)]
        if len(texts) < 2:
            continue

        name = texts[0]
        found_prices: list[float] = []
        for t in texts[1:]:
            if re.search(r"\d", t):
                p = parse_tr_price(t)
                if p is not None:
                    found_prices.append(p)

        if not found_prices:
            continue

        if len(found_prices) >= 2:
            old_price, price = max(found_prices[0], found_prices[1]), min(found_prices[0], found_prices[1])
        else:
            old_price, price = None, found_prices[0]

        img_el = a.select_one("img")
        img_url = img_el.get("src", "").strip() if img_el else ""
        full_url = urljoin("https://www.sokmarket.com.tr", href)
        m = re.search(r"-p-(\d+)", href)
        pid = f"sok-{m.group(1)}" if m else make_stable_id("sok", full_url)

        item = build_product(
            product_id=pid,
            market="ŞOK",
            name=name,
            category=normalize_category("", name),
            price=price,
            old_price=old_price,
            image=img_url,
            url=full_url,
        )
        if item:
            parsed.append(item)

    return parsed


def _slugify_tr(text: str) -> str:
    """URL oluşturmak için Türkçe metni güvenli slug formatına çevirir."""
    tr_map = str.maketrans("çğıöşüÇĞİIÖŞÜ", "cgiosuCGIIOSU")
    s = _tr_lower(text).translate(tr_map)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "urun"


def deduplicate_products(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Ürün listesini hem benzersiz ID'ye hem de (market, normalize edilmiş ürün adı)
    anahtarına göre tekilleştirir. Aynı ürün tekrar gelirse indirimli (old_price dolu)
    veya daha düşük fiyatlı kaydı korur.
    """
    result: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    seen_names: dict[str, int] = {}

    for item in items:
        pid = item.get("id", "")
        market = item.get("market", "")
        norm_name = re.sub(r"\s+", " ", _tr_lower(item.get("name", ""))).strip()
        if not pid or not norm_name:
            continue

        name_key = f"{market}|{norm_name}"
        existing_idx = seen_ids.get(pid)
        if existing_idx is None:
            existing_idx = seen_names.get(name_key)

        if existing_idx is not None:
            existing = result[existing_idx]
            new_has_disc = bool(item.get("old_price")) and not bool(existing.get("old_price"))
            new_cheaper = item.get("price", 0) < existing.get("price", 0)
            new_has_img = bool(item.get("image")) and not bool(existing.get("image"))
            if new_has_disc or new_cheaper or new_has_img:
                result[existing_idx] = item
                seen_ids[pid] = existing_idx
                seen_names[name_key] = existing_idx
            continue

        idx = len(result)
        result.append(item)
        seen_ids[pid] = idx
        seen_names[name_key] = idx

    return result


def scrape_sok(client: httpx.Client) -> list[dict[str, Any]]:
    """
    ŞOK Market haftanın fırsatları, 25 TL / 50 TL üzeri kasa arkası indirimleri
    ve aktif kampanya listelerinden güncel ürünleri çeker.
    """
    logger.info("[ŞOK] İndirimli ürünler ve kampanya listeleri taranıyor...")
    base_domain = "https://www.sokmarket.com.tr"

    # Sabit ana koleksiyonlar (sayfa sınırları artırıldı)
    seed_collections: list[tuple[str, int]] = [
        (f"{base_domain}/indirimli-urunler-cms-pl1", 14),
        (f"{base_domain}/25-tl-ve-uzeri-indirimli-urunler", 3),
        (f"{base_domain}/50-tl-ve-uzeri-indirimli-urunler-pgrp-11d42a6b-df28-4fe6-b1a3-7ad6b8d7f9a0", 3),
        (f"{base_domain}/win-kazandiran-urunler-pgrp-f353cf31-f728-425e-a453-5774219a76b8", 3),
        (f"{base_domain}/gecen-senenin-aralik-fiyatlari-cms-pcr1623", 3),
        (f"{base_domain}/bunlari-kacirmayin-cms-mps53", 2),
        (f"{base_domain}/ekstra-bunlari-kacirmayin-cms-mps51", 2),
    ]

    seen_urls: set[str] = {u for u, _ in seed_collections}

    # Ana sayfa ve /kampanyalar üzerinden dinamik 25 TL / 50 TL ve diğer kampanya listelerini keşfet
    promo_keywords = (
        "25-tl", "50-tl", "uzeri", "indirim", "firsat", "kazandiran",
        "kacirmayin", "1-alana", "kampanya", "fiyatlari",
    )
    discovered: list[tuple[str, int]] = []
    for discovery_path in ("/", "/kampanyalar"):
        try:
            d_resp = client.get(f"{base_domain}{discovery_path}")
            if d_resp.status_code != 200:
                continue
            slugs = set(re.findall(r"[a-z0-9-]+-(?:pgrp|cms)-[a-z0-9-]+", d_resp.text))
            soup_d = BeautifulSoup(d_resp.text, "lxml")
            for a in soup_d.select("a[href]"):
                href = a["href"].strip().lstrip("/")
                if "-pgrp-" in href or "-cms-" in href:
                    slugs.add(href.split("?")[0])

            for slug in sorted(slugs):
                if any(k in slug for k in promo_keywords):
                    full_u = f"{base_domain}/{slug.lstrip('/')}"
                    if full_u not in seen_urls:
                        seen_urls.add(full_u)
                        discovered.append((full_u, 2))
        except Exception as exc:
            logger.warning("[ŞOK] Kampanya keşfi uyarısı (%s): %s", discovery_path, exc)

    all_collections = seed_collections + discovered[:8]
    raw_products: list[dict[str, Any]] = []

    for base_url, max_pages in all_collections:
        seen_in_collection: set[str] = set()
        for page in range(1, max_pages + 1):
            url = f"{base_url}?page={page}"
            try:
                resp = client.get(url)
                if resp.status_code != 200:
                    if page > 1 or "25-tl-ve-uzeri-indirimli-urunler" not in base_url:
                        logger.debug("[ŞOK] HTTP %d (%s)", resp.status_code, url)
                    break
            except Exception as exc:
                logger.warning("[ŞOK] Sayfa alınamadı (%s): %s", url, exc)
                break

            page_items = _parse_sok_rsc_products(resp.text)
            if not page_items:
                page_items = _parse_sok_html_fallback(resp.text)

            if not page_items:
                break

            new_on_page = 0
            for item in page_items:
                if item["id"] not in seen_in_collection:
                    seen_in_collection.add(item["id"])
                    raw_products.append(item)
                    new_on_page += 1

            if new_on_page == 0:
                break

            time.sleep(0.18)

    products = deduplicate_products(raw_products)
    logger.info("[ŞOK] %d tekil ürün çekildi (%d koleksiyon tarandı).", len(products), len(all_collections))
    return products


# ---------------------------------------------------------------------------
# 3. MİGROS SCRAPER
# ---------------------------------------------------------------------------
def _has_migros_good_price_badge(raw: dict[str, Any]) -> bool:
    """Üründe Migros 'İyi Fiyat' veya kampanya rozeti olup olmadığını kontrol eder."""
    for badge in raw.get("badges") or []:
        if not isinstance(badge, dict):
            continue
        b_name = str(badge.get("name") or "").upper()
        b_val = _tr_lower(str(badge.get("value") or ""))
        if (
            b_name in ("GREAT_PRICE", "GOOD_PRICE", "MIGROSKOP", "PRICE_PROMOTED")
            or "iyi fiyat" in b_val
            or "migroskop" in b_val
        ):
            return True
    return bool(raw.get("crmDiscountTags"))


def _extract_migros_basket_price(raw: dict[str, Any], regular_price: float | None) -> float | None:
    """
    '50 TL Sepette 275 TL' gibi sepet kampanyası etiketlerinden indirimli fiyatı çıkarır.
    """
    if regular_price is None or regular_price <= 0:
        return None
    for tag_obj in raw.get("crmDiscountTags") or []:
        if not isinstance(tag_obj, dict):
            continue
        tag_text = str(tag_obj.get("tag") or "")
        m = re.search(r"sepette\s+(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?)\s*tl", _tr_lower(tag_text))
        if m:
            cand = parse_tr_price(m.group(1))
            if cand is not None and 0 < cand < regular_price:
                return cand
    return None


def scrape_migros(client: httpx.Client) -> list[dict[str, Any]]:
    """
    Migros Sanal Market standart indirimli ürünler, İyi Fiyat etiketli ürünler,
    Sıvı Yağ / Zeytinyağı kampanyaları ve Migroskop listelerinden 1500'e kadar
    tekil ürünü çeker.
    """
    logger.info("[Migros] İndirimli ürünler, İyi Fiyat ve Sıvı Yağ / Zeytinyağı kampanyaları çekiliyor...")
    migros_headers = {
        **DEFAULT_HEADERS,
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.migros.com.tr/",
        "X-PWA": "true",
    }

    # (ekran yolu, sayfa sınırı, yalnızca indirim / İyi Fiyat / kampanya rozeti filtresi)
    # Öncelikli kategoriler (Sıvı Yağ / Zeytinyağı ve İyi Fiyat) en başta taranır.
    screens: list[tuple[str, int, bool]] = [
        ("sivi-yag-c-76", 5, True),
        ("products?q=zeytinya%C4%9F%C4%B1", 4, True),
        ("products?q=s%C4%B1v%C4%B1%20ya%C4%9F", 3, True),
        ("products?q=iyi%20fiyat", 3, True),
        ("products?q=migros&sirala=onerilenler", 15, True),
        ("tum-indirimli-urunler-dt-0", 32, False),
        ("migroskop-urunleri-dt-3", 12, False),
        ("money-indirimli-market-urunleri-dt-5", 8, False),
        ("stoklari-bitiriyoruz-dt-4", 4, False),
        ("coklu-indirim-kampanyalari-ve-hediyeli-urunler-dt-1", 3, False),
    ]

    raw_products: list[dict[str, Any]] = []
    seen_unique_ids: set[str] = set()
    max_migros_products = 1500

    for slug, max_pages, filter_badge_or_disc in screens:
        for page in range(1, max_pages + 1):
            sep = "&" if "?" in slug else "?"
            url = f"https://www.migros.com.tr/rest/search/screens/{slug}{sep}sayfa={page}"
            try:
                resp = client.get(url, headers=migros_headers)
                if resp.status_code != 200:
                    logger.warning("[Migros] HTTP %d (%s sayfa=%d)", resp.status_code, slug, page)
                    break
                payload = resp.json()
            except Exception as exc:
                logger.warning("[Migros] API isteği başarısız (%s sayfa=%d): %s", slug, page, exc)
                break

            items = (
                payload.get("data", {})
                .get("searchInfo", {})
                .get("storeProductInfos", [])
            )
            if not items:
                break

            for raw in items:
                raw_id = raw.get("id")
                name = raw.get("name") or ""
                if not raw_id or not name:
                    continue

                # Migros fiyatları kuruş cinsindendir (ör. 49995 -> 499.95 TL)
                shown_raw = raw.get("shownPrice")
                regular_raw = raw.get("regularPrice")
                price = round(float(shown_raw) / 100.0, 2) if isinstance(shown_raw, (int, float)) and shown_raw > 0 else None
                old_price = round(float(regular_raw) / 100.0, 2) if isinstance(regular_raw, (int, float)) and regular_raw > 0 else None

                # Sepette özel indirim etiketi varsa (ör. '50 TL Sepette 275 TL') kampanya fiyatını uygula
                if price is not None and (old_price is None or old_price <= price):
                    basket_price = _extract_migros_basket_price(raw, regular_price=old_price or price)
                    if basket_price is not None:
                        old_price = old_price or price
                        price = basket_price

                if filter_badge_or_disc:
                    has_direct_disc = old_price is not None and price is not None and old_price > price
                    if not (has_direct_disc or _has_migros_good_price_badge(raw)):
                        continue

                # Kategori bilgisi
                ascendants = raw.get("categoryAscendants") or []
                raw_cat = ""
                if isinstance(ascendants, list) and ascendants:
                    raw_cat = ascendants[-1].get("name", "")
                if not raw_cat and isinstance(raw.get("category"), dict):
                    raw_cat = raw["category"].get("name", "")

                # Görsel
                img_url = ""
                images = raw.get("images") or []
                if isinstance(images, list) and images and isinstance(images[0], dict):
                    urls = images[0].get("urls") or {}
                    img_url = urls.get("PRODUCT_DETAIL") or urls.get("PRODUCT_LIST") or ""

                pretty_name = (raw.get("prettyName") or "").lstrip("/")
                prod_url = (
                    f"https://www.migros.com.tr/{pretty_name}"
                    if pretty_name
                    else "https://www.migros.com.tr/tum-indirimli-urunler-dt-0"
                )

                pid = f"migros-{raw_id}"
                item = build_product(
                    product_id=pid,
                    market="Migros",
                    name=name,
                    category=normalize_category(raw_cat, name),
                    price=price,
                    old_price=old_price,
                    image=img_url,
                    url=prod_url,
                )
                if item:
                    raw_products.append(item)
                    seen_unique_ids.add(pid)

            time.sleep(0.12)
            if len(seen_unique_ids) >= max_migros_products:
                break
        if len(seen_unique_ids) >= max_migros_products:
            break

    products = deduplicate_products(raw_products)[:max_migros_products]
    logger.info("[Migros] %d tekil ürün çekildi.", len(products))
    return products


# ---------------------------------------------------------------------------
# 4. A101 SCRAPER (Kamuya Açık Resmi Fiyat Karşılaştırma & Katalog Kaynağı)
# ---------------------------------------------------------------------------
def _is_bot_challenge(resp: httpx.Response) -> bool:
    """Yanıtın Cloudflare veya benzeri bir bot doğrulama sayfası olup olmadığını kontrol eder."""
    if resp.status_code in (403, 429, 503):
        return True
    cf_mitigated = resp.headers.get("cf-mitigated", "").lower()
    if "challenge" in cf_mitigated:
        return True
    head = resp.text[:1500].lower()
    return any(
        marker in head
        for marker in ("just a moment", "cf-browser-verification", "challenge-platform", "turnstile")
    )


def _fetch_a101_from_marketfiyati(client: httpx.Client) -> list[dict[str, Any]]:
    """
    T.C. Sanayi ve Teknoloji Bakanlığı & TÜBİTAK BİLGEM koordinesindeki kamuya açık
    resmi fiyat karşılaştırma platformundan (marketfiyati.org.tr) güncel A101
    mağaza ürün ve fiyatlarını standart HTTP istekleriyle çeker.
    """
    api_base = "https://api.marketfiyati.org.tr"
    mf_headers = {
        **DEFAULT_HEADERS,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": "https://marketfiyati.org.tr",
        "Referer": "https://marketfiyati.org.tr/",
    }

    # Merkez lokasyonlar (Kadıköy / Çankaya yedekli) üzerinden aktif A101 şubelerini bul
    locations = [
        (40.9906, 29.0292, 8),
        (39.9208, 32.8541, 8),
    ]

    a101_depots: list[str] = []
    chosen_lat, chosen_lon, chosen_dist = locations[0]

    for lat, lon, dist in locations:
        try:
            r_near = client.post(
                f"{api_base}/api/v2/nearest",
                headers=mf_headers,
                json={"latitude": lat, "longitude": lon, "distance": dist},
            )
            if r_near.status_code != 200:
                continue
            stores = r_near.json()
            if isinstance(stores, list):
                found = [
                    str(s["id"])
                    for s in stores
                    if isinstance(s, dict) and s.get("marketName") == "a101" and s.get("id")
                ]
                if found:
                    a101_depots = found[:8]
                    chosen_lat, chosen_lon, chosen_dist = lat, lon, dist
                    break
        except Exception as exc:
            logger.warning("[A101] MarketFiyatı şube sorgusu uyarısı: %s", exc)

    if not a101_depots:
        logger.warning("[A101] MarketFiyatı üzerinde aktif A101 şubesi bulunamadı.")
        return []

    # A101 özel markaları ve temel market kategorilerini kapsayan sorgu kelimeleri
    search_terms = [
        "birşah", "tarabya", "ahir", "çokça", "çerezya", "zeo", "ovadan", "nimet",
        "süt", "peynir", "yoğurt", "tereyağı", "zeytin", "ayçiçek yağı",
        "çay", "kahve", "makarna", "çikolata", "bisküvi", "tavuk",
        "deterjan", "kağıt havlu", "tuvalet kağıdı", "şampuan",
    ]

    collected: list[dict[str, Any]] = []

    for term in search_terms:
        try:
            resp = client.post(
                f"{api_base}/api/v2/search",
                headers=mf_headers,
                json={
                    "keywords": term,
                    "pages": 0,
                    "size": 36,
                    "latitude": chosen_lat,
                    "longitude": chosen_lon,
                    "distance": chosen_dist,
                    "depots": a101_depots,
                },
            )
            if resp.status_code != 200:
                continue
            payload = resp.json()
        except Exception as exc:
            logger.warning("[A101] MarketFiyatı arama hatası (%s): %s", term, exc)
            continue

        for raw in payload.get("content") or []:
            if not isinstance(raw, dict):
                continue
            raw_id = str(raw.get("id") or "").strip()
            title = clean_whitespace(raw.get("title"))
            if not raw_id or not title:
                continue

            depot_list = raw.get("productDepotInfoList") or []
            a101_offers = [
                d for d in depot_list
                if isinstance(d, dict) and d.get("marketAdi") == "a101" and d.get("price")
            ]
            if not a101_offers:
                continue

            best_offer = min(a101_offers, key=lambda d: float(d["price"]))
            price = parse_tr_price(best_offer.get("price"))
            if price is None:
                continue

            old_price: float | None = None
            disc_ratio = best_offer.get("discountRatio")
            if best_offer.get("discount") and isinstance(disc_ratio, (int, float)) and 0 < disc_ratio < 95:
                old_price = round(price / (1.0 - float(disc_ratio) / 100.0), 2)

            raw_cat = str(raw.get("menu_category") or raw.get("main_category") or "")
            img_url = str(raw.get("imageUrl") or "").strip()
            slug = _slugify_tr(title)
            prod_url = f"https://marketfiyati.org.tr/detay/{raw_id}/{slug}"

            item = build_product(
                product_id=f"a101-mf-{raw_id}",
                market="A101",
                name=title,
                category=normalize_category(raw_cat, title),
                price=price,
                old_price=old_price,
                image=img_url,
                url=prod_url,
            )
            if item:
                collected.append(item)

        time.sleep(0.12)

    return deduplicate_products(collected)


def _fetch_a101_html_catalog_fallback(client: httpx.Client) -> list[dict[str, Any]]:
    """
    Yedek olarak kamuya açık aktüel katalog sayfasından (aktuel-urunler.com)
    BeautifulSoup ile tablo/liste biçimindeki A101 aktüel ürün satırlarını ayrıştırır.
    """
    catalog_index = "https://aktuel-urunler.com/a101-aktuel-urunler/"
    try:
        resp = client.get(catalog_index)
        if resp.status_code != 200 or _is_bot_challenge(resp):
            return []
    except Exception as exc:
        logger.warning("[A101] Yedek katalog kaynağına erişilemedi: %s", exc)
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    post_urls: list[str] = []
    for a in soup.select("h2 a[href], h3 a[href], article a[href]"):
        href = a.get("href", "").strip()
        if "a101-" in href.lower() and href not in post_urls and href != catalog_index:
            post_urls.append(href)

    items: list[dict[str, Any]] = []
    line_re = re.compile(r"^(.{4,90}?)\s*[:\-–]\s*(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?)\s*(?:TL|₺)$", re.IGNORECASE)

    for post_url in post_urls[:2]:
        try:
            pr = client.get(post_url)
            if pr.status_code != 200 or _is_bot_challenge(pr):
                continue
            psoup = BeautifulSoup(pr.text, "lxml")
            og_img_el = psoup.select_one("meta[property='og:image']")
            fallback_img = og_img_el.get("content", "").strip() if og_img_el else ""

            for li in psoup.select("article li, .entry-content li, table tr"):
                txt = clean_whitespace(li.get_text(" ", strip=True))
                m = line_re.match(txt)
                if not m:
                    continue
                name, price_str = m.group(1), m.group(2)
                price = parse_tr_price(price_str)
                item = build_product(
                    product_id=make_stable_id("a101-cat", f"{name}|{post_url}"),
                    market="A101",
                    name=name,
                    category=normalize_category("", name),
                    price=price,
                    old_price=None,
                    image=fallback_img,
                    url=post_url,
                )
                if item:
                    items.append(item)
        except Exception:
            continue

    return deduplicate_products(items)


def scrape_a101(client: httpx.Client) -> list[dict[str, Any]]:
    """
    Bot korumalı a101.com.tr yerine kamuya açık, bot korumasız resmi fiyat karşılaştırma
    ve katalog kaynaklarından (marketfiyati.org.tr + BeautifulSoup katalog yedeği)
    güncel A101 ürünlerini çeker. Kaynak erişilemezse hata logu yazıp boş liste döndürür.
    """
    logger.info("[A101] Kamuya açık fiyat karşılaştırma kaynağından A101 ürünleri çekiliyor...")
    try:
        products = _fetch_a101_from_marketfiyati(client)
        if not products:
            logger.info("[A101] Yedek aktüel katalog kaynağı kontrol ediliyor...")
            products = _fetch_a101_html_catalog_fallback(client)
    except Exception as exc:
        logger.error("[A101] Alternatif kaynaktan veri çekilirken hata oluştu: %s", exc)
        return []

    if not products:
        logger.error("[A101] Kamuya açık kaynaklardan A101 ürünü alınamadı; diğer marketlerle devam ediliyor.")
        return []

    logger.info("[A101] %d tekil ürün çekildi.", len(products))
    return products


# ---------------------------------------------------------------------------
# 5. TARIM KREDİ KOOPERATİF MARKET SCRAPER
# ---------------------------------------------------------------------------
def _parse_tarim_kredi_page(html_text: str, base_url: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Tarım Kredi kampanya sayfasından ürün kartlarını ve alt kampanya linklerini ayrıştırır."""
    soup = BeautifulSoup(html_text, "lxml")

    sub_campaigns: list[str] = []
    seen_sub: set[str] = set()
    for a in soup.select("a[href*='haftalik-kampanyalar/']"):
        href = urljoin(base_url, a.get("href", "").strip())
        if href not in seen_sub:
            seen_sub.add(href)
            sub_campaigns.append(href)

    parsed: list[dict[str, Any]] = []
    for card in soup.find_all("a", href=True):
        href = card.get("href", "").strip()
        if "/urun/" not in href:
            continue

        title_el = card.select_one(".product-title")
        name = clean_whitespace(title_el.get_text(" ", strip=True)) if title_el else clean_whitespace(card.get("title"))
        if not name:
            continue

        # Fiyat (ör. <div>56,<span>90</span><div>TL</div></div> -> "56,90 TL")
        price: float | None = None
        price_el = card.select_one(".ss_urun52") or card.select_one(".ss_urun5")
        if price_el:
            raw_price = re.sub(r"\s*,\s*", ",", price_el.get_text(" ", strip=True))
            price = parse_tr_price(raw_price)

        # Varsa eski (üstü çizili) fiyat
        old_price: float | None = None
        old_el = card.select_one("del, s, [class*='old'], [class*='eski'], [class*='strike']")
        if old_el:
            raw_old = re.sub(r"\s*,\s*", ",", old_el.get_text(" ", strip=True))
            old_price = parse_tr_price(raw_old)

        # Görsel URL
        img_url = ""
        img_el = card.select_one(".product-image img") or card.select_one("img")
        if img_el:
            raw_src = img_el.get("src") or img_el.get("data-src") or ""
            if raw_src and not raw_src.startswith("data:"):
                img_url = urljoin(base_url, raw_src.strip())

        prod_url = urljoin(base_url, href)
        slug_match = re.search(r"/urun/([^/?#]+)", prod_url)
        pid = f"tk-{slug_match.group(1)}" if slug_match else make_stable_id("tk", f"{name}|{prod_url}")

        item = build_product(
            product_id=pid,
            market="Tarım Kredi",
            name=name,
            category=normalize_category("", name),
            price=price,
            old_price=old_price,
            image=img_url,
            url=prod_url,
        )
        if item:
            parsed.append(item)

    return parsed, sub_campaigns


def fetch_tarim_kredi(client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """
    Tarım Kredi Kooperatif Market (tkkoop.com.tr) haftalık kampanyalar
    sayfasından güncel kampanyalı ve indirimli ürünleri çeker.
    """
    base_url = "https://www.tkkoop.com.tr"
    entry_url = f"{base_url}/haftalik-kampanyalar"
    logger.info("[Tarım Kredi] Haftalık kampanyalar taranıyor...")

    own_client = client is None
    http = client or httpx.Client(
        headers=DEFAULT_HEADERS,
        follow_redirects=True,
        timeout=REQUEST_TIMEOUT,
    )

    products: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    try:
        try:
            resp = http.get(entry_url)
        except Exception as exc:
            logger.error("[Tarım Kredi] Siteye erişilemedi (%s): %s", entry_url, exc)
            return []

        if _is_bot_challenge(resp):
            logger.warning(
                "[Tarım Kredi] Bot koruması / erişim kısıtlaması tespit edildi (HTTP %d, %s).",
                resp.status_code,
                entry_url,
            )
            return []

        if resp.status_code != 200:
            logger.warning("[Tarım Kredi] Beklenmeyen HTTP %d yanıtı (%s).", resp.status_code, entry_url)
            return []

        entry_items, sub_campaigns = _parse_tarim_kredi_page(resp.text, base_url)
        for item in entry_items:
            if item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                products.append(item)

        # Varsa diğer alt kampanya sayfalarını da tara (en fazla 3 ek sayfa)
        for sub_url in sub_campaigns[:3]:
            if sub_url.rstrip("/") == entry_url.rstrip("/"):
                continue
            try:
                sub_resp = http.get(sub_url)
                if sub_resp.status_code != 200 or _is_bot_challenge(sub_resp):
                    continue
                sub_items, _ = _parse_tarim_kredi_page(sub_resp.text, base_url)
                for item in sub_items:
                    if item["id"] not in seen_ids:
                        seen_ids.add(item["id"])
                        products.append(item)
                time.sleep(0.2)
            except Exception as exc:
                logger.warning("[Tarım Kredi] Alt kampanya alınamadı (%s): %s", sub_url, exc)

        logger.info("[Tarım Kredi] %d ürün çekildi.", len(products))
        return products
    finally:
        if own_client:
            http.close()


# ---------------------------------------------------------------------------
# ANA ÇALIŞTIRICI
# ---------------------------------------------------------------------------
def discount_percent(product: dict[str, Any]) -> float:
    """Sıralama için ürünün indirim yüzdesini hesaplar."""
    old_p = product.get("old_price")
    price = product.get("price", 0)
    if old_p and price and old_p > price:
        return ((old_p - price) / old_p) * 100.0
    return 0.0


def main() -> int:
    logger.info("Market indirim taraması başlatılıyor...")

    scrapers = [
        ("BİM", scrape_bim),
        ("A101", scrape_a101),
        ("ŞOK", scrape_sok),
        ("Migros", scrape_migros),
        ("Tarım Kredi", fetch_tarim_kredi),
    ]

    all_products: list[dict[str, Any]] = []
    summary: dict[str, int] = {}

    with httpx.Client(
        headers=DEFAULT_HEADERS,
        follow_redirects=True,
        timeout=REQUEST_TIMEOUT,
    ) as client:
        for market_name, fn in scrapers:
            try:
                items = deduplicate_products(fn(client))
            except Exception as exc:
                logger.exception("[%s] Beklenmeyen hata oluştu, market atlanıyor: %s", market_name, exc)
                items = []

            if not items:
                logger.warning("[%s] Hiç ürün çekilemedi.", market_name)

            all_products.extend(items)

    all_products = deduplicate_products(all_products)
    for market_name, _ in scrapers:
        summary[market_name] = sum(1 for p in all_products if p["market"] == market_name)

    # En yüksek indirim oranına sahip ürünleri öne al
    all_products.sort(key=lambda p: (-discount_percent(p), p["price"], p["name"]))

    output_data = {
        "updated_at": get_turkey_timestamp(),
        "count": len(all_products),
        "products": all_products,
    }

    tmp_path = OUTPUT_PATH.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(output_data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(OUTPUT_PATH)

    logger.info("--------------------------------------------------")
    logger.info("Tarama tamamlandı! Güncelleme: %s", output_data["updated_at"])
    for m_name, cnt in summary.items():
        logger.info("  %-12s : %d ürün", m_name, cnt)
    logger.info("  %-12s : %d ürün -> %s", "TOPLAM", output_data["count"], OUTPUT_PATH.name)
    logger.info("--------------------------------------------------")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
