import json
import os
import re
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from deep_translator import GoogleTranslator

HAPPYCAR_URL = "https://www.happycarservice.com"
WINDMOTORS_BASE = "https://www.windmotors.co.kr"
WINDMOTORS_LISTS = [
    "https://www.windmotors.co.kr/sub02/sub02_1.php",
    "https://www.windmotors.co.kr/sub02/sub02_2.php",
    "https://www.windmotors.co.kr/",
]
OUTPUT_FILE = "cars.json"

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
})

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

SKIP_WORDS = (
    "logo", "icon", "btn", "button", "banner", "blank", "spacer",
    "header", "footer", "menu", "gnb", "lnb", "arrow", "prev", "next",
    "kakao", "naver", "youtube", "facebook", "insta", "loading", "noimg"
)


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


def is_valid_car_image(full_url: str) -> bool:
    if not full_url:
        return False
    low = full_url.lower()
    if low.startswith("data:") or low.startswith("blob:"):
        return False
    parsed = urlparse(full_url)
    if parsed.scheme not in ("http", "https"):
        return False
    if any(w in low for w in SKIP_WORDS):
        return False
    return True


def extract_all_images(html_text: str, soup: BeautifulSoup, page_url: str):
    """Sahifa ichidagi barcha haqiqiy rasmlarni tartib bilan oladi."""
    images = []
    seen = set()

    def push(raw_url: str):
        if not raw_url:
            return
        u = raw_url.strip().strip("'\"\\")
        if not u:
            return
        full = urljoin(page_url, u)
        if full not in seen and is_valid_car_image(full):
            seen.add(full)
            images.append(full)

    # 1. Barcha <img> teglari
    for img in soup.find_all("img"):
        for attr in ("src", "data-src", "data-original", "data-lazy-src", "data-url", "data-img"):
            val = img.get(attr)
            if val:
                push(val)

    # 2. onclick / href / style ichidagi rasm manzillari
    for tag in soup.find_all(True):
        for attr in ("onclick", "style", "data-bg", "data-image"):
            val = tag.get(attr)
            if val:
                for m in re.findall(r"""([^\s'"()<>]+\.(?:jpg|jpeg|png|webp|gif)(?:\?[^\s'"()<>]*)?)""", str(val), re.IGNORECASE):
                    push(m)

    # 3. Skript va HTML matnidagi barcha rasm URL'lari
    for m in re.findall(r"""(?:https?://|/|\.\./)[^\s"'()<>]+\.(?:jpg|jpeg|png|webp)(?:\?[^\s"'()<>]*)?""", html_text, re.IGNORECASE):
        push(m)

    return images


def parse_table_fields(soup: BeautifulSoup):
    kv = {}
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        for i in range(0, len(cells) - 1, 2):
            k = " ".join(cells[i].get_text(" ", strip=True).split())
            v = " ".join(cells[i + 1].get_text(" ", strip=True).split())
            if k and v:
                kv[k] = v
    return kv


def extract_specs(text: str, kv: dict):
    mileage = "-"
    for k, v in kv.items():
        if "주행" in k or "거리" in k:
            mileage = v
            break
    if mileage == "-":
        m_match = re.search(r"([\d,]+)\s*km", text, re.IGNORECASE)
        if m_match:
            mileage = f"{m_match.group(1)} km"

    fuel = "-"
    for k, v in kv.items():
        if "연료" in k:
            fuel = ko_to_uz(v)
            break
    if fuel == "-":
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

    color = "-"
    for k, v in kv.items():
        if "색상" in k:
            color = ko_to_uz(v)
            break

    price = "Auksionda ko'rsatilgan"
    for k, v in kv.items():
        if "입찰" in k or "가격" in k or "금액" in k:
            if any(c.isdigit() for c in v):
                price = v
                break
    if price == "Auksionda ko'rsatilgan":
        p_match = re.search(r"([\d,]+)\s*원", text)
        if p_match:
            price = f"{p_match.group(1)}원"

    return price, mileage, fuel, color


