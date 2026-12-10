import hashlib
import json
import os
import re
import time
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from deep_translator import GoogleTranslator

HAPPYCAR_URL = "https://www.happycarservice.com"
WINDMOTORS_BASE = "https://www.windmotors.co.kr"
WINDMOTORS_LISTS = [
    "https://www.windmotors.co.kr/sub02/sub02_1.php",
    "https://www.windmotors.co.kr/sub02/sub02_2.php",
]
OUTPUT_FILE = "cars.json"
ASSETS_DIR = "assets/cars"

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/*,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Connection": "keep-alive",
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
}

BAD_IMG_WORDS = (
    "logo", "icon", "btn", "button", "banner", "blank", "spacer",
    "header", "footer", "menu", "gnb", "lnb", "arrow", "prev", "next",
    "kakao", "naver", "youtube", "facebook", "insta", "loading", "noimg",
    "pop_close", "top_btn", "title", "sub_tit", "lnb_"
)

BAD_URL_WORDS = (
    "company", "notice", "customer", "member", "login", "join",
    "regist", "faq", "news", "board_list", "popup", "help"
)

MENU_NOISE_WORDS = (
    "회원가입", "로그인", "회사소개", "고객센터", "고객서비스",
    "공지사항", "자주묻는질문", "서식자료실", "공제조합"
)


def is_menu_or_site_noise(text: str, url: str = "") -> bool:
    low_url = (url or "").lower()
    if any(w in low_url for w in BAD_URL_WORDS):
        return True
    cleaned = " ".join((text or "").split())
    hits = sum(1 for w in MENU_NOISE_WORDS if w in cleaned)
    return hits >= 2


def is_real_image_bytes(data: bytes, content_type: str) -> bool:
    # Juda kichik (masalan 3 KB dan kam icon/banner) yoki rasm bo'lmagan fayllarni o'tkazib yuboramiz
    if not data or len(data) < 3000:
        return False
    ct = (content_type or "").lower()
    if "text/html" in ct or "application/json" in ct:
        return False
    return data.startswith((
        b"\xff\xd8\xff",
        b"\x89PNG\r\n\x1a\n",
        b"GIF87a",
        b"GIF89a",
        b"RIFF",
    )) or ct.startswith("image/")


def detect_ext(data: bytes, content_type: str, url: str) -> str:
    ct = (content_type or "").lower()
    if data.startswith(b"\x89PNG\r\n\x1a\n") or "png" in ct:
        return ".png"
    if data.startswith(b"RIFF") or "webp" in ct:
        return ".webp"
    if data.startswith((b"GIF87a", b"GIF89a")) or "gif" in ct:
        return ".gif"
    parsed_ext = os.path.splitext(urlparse(url).path)[1].lower()
    if parsed_ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        return ".jpg" if parsed_ext == ".jpeg" else parsed_ext
    return ".jpg"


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


def safe_get(url: str, referer: str = "", timeout: int = 20, retries: int = 3):
    headers = {}
    if referer:
        headers["Referer"] = referer

    for attempt in range(1, retries + 1):
        try:
            resp = SESSION.get(url, headers=headers, timeout=timeout)
            if resp.status_code == 200 and resp.content:
                raw_low = resp.text[:1500].lower()
                if "euc-kr" in raw_low:
                    resp.encoding = "euc-kr"
                elif "utf-8" in raw_low:
                    resp.encoding = "utf-8"
                else:
                    resp.encoding = resp.apparent_encoding or "utf-8"
                return resp
        except Exception:
            if attempt < retries:
                time.sleep(0.5 * attempt)
    return None


def load_existing_cars():
    if not os.path.exists(OUTPUT_FILE):
        return []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def clean_image_url(raw_url: str, page_url: str) -> str:
    if not raw_url:
        return ""
    u = raw_url.replace("\\/", "/").strip().strip("'\"\\")
    if not u or u.startswith(("data:", "blob:", "javascript:", "#")):
        return ""
    full = urljoin(page_url, u)
    parsed = urlparse(full)
    if parsed.scheme not in ("http", "https"):
        return ""
    low = full.lower()
    if any(w in low for w in BAD_IMG_WORDS):
        return ""
    return full


def extract_detail_images(html_text: str, soup: BeautifulSoup, page_url: str):
    images = []
    seen = set()

    def add(u):
        clean = clean_image_url(u, page_url)
        if clean and clean not in seen:
            seen.add(clean)
            images.append(clean)

    for img in soup.find_all("img"):
        for attr in ("src", "data-src", "data-original", "data-lazy-src", "data-lazy", "data-url", "data-img"):
            val = img.get(attr)
            if val:
                add(val)

    for tag in soup.find_all(True):
        for attr in ("onclick", "style", "data-bg", "data-image", "data-photo"):
            val = tag.get(attr)
            if val:
                for m in re.findall(
                    r"""([^\s'"()<>\\]+\.(?:jpg|jpeg|png|webp)(?:\?[^\s'"()<>\\]*)?)""",
                    str(val),
                    re.IGNORECASE,
                ):
                    add(m)

    for m in re.findall(
        r"""(?:https?:\\?/\\?/|/|\.\./)[^\s"'()<>\\]+\.(?:jpg|jpeg|png|webp)(?:\?[^\s"'()<>\\]*)?""",
        html_text,
        re.IGNORECASE,
    ):
        add(m)

    return images


def download_verified_images(remote_urls: list, referer: str, car_slug: str, max_count: int = 20):
    os.makedirs(ASSETS_DIR, exist_ok=True)
    verified_paths = []
    seen_files = set()

    for idx_num, r_url in enumerate(remote_urls[:max_count], start=1):
        resp = safe_get(r_url, referer=referer, timeout=18, retries=2)
        if not resp:
            continue

        data = resp.content
        content_type = resp.headers.get("Content-Type") or ""
        if not is_real_image_bytes(data, content_type):
            continue

        ext = detect_ext(data, content_type, r_url)
        digest = hashlib.md5(f"{r_url}_{len(data)}".encode("utf-8")).hexdigest()[:10]
        fname = f"{car_slug}_{idx_num:02d}_{digest}{ext}"
        rel_path = f"{ASSETS_DIR}/{fname}".replace("\\", "/")

        try:
            with open(rel_path, "wb") as f:
                f.write(data)
            if os.path.exists(rel_path) and os.path.getsize(rel_path) >= 3000:
                if rel_path not in seen_files:
                    seen_files.add(rel_path)
                    verified_paths.append(rel_path)
            elif os.path.exists(rel_path):
                os.remove(rel_path)
        except Exception:
            continue

    return verified_paths


def extract_detail_urls_from_element(el, base_url: str):
    urls = []
    seen = set()

    def push(u):
        if not u:
            return
        full = urljoin(base_url, u.replace("\\/", "/").strip().strip("'\""))
        parsed = urlparse(full)
        if parsed.scheme in ("http", "https") and full not in seen:
            if not is_menu_or_site_noise("", full):
                seen.add(full)
                urls.append(full)

    for a in el.find_all("a", href=True):
        href = a["href"].strip()
        if href and not href.startswith(("javascript:", "#")):
            push(href)

    raw = str(el)
    for m in re.findall(r"""(/[^\s"'()<>]*view[^\s"'()<>]*\?[^\s"'()<>]*)""", raw, re.IGNORECASE):
        push(m)

    for fn_id in re.findall(r"""(?:view|detail|board|move|go|open)[A-Za-z0-9_]*\s*\(\s*['"]?(\d{2,10})['"]?""", raw, re.IGNORECASE):
        push(f"/sub02/sub02_1_view.php?gubun2=&idx={fn_id}")
        push(f"/view.php?idx={fn_id}")

    return urls[:6]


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
    active_list_url = WINDMOTORS_LISTS[0]

    for list_url in WINDMOTORS_LISTS:
        r = safe_get(list_url, referer=WINDMOTORS_BASE)
        if not r:
            continue
        active_list_url = r.url
        html = r.text
        found = (
            re.findall(r"sub02_1_view\.php\?[^\"'\s>]*idx=(\d+)", html)
            + re.findall(r"idx=(\d+)", html)
        )
        for idx_val in found:
            if idx_val not in idx_list:
                idx_list.append(idx_val)

    for idx_val in idx_list[:20]:
        view_url = f"{WINDMOTORS_BASE}/sub02/sub02_1_view.php?gubun2=&idx={idx_val}"
        r = safe_get(view_url, referer=active_list_url)
        if not r:
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        kv = parse_table_fields(soup)
        full_text = " ".join(soup.get_text(" ", strip=True).split())

        if is_menu_or_site_noise(full_text, r.url):
            continue

        remote_imgs = extract_detail_images(r.text, soup, r.url)
        if not remote_imgs:
            continue

        price, mileage, fuel, color = extract_specs(full_text, kv)
        lot_id = idx_val
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", f"wm_{idx_val}").strip("_")

        verified_imgs = download_verified_images(remote_imgs, referer=r.url, car_slug=slug, max_count=20)
        if not verified_imgs:
            continue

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
            "detail_url": r.url,
            "images": verified_imgs,
        })

    return items


def fetch_happycar():
    items = []
    resp = safe_get(HAPPYCAR_URL, referer=HAPPYCAR_URL)
    if not resp:
        return items

    soup = BeautifulSoup(resp.text, "html.parser")
    cards = soup.select("li, .item, .list-item, .car-item, tr, div[class*='car'], div[class*='list']")
    seen = set()

    for card in cards:
        raw_text = " ".join(card.get_text(" ", strip=True).split())
        if len(raw_text) < 12 or is_menu_or_site_noise(raw_text, ""):
            continue

        key = raw_text[:60]
        if key in seen:
            continue
        seen.add(key)

        detail_urls = extract_detail_urls_from_element(card, resp.url)
        chosen_detail_url = ""
        remote_imgs = []
        kv = {}

        for d_url in detail_urls:
            dr = safe_get(d_url, referer=resp.url, timeout=16, retries=2)
            if not dr:
                continue
            dsoup = BeautifulSoup(dr.text, "html.parser")
            d_text = " ".join(dsoup.get_text(" ", strip=True).split())
            if is_menu_or_site_noise(d_text, dr.url):
                continue
            d_imgs = extract_detail_images(dr.text, dsoup, dr.url)
            if d_imgs:
                chosen_detail_url = dr.url
                kv = parse_table_fields(dsoup)
                remote_imgs = d_imgs
                raw_text = f"{raw_text} {d_text[:300]}"
                break

        if not remote_imgs:
            continue

        price, mileage, fuel, color = extract_specs(raw_text, kv)
        idx_m = re.search(r"[?&]idx=(\d+)", chosen_detail_url)
        lot_id = idx_m.group(1) if idx_m else f"HC-{len(items) + 1}"
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", f"hc_{len(items) + 1}_{lot_id}").strip("_")

        verified_imgs = download_verified_images(
            remote_imgs, referer=(chosen_detail_url or resp.url), car_slug=slug, max_count=20
        )
        if not verified_imgs:
            continue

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
            "detail_url": chosen_detail_url,
            "images": verified_imgs,
        })

        if len(items) >= 15:
            break

    return items


def main():
    existing = load_existing_cars()
    wind = fetch_windmotors()
    happy = fetch_happycar()

    fresh = wind + happy

    if fresh:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(fresh, f, ensure_ascii=False, indent=2)
        wm_imgs = sum(len(x.get("images", [])) for x in wind)
        hc_imgs = sum(len(x.get("images", [])) for x in happy)
        print(
            f"Yangilandi: WindMotors={len(wind)} ({wm_imgs} yuklangan rasm), "
            f"Happycar={len(happy)} ({hc_imgs} yuklangan rasm)"
        )
    else:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
        print(f"Yangi haqiqiy mashina/rasm topilmadi, mavjud {len(existing)} ta mashina saqlab qolindi.")


if __name__ == "__main__":
    main()
