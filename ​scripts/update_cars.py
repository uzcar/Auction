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
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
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


def fetch_detail_images_and_text(detail_url: str, base_url: str):
    """Mashina ichki sahifasiga kirib barcha rasmlarni va batafsil matnni oladi."""
    images = []
    extra_text = ""
    if not detail_url or detail_url.startswith("javascript"):
        return images, extra_text

    try:
        r = requests.get(detail_url, headers=HEADERS, timeout=20)
        r.encoding = r.apparent_encoding
        soup = BeautifulSoup(r.text, "html.parser")

        seen_imgs = set()
        for img in soup.find_all("img"):
            src = (
                img.get("src")
                or img.get("data-src")
                or img.get("data-original")
                or img.get("data-lazy-src")
                or ""
            ).strip()
            if not src or "logo" in src.lower() or "icon" in src.lower() or "btn" in src.lower():
                continue
            full_url = urljoin(r.url, src)
            if full_url not in seen_imgs:
                seen_imgs.add(full_url)
                images.append(full_url)

        extra_text = " ".join(soup.get_text(" ", strip=True).split())[:500]
    except Exception:
        pass

    return images[:15], extra_text


def extract_specs(text: str):
    """Matndan probeg, yoqilg'i va narxni ajratib olish."""
    mileage = "-"
    m_match = re.search(r"([\d,]+)\s*km", text, re.IGNORECASE)
    if m_match:
        mileage = f"{m_match.group(1)} km"

    fuel = "-"
    for k, v in [("휘발유", "Benzin"), ("가솔린", "Benzin"), ("디젤", "Dizel"), ("경유", "Dizel"), ("하이브리드", "Gibrid"), ("전기", "Elektromobil"), ("LPG", "LPG (Gaz)")]:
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
            img = card.find("img")
            if not img:
                continue

            raw_text = " ".join(card.get_text(" ", strip=True).split())
            if len(raw_text) < 12:
                continue

            key = raw_text[:60]
            if key in seen:
                continue
            seen.add(key)

            # Mashina ichki sahifasi havolasini topish
            link_tag = card.find("a", href=True)
            detail_url = urljoin(resp.url, link_tag["href"]) if link_tag else ""

            thumb_src = img.get("src") or img.get("data-src") or img.get("data-original") or ""
            thumb_url = urljoin(resp.url, thumb_src) if thumb_src else ""

            detail_imgs, detail_text = fetch_detail_images_and_text(detail_url, resp.url)
            all_imgs = []
            for u in ([thumb_url] + detail_imgs):
                if u and u not in all_imgs:
                    all_imgs.append(u)

            combined_text = f"{raw_text} {detail_text}".strip()
            price, mileage, fuel = extract_specs(combined_text)

            # Lot raqamini ajratish (masalan: NO 26-1209051 yoki 2026-143396)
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
                "images": all_imgs,
            })

            if len(items) >= 30:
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