def fetch_windmotors():
    items = []
    idx_list = []

    for list_url in WINDMOTORS_LISTS:
        try:
            r = SESSION.get(list_url, timeout=20)
            if r.status_code != 200:
                continue
            r.encoding = r.apparent_encoding
            html = r.text
            found = (
                re.findall(r"sub02_1_view\.php\?[^\"'\s>]*idx=(\d+)", html)
                + re.findall(r"idx=(\d+)", html)
                + re.findall(r"['\"]idx['\"]\s*[:=]\s*['\"]?(\d+)", html)
            )
            for idx_val in found:
                if idx_val not in idx_list:
                    idx_list.append(idx_val)
        except Exception:
            continue

    if not idx_list:
        idx_list = [str(i) for i in range(134585, 134570, -1)]

    for idx_val in idx_list[:25]:
        view_url = f"{WINDMOTORS_BASE}/sub02/sub02_1_view.php?gubun2=&idx={idx_val}"
        try:
            r = SESSION.get(view_url, headers={"Referer": WINDMOTORS_LISTS[0]}, timeout=20)
            if r.status_code != 200:
                continue
            r.encoding = r.apparent_encoding
            soup = BeautifulSoup(r.text, "html.parser")
            imgs = extract_all_images(r.text, soup, r.url)
            kv = parse_table_fields(soup)
            full_text = " ".join(soup.get_text(" ", strip=True).split())

            if not imgs:
                continue

            price, mileage, fuel, color = extract_specs(full_text, kv)
            lot_match = re.search(r"(?:NO\s*)?(\d{2}-\d+|\d{4}-\d+)", full_text)
            lot_id = lot_match.group(1) if lot_match else idx_val

            car_name = ""
            for k, v in kv.items():
                if "차명" in k or "모델" in k or "차량명" in k:
                    car_name = v
                    break
            title_src = car_name if car_name else full_text[:80]

            items.append({
                "source": "Wind Motors",
                "source_label": "Wind Motors (윈드모터스)",
                "id": lot_id,
                "title": ko_to_uz(title_src),
                "price": price,
                "mileage": mileage,
                "fuel": fuel,
                "color": color,
                "auction_date": "Faol auksion",
                "condition": ko_to_uz(full_text[:220]),
                "detail_url": view_url,
                "images": imgs,
            })
        except Exception:
            continue

    return items


def fetch_happycar():
    items = []
    try:
        resp = SESSION.get(HAPPYCAR_URL, timeout=25)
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

            imgs = extract_all_images(str(card), card, resp.url)
            link_tag = card.find("a", href=True)
            detail_url = urljoin(resp.url, link_tag["href"]) if link_tag and not link_tag["href"].startswith("javascript") else ""
            kv = {}

            if detail_url:
                try:
                    dr = SESSION.get(detail_url, headers={"Referer": resp.url}, timeout=15)
                    if dr.status_code == 200:
                        dr.encoding = dr.apparent_encoding
                        dsoup = BeautifulSoup(dr.text, "html.parser")
                        kv = parse_table_fields(dsoup)
                        for u in extract_all_images(dr.text, dsoup, dr.url):
                            if u not in imgs:
                                imgs.append(u)
                        raw_text = f"{raw_text} {' '.join(dsoup.get_text(' ', strip=True).split())[:300]}"
                except Exception:
                    pass

            if not imgs:
                continue

            price, mileage, fuel, color = extract_specs(raw_text, kv)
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
                "color": color,
                "auction_date": "Faol auksion",
                "condition": ko_to_uz(raw_text[:180]),
                "detail_url": detail_url,
                "images": imgs,
            })

            if len(items) >= 20:
                break
    except Exception as e:
        print("[Happycar] Xato:", e)

    return items


def main():
    existing = load_existing_cars()
    wind = fetch_windmotors()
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
