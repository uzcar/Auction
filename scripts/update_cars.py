import json
import os
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from deep_translator import GoogleTranslator

HAPPYCAR_URL = "https://www.happycarservice.com"
WINDMOTORS_LIST_URL = "https://www.windmotors.co.kr/sub02/sub02_1.php"
WINDMOTORS_BASE_URL = "https://www.windmotors.co.kr"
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
        if any(skip in lower for skip in ["logo", "icon", "btn", "banner", "blank", "spacer", "header", "footer"]):
            return
        full = urljoin(base_url, s)
        if full not in seen:
            seen.add(full)
            images.append(full)

    for img in soup.find_all("img"):
        for attr in ("src", "data-src", "data-original", "data-lazy-src", "data-url"):
            val = img.get(attr)
            if val:
                add_img(val)

    for match in re.findall(r"""['"]([^'"]+\.(?:jpg|jpeg|png|webp)(?:\?[^'"]*)?)['"]""", html_text, re.IGNORECASE):
        add_img(match)

    return images[:20]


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


def fetch_windmotors_details():
    """Wind Motors ro'yxatidan idx larni olib, har birining ichki view sahifasiga kiradi."""
    items = []
    try:
        # Ro'yxat sahifasi (agar 404 bo'lsa asosiy sahifaga tushadi)
        list_resp = requests.get(WINDMOTORS_LIST_URL, headers=HEADERS, timeout=25)
        if list_resp.status_code != 200:
            list_resp = requests.get(WINDMOTORS_BASE_URL, headers=HEADERS, timeout=25)

        list_resp.encoding = list_resp.apparent_encoding
        html = list_resp.text

        # Sahifadagi barcha idx=... qiymatlarni topish
        idx_list = []
        for idx_val in re.findall(r"sub02_1_view\.php\?[^\"'\s>]*idx=(\d+)", html) + re.findall(r"['\"]idx['\"]\s*[:=]\s*['\"]?(\d+)", html):
            if idx_val not in idx_list:
                idx_list.append(idx_val)

        # Agar idx ro'yxatdan topilmasa, berilgan namunaviy idx=134585 dan boshlab tekshiradi
        if not idx_list:
            idx_list = ["134585"]

        for idx_val in idx_list[:20]:
            view_url = f"{WINDMOTORS_BASE_URL}/sub02/sub02_1_view.php?gubun2=&idx={idx_val}"
            try:
                r = requests.get(view_url, headers=HEADERS, timeout=20)
                if r.status_code != 200:
                    continue
                r.encoding = r.apparent_encoding
                sub_soup = BeautifulSoup(r.text, "html.parser")
                imgs = extract_images_from_html(r.text, sub_soup, r.url)
                full_text = " ".join(sub_soup.get_text(" ", strip=True).split())

                if len(full_text) < 20 and not imgs:
                    continue

                price, mileage, fuel = extract_specs(full_text)
                lot_match = re.search(r"(?:NO\s*)?(\d{2}-\d+|\d{4}-\d+)", full_text)
                lot_id = lot_match.group(1) if lot_match else idx_val

                # Sarlavha va holat matnini ajratish
                title_raw = full_text[:85]
                cond_raw = full_text[:220]

                items.append({
                    "source": "Wind Motors",
                    "source_label": "Wind Motors (윈드모터스)",
                    "id": lot_id,
                    "title": ko_to_uz(title_raw),
                    "price": price,
                    "mileage": mileage,
                    "fuel": fuel,
                    "color": "-",
                    "auction_date": "Faol auksion",
                    "condition": ko_to_uz(cond_raw),
                    "detail_url": view_url,
                    "images": imgs,
                })
            except Exception:
                continue

    except Exception as e:
        print("[Wind Motors] Xato:", e)

    return items


def fetch_happycar():
    items = []
    try:
        resp = requests.get(HAPPYCAR_URL, headers=HEADERS, timeout=25)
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

            imgs = extract_images_from_html(str(card), card, resp.url)
            link_tag = card.find("a", href=True)
            detail_url = urljoin(resp.url, link_tag["href"]) if link_tag and not link_tag["href"].startswith("javascript") else ""

            if detail_url:
                try:
                    dr = requests.get(detail_url, headers=HEADERS, timeout=15)
                    if dr.status_code == 200:
                        dr.encoding = dr.apparent_encoding
                        dsoup = BeautifulSoup(dr.text, "html.parser")
                        d_imgs = extract_images_from_html(dr.text, dsoup, dr.url)
                        for u in d_imgs:
                            if u not in imgs:
                                imgs.append(u)
                        raw_text = f"{raw_text} {' '.join(dsoup.get_text(' ', strip=True).split())[:300]}"
                except Exception:
                    pass

            if not imgs:
                continue

            price, mileage, fuel = extract_specs(raw_text)
            lot_match = re.search(r"(?:NO\s*)?(\d{4}-\d+)", raw_text)
            lot_id = lot_match.group(1) if lot_match else f"HC-{len(items) + 1}"

            items.append({
                "source": "Happycar",
                "source_label": "Happycar (해피카)",
                "id": lot_id,
                "title": ko_to_uz(raw_text[:80]),
                "price": price,
                "mileage": mileage,
                "fuel": fuel,
                "color": "-",
                "auction_date": "Faol auksion",
                "condition": ko_to_uz(raw_text[:180]),
                "detail_url": detail_url,
                "images": imgs[:20],
            })

            if len(items) >= 20:
                break
    except Exception as e:
        print("[Happycar] Xato:", e)

    return items


def main():
    existing = load_existing_cars()
    wind = fetch_windmotors_details()
    happy = fetch_happycar()

    fresh = wind + happy

    if fresh:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(fresh, f, ensure_ascii=False, indent=2)
        print(f"Yangilandi: WindMotors={len(wind)}, Happycar={len(happy)}")
    else:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
        print(f"Yangi ma'lumot kelmadi, mavjud {len(existing)} ta mashina saqlab qolindi.")


if __name__ == "__main__":
    main()
