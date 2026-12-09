import time
import json
import base64
import requests
from bs4 import BeautifulSoup
from deep_translator import GoogleTranslator

# 1. GITHUB SOZLAMALARI
GITHUB_TOKEN = "ghp_SIZNING_GITHUB_TOKENINGIZ"
REPO = "uzcar/Auction"
FILE_PATH = "cars.json"

# 2. SAYT MANZILLARI VA SESSIYA COOKIE'LARI
WINDMOTORS_URL = "https://share.google/iGNqNY2qx2VzPScO5"
HAPPYCAR_URL = "https://www.happycar.co.kr"  # Happycar ishchi ro'yxat URL'ini qo'ying

# Agar sayt login talab qilsa, brauzerdan olingan Cookie'ni shu yerga qo'ying:
WINDMOTORS_COOKIE = ""
HAPPYCAR_COOKIE = ""

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
}

translator = GoogleTranslator(source='ko', target='uz')

DICT_KO_UZ = {
    "가솔린": "Benzin",
    "디젤": "Dizel",
    "하이브리드": "Gibrid",
    "전기": "Elektromobil",
    "LPG": "LPG (Gaz)",
    "흰색": "Oq",
    "검정": "Qora",
    "검정색": "Qora",
    "은색": "Kumushrang",
    "회색": "Kulrang",
    "앞범퍼": "Old bamper",
    "뒷범퍼": "Orqa bamper",
    "본넷": "Kapot",
    "휀더": "Qanot",
    "도어": "Eshik",
    "침수": "Suv bosgan",
    "전손": "To'liq zarar",
    "분손": "Qisman zarar",
    "주행가능": "Yura oladi"
}

def ko_to_uz(text: str) -> str:
    if not text:
        return ""
    s = " ".join(text.split())
    if s in DICT_KO_UZ:
        return DICT_KO_UZ[s]
    for k, v in DICT_KO_UZ.items():
        s = s.replace(k, f" {v} ")
    try:
        return translator.translate(s)
    except Exception:
        return s

def resolve_url(url: str) -> str:
    try:
        r = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=15)
        return r.url
    except Exception:
        return url

def scrape_windmotors():
    cars = []
    real_url = resolve_url(WINDMOTORS_URL)
    print("Wind Motors asl manzil:", real_url)

    h = HEADERS.copy()
    if WINDMOTORS_COOKIE:
        h["Cookie"] = WINDMOTORS_COOKIE

    try:
        resp = requests.get(real_url, headers=h, timeout=15)
        resp.encoding = resp.apparent_encoding
        soup = BeautifulSoup(resp.text, "html.parser")

        # Umumiy jadval yoki karta elementlarini qidirish
        items = soup.select(".car-item, .list-item, tr")
        for idx, el in enumerate(items):
            img_tag = el.find("img")
            text = el.get_text(" ", strip=True)
            if not img_tag or len(text) < 10:
                continue

            img_src = img_tag.get("src", "")
            if img_src.startswith("/"):
                from urllib.parse import urljoin
                img_src = urljoin(real_url, img_src)

            cars.append({
                "source": "Wind Motors",
                "source_label": "Wind Motors (윈드모터스)",
                "id": f"WM-{idx+1}",
                "title": ko_to_uz(text[:70]),
                "price": "Auksionda ko'rsatilgan",
                "mileage": "-",
                "fuel": "-",
                "color": "-",
                "auction_date": "Faol",
                "condition": ko_to_uz(text[:140]),
                "images": [img_src] if img_src else []
            })
    except Exception as e:
        print("Wind Motors xatosi:", e)
    return cars

def scrape_happycar():
    cars = []
    h = HEADERS.copy()
    if HAPPYCAR_COOKIE:
        h["Cookie"] = HAPPYCAR_COOKIE

    try:
        resp = requests.get(HAPPYCAR_URL, headers=h, timeout=15)
        resp.encoding = resp.apparent_encoding
        soup = BeautifulSoup(resp.text, "html.parser")

        items = soup.select(".car-item, .list-item, tr")
        for idx, el in enumerate(items):
            img_tag = el.find("img")
            text = el.get_text(" ", strip=True)
            if not img_tag or len(text) < 10:
                continue

            img_src = img_tag.get("src", "")
            if img_src.startswith("/"):
                from urllib.parse import urljoin
                img_src = urljoin(HAPPYCAR_URL, img_src)

            cars.append({
                "source": "Happycar",
                "source_label": "Happycar (해피카)",
                "id": f"HC-{idx+1}",
                "title": ko_to_uz(text[:70]),
                "price": "Auksionda ko'rsatilgan",
                "mileage": "-",
                "fuel": "-",
                "color": "-",
                "auction_date": "Faol",
                "condition": ko_to_uz(text[:140]),
                "images": [img_src] if img_src else []
            })
    except Exception as e:
        print("Happycar xatosi:", e)
    return cars

def push_to_github(cars_list):
    if not cars_list:
        print("Mashina topilmadi (login/cookie yoki HTML selektor tekshirilishi kerak).")
        return

    url = f"https://api.github.com/repos/{REPO}/contents/{FILE_PATH}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}

    res = requests.get(url, headers=headers)
    sha = res.json().get("sha") if res.status_code == 200 else None

    content_b64 = base64.b64encode(
        json.dumps(cars_list, ensure_ascii=False, indent=2).encode("utf-8")
    ).decode("utf-8")

    payload = {
        "message": f"Sync: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "content": content_b64
    }
    if sha:
        payload["sha"] = sha

    r = requests.put(url, headers=headers, json=payload)
    print(f"[{time.strftime('%H:%M:%S')}] GitHub status: {r.status_code} | Jami: {len(cars_list)} ta")

if __name__ == "__main__":
    last_hash = ""
    while True:
        all_cars = scrape_windmotors() + scrape_happycar()
        current_hash = json.dumps(all_cars, ensure_ascii=False)
        if all_cars and current_hash != last_hash:
            push_to_github(all_cars)
            last_hash = current_hash
        else:
            print(f"[{time.strftime('%H:%M:%S')}] O'zgarish yo'q ({len(all_cars)} ta topildi).")
        time.sleep(60)
