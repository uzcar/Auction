import json
import os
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
    "그랜저": "Grandeur",
    "아반떼": "Avante",
    "쏘나타": "Sonata",
    "스포티지": "Sportage",
    "제네시스": "Genesis",
    "포터": "Porter",
    "스파크": "Spark",
    "체어맨": "Chairman",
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

            key = raw_text[:55]
            if key in seen:
                continue
            seen.add(key)

            src = img.get("src") or img.get("data-src") or img.get("data-original") or ""
            img_url = urljoin(resp.url, src) if src else ""

            # Narxni topishga urinish
            price = "Auksionda ko'rsatilgan"
            for tok in raw_text.split():
                if ("원" in tok or "만원" in tok) and any(c.isdigit() for c in tok):
                    price = tok
                    break

            title_uz = ko_to_uz(raw_text[:60])
            cond_uz = ko_to_uz(raw_text[:150])

            items.append({
                "source": source_key,
                "source_label": source_label,
                "id": f"{prefix}-{len(items) + 1}",
                "title": title_uz,
                "price": price,
                "mileage": "-",
                "fuel": "-",
                "color": "-",
                "auction_date": "Faol auksion",
                "condition": cond_uz,
                "images": [img_url] if img_url else [],
            })

            if len(items) >= 40:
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
        # Yangi olingan ro'yxatni saqlaymiz
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(fresh, f, ensure_ascii=False, indent=2)
        print(f"Yangilandi: Happycar={len(happy)}, WindMotors={len(wind)}")
    else:
        # Agar sayt vaqtincha bloklasa yoki bo'sh qaytarsa, eski bazani o'chirib tashlamaymiz
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
        print(f"Yangi ma'lumot kelmadi, mavjud {len(existing)} ta mashina saqlab qolindi.")


if __name__ == "__main__":
    main()
