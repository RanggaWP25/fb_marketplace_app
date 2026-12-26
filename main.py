import atexit
import math
import os
import re
import shutil
import tempfile
import threading
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus

import requests
import json
from dotenv import load_dotenv

FACEBOOK_URL = (
    "https://api.apify.com/v2/acts/apify~facebook-marketplace-scraper"
    "/run-sync-get-dataset-items"
)
SELLER_URL = (
    "https://api.apify.com/v2/acts/dz_omar~facebook-marketplace-scraper"
    "/run-sync-get-dataset-items"
)
INVENTORY_URL = (
    "https://api.apify.com/v2/acts/unitbytes~facebook-marketplace-seller-scraper"
    "/run-sync-get-dataset-items"
)
MAX_PER_SELLER = 2
SELLER_LIMIT = 10
load_dotenv(Path(__file__).with_name(".env"), override=True)
TOKEN = os.getenv("APIFY_TOKEN", "").strip()
MAX_FETCH = 100
RADIUS_CHOICES = [5, 10, 20, 40, 100]
PROVINCES = {
    "Aceh": ("bandaaceh", 5.548, 95.324),
    "Sumatera Utara": ("medan", 3.595, 98.672),
    "Sumatera Barat": ("padang", -0.947, 100.417),
    "Riau": ("pekanbaru", 0.507, 101.448),
    "Kepulauan Riau": ("tanjungpinang", 0.919, 104.458),
    "Jambi": ("jambi", -1.610, 103.613),
    "Sumatera Selatan": ("palembang", -2.976, 104.775),
    "Kepulauan Bangka Belitung": ("pangkalpinang", -2.129, 106.114),
    "Bengkulu": ("bengkulu", -3.800, 102.266),
    "Lampung": ("bandarlampung", -5.397, 105.267),
    "DKI Jakarta": ("jakarta", -6.200, 106.817),
    "Banten": ("serang", -6.120, 106.150),
    "Jawa Barat": ("bandung", -6.918, 107.619),
    "Jawa Tengah": ("semarang", -6.967, 110.417),
    "DI Yogyakarta": ("yogyakarta", -7.796, 110.370),
    "Jawa Timur": ("surabaya", -7.258, 112.752),
    "Bali": ("denpasar", -8.650, 115.217),
    "Nusa Tenggara Barat": ("mataram", -8.583, 116.117),
    "Nusa Tenggara Timur": ("kupang", -10.177, 123.607),
    "Kalimantan Barat": ("pontianak", -0.026, 109.343),
    "Kalimantan Tengah": ("palangkaraya", -2.208, 113.917),
    "Kalimantan Selatan": ("banjarbaru", -3.442, 114.833),
    "Kalimantan Timur": ("samarinda", -0.502, 117.154),
    "Kalimantan Utara": ("tanjungselor", 2.838, 117.365),
    "Sulawesi Utara": ("manado", 1.475, 124.842),
    "Gorontalo": ("gorontalo", 0.544, 123.059),
    "Sulawesi Tengah": ("palu", -0.892, 119.871),
    "Sulawesi Barat": ("mamuju", -2.675, 118.889),
    "Sulawesi Selatan": ("makassar", -5.148, 119.433),
    "Sulawesi Tenggara": ("kendari", -3.999, 122.513),
    "Maluku": ("ambon", -3.655, 128.191),
    "Maluku Utara": ("sofifi", 0.737, 127.560),
    "Papua": ("jayapura", -2.533, 140.717),
    "Papua Barat": ("manokwari", -0.862, 134.062),
    "Papua Barat Daya": ("sorong", -0.876, 131.255),
    "Papua Tengah": ("nabire", -3.367, 135.483),
    "Papua Pegunungan": ("wamena", -4.095, 138.944),
    "Papua Selatan": ("merauke", -8.499, 140.405),
}
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?<!\d[.,])"
    r"(?:\+?62|0|(?<![A-Za-z])[Oo])"
    r"[ \t.\-()]*8"
    r"(?:(?:\d|[Oo](?![A-NP-Za-np-z]))|[ \t.\-()]+(?:\d|[Oo])(?=[\dOo])){7,11}"
)

PHOTO_DIR = Path(tempfile.mkdtemp(prefix="listing_photos_"))
atexit.register(shutil.rmtree, PHOTO_DIR, ignore_errors=True)
lock = threading.Lock()
state = {"listings": [], "message": "", "form": {}}

def normalize(text):
    return "".join(c for c in (text or "").lower() if c.isalnum())

def has_hidden_word(text, words):
    text = text.lower()
    return any(
        re.search(rf"(?<![a-z]){re.escape(word)}(?:nya)?(?![a-z])", text)
        for word in words
    )

def get_whatsapp(text):
    match = PHONE_PATTERN.search(unicodedata.normalize("NFKC", text))
    if not match:
        return ""
    number = re.sub(r"\D", "", match.group().replace("O", "0").replace("o", "0"))
    if number.startswith("0"):
        number = "62" + number[1:]
    return f"https://wa.me/{number}"

