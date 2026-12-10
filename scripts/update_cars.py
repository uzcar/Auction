import json
import os
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from deep_translator import GoogleTranslator

HAPPYCAR_URL = "https://www.happycarservice.com"
WINDMOTORS_URL = "https://www.windmotors.co.kr"
OUTPUT_FILE = "cars.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

translator = GoogleTranslator(source="ko", target="uz")
cache = {}

TERMS = {
    "휘발유": "Benzin",
    "가솔린": "Benzin",
    "디젤": "Dizel",
    "경유": "Dizel",
    "하이브리드": "Gibrid",
    "전기": "Elektromobil",
    "LPG": "LPG (Gaz)",
    "오토": "Avtomat",
    "수동": "Mexanika",
    "전손": "To'liq zarar",
    "분손": "Qisman zarar",
    "폐차": "Util / Skrap",
    "구제": "Qayta tiklash",
    "침수": "Suv bosgan",
    "수출": "Eksportga mos",
    "명의이전": "Nomga o'tkazish mumkin",
    "보관": "Saqlash joyi",
}


def ko_to_uz(text: str) -> str:
    if not text:
        return ""
    cleaned = " ".join(text.split())
    if cleaned in cache:
        return cache[cleaned]

    temp = cleaned
    for ko, uz in TERMS.items():
        temp = temp.replace(ko, f" {uz} ")

    try:
        res = translator.translate(temp[:400])
        out = res if res else temp
    except Exception:
        out = temp

    cache[cleaned] = out
    return out


def load_existing_cars():
    if not os.path.exists(OUTPUT_FILE):
        return []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def extract_images_from_html(html_text: str, soup: BeautifulSoup, base_url: str):
    images = []
    seen = set()

    def add_img(raw_src: str):
        if not raw_src:
            return
        s = raw_src.strip().strip("'\"")
        if not s or s.startswith("data:image"):
            return
        lower = s.lower()
        if any(skip in lower for skip in ["logo", "icon", "btn", "banner", "blank", "spacer"]):
            return
        full = urljoin(base_url, s)
        if full not in seen:
            seen.add(full)
            images.append(full)

    # 1. HTML teglaridagi rasmlar
    for img in soup.find_all("img"):
        for attr in ("src", "data-src", "data-original", "data-lazy-src", "data-url"):
            val = img.get(attr)
            if val:
                add_img(val)

    # 2. Skript yoki inline matndagi rasm manzillari
    for match in re.findall(r"""['"]([^'"]+\.(?:jpg|jpeg|png|webp)(?:\?[^'"]*)?)['"]""", html_text, re.IGNORECASE):
        add_img(match)

    return images[:15]


def guess_detail_urls(card, base_url: str):
    candidates = []
    for a in card.find_all("a", href=True):
        href = a["href"].strip()
        if href and not href.startswith("javascript") and href != "#":
            candidates.append(urljoin(base_url, href))

    # onclick ichidagi ID yoki parametrlardan ehtimoliy sahifalarni tekshirish
    raw_html = str(card)
    ids = re.findall(r"['\"](\d{4,10})['\"]", raw_html)
    for item_id in ids[:3]:
        for path in [f"/view.php?no={item_id}", f"/detail.php?no={item_id}", f"/auction/view.php?no={item_id}"]:
            full = urljoin(base_url, path)
            if full not in candidates:
                candidates.append(full)

    return candidates[:4]


def fetch_detail_data(card, base_url: str):
    images = []
    extra_text = ""

    for url in guess_detail_urls(card, base_url):
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code != 200:
                continue
            r.encoding = r.apparent_encoding
            sub_soup = BeautifulSoup(r.text, "html.parser")
            found_imgs = extract_images_from_html(r.text, sub_soup, r.url)
            if found_imgs:
                images = found_imgs
                extra_text = " ".join(sub_soup.get_text(" ", strip=True).split())[:500]
                return url, images, extra_text
        except Exception:
            continue

    return "", images, extra_text


def extract_specs(text: str):
    mileage = "-"
    m_match = re.search(r"([\d,]+)\s*km", text, re.IGNORECASE)
    if m_match:
        mileage = f"{m_match.group(1)} km"

    fuel = "-"
    for k, v in [
        ("휘발유", "Benzin"),
        ("가솔린", "Benzin"),
        ("디젤", "Dizel"),
        ("경유", "Dizel"),
        ("하이브리드", "Gibrid"),
        ("전기", "Elektromobil"),
        ("LPG", "LPG (Gaz)"),
    ]:
        if k in text:
            fuel = v
            break

    price = "Auksionda ko'rsatilgan"
    p_match = re.search(r"([\d,]+)\s*원", text)
    if p_match:
        price = f"{p_match.group(1)}원"

    return price, mileage, fuel


def fetch_source(url: str, source_key: str, source_label: str, prefix: str):
    items = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.encoding = resp.apparent_encoding
        soup = BeautifulSoup(resp.text, "html.parser")

        cards = soup.select("li, .item, .list-item, .car-item, tr, div[class*='car'], div[class*='list']")
        seen = set()

        for card in cards:
            raw_text = " ".join(card.get_text(" ", strip=True).split())
            if len(raw_text) < 12:
                continue

            key = raw_text[:60]
            if key in seen:
                continue
            seen.add(key)

            card_imgs = extract_images_from_html(str(card), card, resp.url)
            detail_url, detail_imgs, detail_text = fetch_detail_data(card, resp.url)

            all_imgs = []
            for img_u in (detail_imgs + card_imgs):
                if img_u and img_u not in all_imgs:
                    all_imgs.append(img_u)

            if not all_imgs:
                continue

            combined_text = f"{raw_text} {detail_text}".strip()
            price, mileage, fuel = extract_specs(combined_text)

            lot_match = re.search(r"(?:NO\s*)?(\d{4}-\d+)", raw_text)
            lot_id = lot_match.group(1) if lot_match else f"{prefix}-{len(items) + 1}"

            items.append({
                "source": source_key,
                "source_label": source_label,
                "id": lot_id,
                "title": ko_to_uz(raw_text[:80]),
                "price": price,
                "mileage": mileage,
                "fuel": fuel,
                "color": "-",
                "auction_date": "Faol auksion",
                "condition": ko_to_uz(raw_text[:180]),
                "detail_url": detail_url,
                "images": all_imgs[:15],
            })

            if len(items) >= 20:
                break
    except Exception as e:
        print(f"[{source_key}] Xato:", e)

    return items


def main():
    existing = load_existing_cars()
    happy = fetch_source(HAPPYCAR_URL, "Happycar", "Happycar (해피카)", "HC")
    wind = fetch_source(WINDMOTORS_URL, "Wind Motors", "Wind Motors (윈드모터스)", "WM")

    fresh = happy + wind

    if fresh:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(fresh, f, ensure_ascii=False, indent=2)
        print(f"Yangilandi: Happycar={len(happy)}, WindMotors={len(wind)}")
    else:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
        print(f"Yangi ma'lumot kelmadi, mavjud {len(existing)} ta mashina saqlab qolindi.")


if __name__ == "__main__":
    main()
