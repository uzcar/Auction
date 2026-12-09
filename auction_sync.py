import time
import json
import base64
import requests
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from deep_translator import GoogleTranslator

# ================= SOZLAMALAR =================
GITHUB_TOKEN = "ghp_SIZNING_GITHUB_TOKENINGIZ"
REPO = "uzcar/Auction"
FILE_PATH = "cars.json"

HAPPYCAR_URL = "https://www.happycarservice.com"
WINDMOTORS_URL = "https://www.windmotors.co.kr"

# Agar saytda login/sessiya cookie bo'lsa shu yerga qo'ying
HAPPYCAR_COOKIE = ""
WINDMOTORS_COOKIE = ""

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
}

translator = GoogleTranslator(source='ko', target='uz')
_cache = {}

# Avto-terminlar lug'ati (tarjimani tez va aniq qilish uchun)
TERMS = {
    "휘발유": "Benzin",
    "가솔린": "Benzin",
    "디젤": "Dizel",
    "하이브리드": "Gibrid",
    "전기": "Elektromobil",
    "LPG": "LPG (Gaz)",
    "오토": "Avtomat",
    "수동": "Mexanika",
    "전손": "To'liq zarar (전손)",
    "분손": "Qisman zarar (분손)",
    "폐차": "Util / Skrap (폐차)",
    "구제": "Qayta tiklash (구제)",
    "침수": "Suv bosgan",
    "수출": "Eksportga mos",
    "명의이전": "Nomga o'tkazish mumkin",
    "최소입찰금액": "Minimal taklif narxi",
    "마감시간": "Tugash vaqti",
    "보관지역": "Saqlash hududi",
    "그랜저": "Grandeur",
    "아반떼": "Avante",
    "쏘나타": "Sonata",
    "스포티지": "Sportage",
    "제네시스": "Genesis",
    "포터": "Porter",
    "스파크": "Spark",
    "체어맨": "Chairman"
}

def ko_to_uz(text: str) -> str:
    if not text:
        return ""
    cleaned = " ".join(text.split())
    if cleaned in _cache:
        return _cache[cleaned]

    temp = cleaned
    for ko, uz in TERMS.items():
        temp = temp.replace(ko, f" {uz} ")

    try:
        translated = translator.translate(temp)
        result = translated if translated else temp
    except Exception:
        result = temp

    _cache[cleaned] = result
    return result

def fetch_soup(url: str, cookie: str = ""):
    h = HEADERS.copy()
    if cookie:
        h["Cookie"] = cookie
    r = requests.get(url, headers=h, timeout=20)
    r.encoding = r.apparent_encoding
    return BeautifulSoup(r.text, "html.parser"), r.url

def parse_happycar():
    cars = []
    try:
        soup, base_url = fetch_soup(HAPPYCAR_URL, HAPPYCAR_COOKIE)
        # Karta yoki ro'yxat bloklarini qidirish
        cards = soup.select("li, .car_list > div, .auction_list > div, .item, tr")
        seen_local = set()

        for card in cards:
            text = " ".join(card.get_text(" ", strip=True).split())
            img = card.find("img")
            if not img or len(text) < 15:
                continue
            # Lot raqami yoki model bo'lishi kerak
            if "2026-" not in text and "원" not in text and len(text) < 25:
                continue

            key = text[:60]
            if key in seen_local:
                continue
            seen_local.add(key)

            src = img.get("src") or img.get("data-src") or ""
            img_url = urljoin(base_url, src) if src else ""

            # Minimal narx yoki 마감시간 ajratish
            price = "Auksionda ko'rsatilgan"
            for token in text.split():
                if "원" in token and any(ch.isdigit() for ch in token):
                    price = token
                    break

            cars.append({
                "source": "Happycar",
                "source_label": "Happycar (해피카)",
                "id": f"HC-{len(cars)+1}",
                "title": ko_to_uz(text[:65]),
                "price": price,
                "mileage": ko_to_uz(text),
                "fuel": ko_to_uz(text),
                "color": "-",
                "auction_date": ko_to_uz(text),
                "condition": ko_to_uz(text),
                "images": [img_url] if img_url else []
            })
    except Exception as e:
        print("Happycar olishda xato:", e)
    return cars

def parse_windmotors():
    cars = []
    try:
        soup, base_url = fetch_soup(WINDMOTORS_URL, WINDMOTORS_COOKIE)
        cards = soup.select("li, .car-item, .list-box, .item, tr")
        seen_local = set()

        for card in cards:
            text = " ".join(card.get_text(" ", strip=True).split())
            img = card.find("img")
            if not img or len(text) < 12:
                continue
            if "NO " not in text and "공매" not in text and "경매" not in text and len(text) < 25:
                continue

            key = text[:60]
            if key in seen_local:
                continue
            seen_local.add(key)

            src = img.get("src") or img.get("data-src") or ""
            img_url = urljoin(base_url, src) if src else ""

            cars.append({
                "source": "Wind Motors",
                "source_label": "Wind Motors (윈드모터스)",
                "id": f"WM-{len(cars)+1}",
                "title": ko_to_uz(text[:65]),
                "price": "Auksionda ko'rsatilgan",
                "mileage": "-",
                "fuel": "-",
                "color": "-",
                "auction_date": "Faol",
                "condition": ko_to_uz(text),
                "images": [img_url] if img_url else []
            })
    except Exception as e:
        print("Wind Motors olishda xato:", e)
    return cars

def push_to_github(cars_data):
    url = f"https://api.github.com/repos/{REPO}/contents/{FILE_PATH}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}

    res = requests.get(url, headers=headers)
    sha = res.json().get("sha") if res.status_code == 200 else None

    content_b64 = base64.b64encode(
        json.dumps(cars_data, ensure_ascii=False, indent=2).encode("utf-8")
    ).decode("utf-8")

    payload = {
        "message": f"1min sync: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "content": content_b64
    }
    if sha:
        payload["sha"] = sha

    r = requests.put(url, headers=headers, json=payload)
    print(f"[{time.strftime('%H:%M:%S')}] GitHub yangilandi -> {r.status_code} ({len(cars_data)} ta mashina)")

if __name__ == "__main__":
    prev_snapshot = ""
    print("Har 1 minutlik Happycar + 윈드모터스 kuzatuvi boshlandi...")
    while True:
        all_cars = parse_happycar() + parse_windmotors()
        snap = json.dumps(all_cars, ensure_ascii=False)

        if all_cars and snap != prev_snapshot:
            push_to_github(all_cars)
            prev_snapshot = snap
        else:
            print(f"[{time.strftime('%H:%M:%S')}] Topildi: {len(all_cars)} ta (o'zgarish yo'q yoki login cookie kerak).")

        time.sleep(60)