def get_distance(item, lat, lng):
    place = item.get("location") if isinstance(item.get("location"), dict) else {}
    try:
        lat2 = float(item.get("latitude") or place.get("latitude"))
        lng2 = float(item.get("longitude") or place.get("longitude"))
    except (TypeError, ValueError):
        return None
    a = (
        math.sin(math.radians(lat2 - lat) / 2) ** 2
        + math.cos(math.radians(lat))
        * math.cos(math.radians(lat2))
        * math.sin(math.radians(lng2 - lng) / 2) ** 2
    )
    return 6371 * 2 * math.asin(math.sqrt(a))

def fetch(url, limit, include_details=True):
    if not TOKEN:
        raise RuntimeError("APIFY_TOKEN is empty. Fill it in the .env file.")
    try:
        response = requests.post(
            FACEBOOK_URL,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "startUrls": [{"url": url}],
                "resultsLimit": limit,
                "includeListingDetails": include_details,
            },
            timeout=310,
        )
    except requests.RequestException:
        raise RuntimeError("Could not reach Apify, or the request timed out.")
    if response.status_code == 401:
        raise RuntimeError("The Apify token is invalid.")
    if not response.ok:
        raise RuntimeError(
            f"Apify returned error {response.status_code}: {response.text[:200]}"
        )
    return response.json()

def build_seller_info(seller):
    if not isinstance(seller, dict):
        return "", ""
    name = (seller.get("name") or "").strip()
    seller_id = str(seller.get("id") or "").strip()
    url = (seller.get("url") or seller.get("profileUrl") or "").strip()
    if not url and seller_id:
        if seller_id.startswith("pfbid"):
            url = f"https://www.facebook.com/profile.php?id={seller_id}"
        else:
            url = f"https://www.facebook.com/marketplace/profile/{seller_id}/"
    return name, url

def fetch_sellers_map(url, limit):
    items = fetch(url, limit, include_details=False)
    sellers = {}
    for item in items:
        item_id = str(item.get("id") or "").strip()
        seller = item.get("marketplace_listing_seller")
        if item_id and isinstance(seller, dict):
            sellers[item_id] = seller
    return sellers

def format_price(price):
    try:
        amount = int(float((price or {}).get("amount") or 0))
    except ValueError:
        return "Not stated"
    return f"IDR {amount:,}" if amount > 0 else "Not stated"

def format_date(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return ""
    return parsed.astimezone(timezone(timedelta(hours=7))).strftime(
        "%d %b %Y, %H:%M WIB"
    )

def get_listing_id(url):
    return (url or "").split("?")[0].rstrip("/").split("/")[-1]

def add_join_years(data):
    if not data:
        return
    try:
        response = requests.post(
            SELLER_URL,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "startUrls": [x["listing_url"] for x in data],
                "includeDetails": True,
            },
            timeout=310,
        )
        response.raise_for_status()
        records = response.json()
    except (requests.RequestException, ValueError) as exc:
        print("Join year lookup failed:", exc)
        return

    years = {
        str(r.get("id")): r["seller_joined_at"][:4]
        for r in records
        if r.get("seller_joined_at")
    }
    print("Join year found:", len(years), "of", len(data))

    for x in data:
        x["joined_year"] = years.get(get_listing_id(x["listing_url"]))

def count_seller_listings(listing_url, keyword):
    try:
        response = requests.post(
            INVENTORY_URL,
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={
                "start_urls": [{"url": listing_url}],
                "include_sold": False,
                "max_items_per_seller": SELLER_LIMIT,
            },
            timeout=310,
        )
        response.raise_for_status()
        titles = [
            (r.get("title") or "").lower()
            for r in response.json()[0]["active_listings"]
        ]
    except (requests.RequestException, ValueError, AttributeError,
            KeyError, IndexError, TypeError) as exc:
        print("Seller check failed:", exc)
        return None
    if not titles:
        print("No seller listings:", response.text[:300])
        return None

    words = keyword.lower().split()
    return sum(
        all(w in t for w in words) or bool(re.search(r"\b(19|20)\d{2}\b", t))
        for t in titles
    )

def filter_by_seller(data, keyword, total):
    counts, result = {}, []
    for x in data:
        if len(result) >= total:
            break
        seller_id = x["seller_id"]
        if not seller_id:
            continue
        if seller_id not in counts:
            counts[seller_id] = count_seller_listings(x["listing_url"], keyword)
            print("Seller:", x["seller_name"], "| matches:", counts[seller_id])
        count = counts[seller_id]
        if count is not None and count <= MAX_PER_SELLER:
            result.append(x)
    return result

def get_listings(keyword, province, radius, total, hidden_words):
    slug, lat, lng = PROVINCES[province]
    url = (
        f"https://www.facebook.com/marketplace/{slug}/search/"
        f"?query={quote_plus(keyword)}"
    )
    fetch_limit = min(total + 5, MAX_FETCH)
    data, seen = [], set()
    errors = []

    with ThreadPoolExecutor(max_workers=2) as pool:
        detail_future = pool.submit(fetch, url, fetch_limit, True)
        seller_future = pool.submit(fetch_sellers_map, url, fetch_limit)

        try:
            items = detail_future.result()
        except RuntimeError as exc:
            items = []
            errors.append(str(exc))

        try:
            sellers_by_id = seller_future.result()
        except RuntimeError as exc:
            sellers_by_id = {}
            errors.append(f"Seller lookup failed: {exc}")

    print(
        "URL:",
        url,
        "| details:",
        len(items),
        "| sellers matched:",
        len(sellers_by_id),
    )

    for item in items:
        link = item.get("listingUrl") or item.get("itemUrl") or ""
        listing_id = str(item.get("id") or link.rstrip("/").split("/")[-1]).strip()
        title_text = (
            item.get("listingTitle")
            or item.get("marketplace_listing_title")
            or ""
        )
        description = (item.get("description") or {}).get("text") or ""
        full_text = f"{title_text}\n{description}"
        if not link.startswith("https://") or has_hidden_word(
            full_text, hidden_words
        ):
            continue
        distance = get_distance(item, lat, lng)
        if distance is not None and distance > radius:
            continue

        price = (item.get("listingPrice") or {}).get("amount")
        keys = {("id", listing_id)}
        if normalize(title_text):
            keys.add(("title", normalize(title_text), price))
        if normalize(description):
            keys.add(("desc", normalize(description)))
        if keys & seen:
            continue
        seen.update(keys)

        seller_raw = item.get("marketplace_listing_seller") or sellers_by_id.get(
            listing_id
        )
        seller_name, seller_url = build_seller_info(seller_raw)

        data.append({
            "listing_url": link,
            "title": title_text or "Untitled",
            "description": description,
            "seller_name": seller_name,
            "seller_url": seller_url,
            "seller_id": str(seller_raw.get("id") or "") if isinstance(seller_raw, dict) else "",
            "whatsapp": get_whatsapp(full_text),
            "date": format_date(item.get("timestamp")),
            "location": (item.get("locationText") or {}).get("text") or "",
            "distance": None if distance is None else round(distance, 1),
            "price": format_price(item.get("listingPrice")),
            "photo_urls": [
                p["image"]["uri"]
                for p in item.get("listingPhotos") or []
                if (p.get("image") or {}).get("uri")
            ][:5],
        })

    add_join_years(data)
    if data and not any(x.get("joined_year") for x in data):
        errors.append("Join year lookup failed.")
    
    current_year = datetime.now(timezone(timedelta(hours=7))).year
    data = [
        x for x in data
        if x.get("joined_year") and int(x["joined_year"]) < current_year
    ]
    data = filter_by_seller(data, keyword, total)

    error = " | ".join(errors) if (errors and not data) else ""
    return data, error

def download_photo(url):
    if not url.startswith("https://"):
        return None
    try:
        response = requests.get(url, timeout=20)
        response.raise_for_status()
    except requests.RequestException:
        return None
    name = f"{uuid.uuid4().hex}.jpg"
    (PHOTO_DIR / name).write_bytes(response.content)
    return name

def clear_data():
    state["listings"] = []
    for file in PHOTO_DIR.glob("*.jpg"):
        file.unlink(missing_ok=True)

def handle_search(form):
    keyword = form.get("keyword", "").strip()
    total = form.get("total", "")
    province = form.get("province", "")
    radius = form.get("radius", "")
    radius = int(radius) if radius.isdecimal() else None
    if (
        not keyword
        or province not in PROVINCES
        or radius not in RADIUS_CHOICES
        or not total.isdecimal()
        or not 1 <= int(total) <= MAX_FETCH
    ):
        state["message"] = (
            f"Keyword, province, radius, and total data (1 to {MAX_FETCH}) are required."
        )
        return
    if not lock.acquire(blocking=False):
        state["message"] = (
            "A search is already running. Please wait, then refresh this page."
        )
        return

    try:
        state["form"] = dict(form.items())
        words = [
            w.strip().lower()
            for w in form.get("hidden", "").split(",")
            if w.strip()
        ]
        data, error = get_listings(keyword, province, radius, int(total), words)
        if data or not error:
            clear_data()
            with ThreadPoolExecutor(max_workers=8) as pool:
                for item in data:
                    names = pool.map(download_photo, item.pop("photo_urls"))
                    item["photos"] = [n for n in names if n]
            state["listings"] = data
        state["message"] = (
            error or f"Found {len(data)} of {total} requested listing(s)."
        )
    finally:
        lock.release()

def handle_reset():
    if not lock.acquire(blocking=False):
        state["message"] = "A search is still running. Reset is not available yet."
        return
    try:
        clear_data()
        state["form"] = {}
        state["message"] = "All data has been reset."
    finally:
        lock.release()

def get_page_data():
    message, state["message"] = state["message"], ""
    return {
        "listings": state["listings"],
        "message": message,
        "form": state["form"],
        "max_fetch": MAX_FETCH,
        "radius_choices": RADIUS_CHOICES,
        "provinces": PROVINCES,
    }
