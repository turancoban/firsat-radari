import os
import json
import time
import re
import hashlib
import requests
from google import genai
from google.genai import types
from supabase import create_client, Client
from google_play_scraper import app as gp_app, search as gp_search

# --- AYARLAR VE GİZLİ ANAHTARLAR ---
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
client = genai.Client(api_key=GEMINI_API_KEY)

GEMINI_MODEL = "models/gemini-3.5-flash-lite"
COUNTRIES = ["us", "gb", "ca", "au", "de", "fr", "nl", "jp", "kr", "tr"]
LIMIT_PER_BUCKET = 3  # Her ülkeden: 3 iOS App + 3 iOS Game + 3 GP App + 3 GP Game

BIG_BRANDS = {
    "google", "meta", "facebook", "instagram", "whatsapp", "threads", "tiktok",
    "bytedance", "snapchat", "snap", "twitter", "x corp", "youtube", "netflix",
    "disney", "spotify", "amazon", "apple", "microsoft", "openai", "chatgpt",
    "anthropic", "claude", "uber", "lyft", "doordash", "airbnb", "booking",
    "paypal", "stripe", "coinbase", "binance", "robinhood", "telegram", "discord",
    "zoom", "slack", "notion", "canva", "adobe", "capcut", "temu", "shein",
    "aliexpress", "trendyol", "hepsiburada", "getir", "yemeksepeti", "sahibinden",
    "roblox", "supercell", "king", "zynga", "electronic arts", "ea", "activision",
    "tencent", "mihoyo", "hoyoverse", "epic games", "nintendo", "playstation",
    "sony", "ubisoft", "take-two", "bandai", "konami", "square enix", "gameloft",
    "miniclip", "voodoo", "saygames", "azur games", "dream games", "peak games",
    "linkedin", "reddit", "pinterest", "twitch", "shazam", "duolingo", "tinder",
    "bumble", "hinge", "strava", "myfitnesspal", "calm", "headspace"
}

COUNTRY_LABELS = {
    "us": "ABD", "gb": "İngiltere", "ca": "Kanada", "au": "Avustralya",
    "de": "Almanya", "fr": "Fransa", "nl": "Hollanda", "jp": "Japonya",
    "kr": "Güney Kore", "tr": "Türkiye"
}

GP_APP_QUERIES = {
    "us": "productivity habit tracker ai",
    "gb": "finance budget habit tracker",
    "ca": "utility planner scanner",
    "au": "fitness meal planner habit",
    "de": "haushalt planung produktivitat",
    "fr": "organisation budget habitudes",
    "nl": "planning budget gewoontes",
    "jp": "家計簿 タスク管理 AI",
    "kr": "일정관리 가계부 습관",
    "tr": "verimlilik bütçe alışkanlık takip"
}

GP_GAME_QUERIES = {
    "us": "indie puzzle casual game",
    "gb": "puzzle merge casual game",
    "ca": "arcade trivia puzzle game",
    "au": "idle merge puzzle game",
    "de": "rätsel casual spiel",
    "fr": "puzzle jeu de mots casual",
    "nl": "puzzel casual spel",
    "jp": "パズル カジュアル ゲーム",
    "kr": "퍼즐 캐주얼 게임",
    "tr": "zeka bulmaca kelime oyunu"
}


def normalize_name(name: str) -> str:
    if not name:
        return ""
    base = re.split(r"[:\-–|]", name)[0]
    return re.sub(r"[^a-z0-9ğüşıöç]", "", base.lower()).strip()


def make_external_id(country: str, platform: str, name: str) -> str:
    slug = normalize_name(name)[:24] or "app"
    h = hashlib.md5(f"{country}|{platform}|{name}".encode("utf-8")).hexdigest()[:6]
    return f"{country}-{slug}-{h}"


def is_big_brand(app_name: str, developer: str) -> bool:
    combined = f"{app_name} {developer}".lower()
    return any(brand in combined for brand in BIG_BRANDS)


def safe_get_attr(obj, key, default=""):
    """dict veya list dönen eski RSS alanlarını güvenle okur."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    if isinstance(obj, list) and len(obj) > 0 and isinstance(obj[0], dict):
        return obj[0].get(key, default)
    return default


def fetch_itunes_rss(country: str, feed_type: str, limit: int = 3) -> list[dict]:
    results = []
    if feed_type == "apps":
        url = f"https://rss.applemarketingtools.com/api/v2/{country}/apps/top-free/30/apps.json"
    else:
        url = f"https://rss.applemarketingtools.com/api/v2/{country}/apps/top-free/30/games.json"

    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code != 200:
            # Yedek eski iTunes RSS endpoint (games için genre=6014)
            genre_path = "/genre=6014" if feed_type == "games" else ""
            fallback_url = f"https://itunes.apple.com/{country}/rss/topfreeapplications/limit=30{genre_path}/json"
            resp = requests.get(fallback_url, timeout=15)
            resp.raise_for_status()
            entries = resp.json().get("feed", {}).get("entry", [])
            if isinstance(entries, dict):
                entries = [entries]
            for e in entries:
                if not isinstance(e, dict):
                    continue
                name = safe_get_attr(e.get("im:name"), "label", "")
                dev = safe_get_attr(e.get("im:artist"), "label", "")
                if not name or is_big_brand(name, dev):
                    continue
                cat_obj = e.get("category", {})
                cat_attrs = safe_get_attr(cat_obj, "attributes", {})
                category = safe_get_attr(cat_attrs, "label", "Oyun" if feed_type == "games" else "Uygulama")
                link_obj = e.get("link", {})
                link_attrs = safe_get_attr(link_obj, "attributes", {})
                store_url = safe_get_attr(link_attrs, "href", "")
                summary = safe_get_attr(e.get("summary"), "label", "")

                results.append({
                    "name": name,
                    "developer": dev,
                    "category": category,
                    "description": summary[:500] if summary else f"{name} - yükselen iOS {'oyunu' if feed_type == 'games' else 'uygulaması'}.",
                    "store_url": store_url,
                    "platform": "iOS",
                    "type": "Oyun" if feed_type == "games" else "Uygulama",
                    "country": country,
                    "rating": 4.5,
                })
                if len(results) >= limit:
                    break
            return results

        items = resp.json().get("feed", {}).get("results", [])
        for item in items:
            name = item.get("name", "")
            dev = item.get("artistName", "")
            if not name or is_big_brand(name, dev):
                continue
            genres = [g.get("name", "") for g in item.get("genres", []) if isinstance(g, dict) and g.get("name")]
            category = genres[0] if genres else ("Oyun" if feed_type == "games" else "Uygulama")
            results.append({
                "name": name,
                "developer": dev,
                "category": category,
                "description": f"{name} ({category}) - {dev} tarafından geliştirilen yükselen iOS {'oyunu' if feed_type == 'games' else 'uygulaması'}.",
                "store_url": item.get("url", ""),
                "platform": "iOS",
                "type": "Oyun" if feed_type == "games" else "Uygulama",
                "country": country,
                "rating": 4.5,
            })
            if len(results) >= limit:
                break
    except Exception as e:
        print(f"  [iOS HATASI] {country.upper()} ({feed_type}): {e}")
    return results


def fetch_google_play(country: str, feed_type: str, limit: int = 3) -> list[dict]:
    results = []
    lang_map = {"tr": "tr", "jp": "ja", "kr": "ko", "de": "de", "fr": "fr", "nl": "nl"}
    lang = lang_map.get(country, "en")
    query = GP_GAME_QUERIES.get(country, "casual puzzle game") if feed_type == "games" else GP_APP_QUERIES.get(country, "productivity utility app")

    try:
        items = gp_search(query, lang=lang, country=country, n_hits=20)
        for item in items:
            name = item.get("title", "")
            dev = item.get("developer", "")
            app_id = item.get("appId", "")
            if not name or not app_id or is_big_brand(name, dev):
                continue

            desc = item.get("description", "") or ""
            genre = item.get("genre", "") or ("Oyun" if feed_type == "games" else "Uygulama")
            score_val = item.get("score") or 4.3
            if len(desc) < 40:
                try:
                    detail = gp_app(app_id, lang=lang, country=country)
                    desc = detail.get("summary") or detail.get("description", "")
                    genre = detail.get("genre", genre)
                    score_val = detail.get("score") or score_val
                except Exception:
                    pass

            results.append({
                "name": name,
                "developer": dev,
                "category": genre,
                "description": desc[:500].replace("\n", " "),
                "store_url": f"https://play.google.com/store/apps/details?id={app_id}&gl={country}",
                "platform": "Android",
                "type": "Oyun" if feed_type == "games" else "Uygulama",
                "country": country,
                "rating": round(float(score_val), 1) if score_val else 4.3,
            })
            if len(results) >= limit:
                break
        time.sleep(0.8)
    except Exception as e:
        print(f"  [GP HATASI] {country.upper()} ({feed_type}): {e}")
    return results


def deduplicate_candidates(candidates: list[dict]) -> list[dict]:
    seen_names: dict[str, dict] = {}
    unique_list: list[dict] = []

    for c in candidates:
        key = normalize_name(c["name"])
        if not key:
            continue
        if key in seen_names:
            existing = seen_names[key]
            if existing.get("platform") != c.get("platform") and "iOS & Android" not in existing.get("platform", ""):
                existing["platform"] = "iOS & Android"
            if len(c.get("description", "")) > len(existing.get("description", "")):
                existing["description"] = c["description"]
            continue
        seen_names[key] = c
        unique_list.append(c)
    return unique_list


def analyze_with_gemini(candidate: dict) -> dict | None:
    country_label = COUNTRY_LABELS.get(candidate["country"], candidate["country"].upper())
    prompt = f"""
Sen bir mobil uygulama ve mikro-SaaS pazar analistisin. Aşağıdaki {candidate['type'].lower()} adayını solo geliştirici gözüyle değerlendir.

Ad: {candidate['name']}
Platform: {candidate['platform']}
Tür: {candidate['type']}
Kategori: {candidate['category']}
Ülke: {country_label} ({candidate['country'].upper()})
Özet: {candidate['description']}

Sadece geçerli bir JSON objesi döndür (markdown kod bloğu olmadan). JSON alanları:
{{
  "icon": "Tek bir uygun emoji (ör. 🚀, 🎯, 🎮, 💰, 🧠)",
  "category": "{candidate['category']}",
  "score": 1-100 arası tam sayı fırsat puanı,
  "growth": 10-300 arası tam sayı tahmini aylık büyüme yüzdesi,
  "clones": 1-50 arası tam sayı tahmini rakip/klon sayısı,
  "difficulty": "Düşük | Orta | Yüksek",
  "revenue": "Tahmini aylık gelir potansiyeli (ör. $2K-$8K/ay)",
  "summary": "Ne işe yaradığını anlatan 1-2 cümlelik net Türkçe özet",
  "spark": [12, 18, 25, 31, 40, 52, 68],
  "why_opportunity": "Neden şu an iyi bir niş fırsat olduğunu ve nasıl farklılaştırılabileceğini anlatan 2 cümle Türkçe",
  "complaints": ["Kullanıcı şikayeti 1", "Kullanıcı şikayeti 2", "Kullanıcı şikayeti 3"],
  "roadmap": ["1. Hafta: ...", "2. Hafta: ...", "3. Hafta: ..."]
}}
"""

    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.4,
                ),
            )
            raw_text = (response.text or "").strip()
            raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE).strip()
            return json.loads(raw_text)
        except Exception as e:
            err_str = str(e)
            is_retryable = any(code in err_str for code in ["503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "overloaded"])
            if is_retryable and attempt < max_retries:
                wait_sec = 4 * (2 ** (attempt - 1))
                print(f"    [RETRY {attempt}/{max_retries}] {candidate['name']} için {wait_sec}s bekleniyor...")
                time.sleep(wait_sec)
            else:
                print(f"    [GEMINI HATASI] {candidate['name']}: {err_str[:120]}")
                return None
    return None


def main():
    print("=== Fırsat Radarı Scraper v3.1 Başlatıldı ===")
    all_candidates: list[dict] = []

    for country in COUNTRIES:
        print(f"\n[{country.upper()}] Veriler çekiliyor...")
        ios_apps = fetch_itunes_rss(country, "apps", LIMIT_PER_BUCKET)
        ios_games = fetch_itunes_rss(country, "games", LIMIT_PER_BUCKET)
        gp_apps = fetch_google_play(country, "apps", LIMIT_PER_BUCKET)
        gp_games = fetch_google_play(country, "games", LIMIT_PER_BUCKET)
        print(f"  -> iOS App: {len(ios_apps)}, iOS Game: {len(ios_games)}, GP App: {len(gp_apps)}, GP Game: {len(gp_games)}")
        all_candidates.extend(ios_apps + ios_games + gp_apps + gp_games)
        time.sleep(0.5)

    unique_candidates = deduplicate_candidates(all_candidates)
    print(f"\nToplam aday: {len(all_candidates)} | Tekilleştirilmiş aday: {len(unique_candidates)}")

    saved_count = 0
    failed_count = 0

    for idx, candidate in enumerate(unique_candidates, start=1):
        print(f"\n[{idx}/{len(unique_candidates)}] Analiz: {candidate['name']} ({candidate['country'].upper()} | {candidate['platform']} | {candidate['type']})")
        analysis = analyze_with_gemini(candidate)
        if not analysis:
            failed_count += 1
            continue

        record = {
            "external_id": make_external_id(candidate["country"], candidate["platform"], candidate["name"]),
            "name": candidate["name"],
            "icon": analysis.get("icon", "🚀"),
            "type": candidate["type"],
            "category": analysis.get("category", candidate["category"]),
            "platform": candidate["platform"],
            "score": int(analysis.get("score", 70)),
            "growth": int(analysis.get("growth", 45)),
            "rating": float(candidate.get("rating", 4.4)),
            "clones": int(analysis.get("clones", 5)),
            "difficulty": analysis.get("difficulty", "Orta"),
            "revenue": analysis.get("revenue", "$1K-$5K/ay"),
            "summary": analysis.get("summary", ""),
            "spark": analysis.get("spark", [20, 28, 35, 42, 50, 62, 74]),
            "why_opportunity": analysis.get("why_opportunity", ""),
            "complaints": analysis.get("complaints", []),
            "roadmap": analysis.get("roadmap", []),
            "store_url": candidate["store_url"],
            "country": candidate["country"],
        }

        try:
            supabase.table("opportunities").insert(record).execute()
            saved_count += 1
            print(f"  [KAYDEDİLDİ] {record['name']} -> Puan: {record['score']} | Platform: {record['platform']}")
        except Exception as e:
            failed_count += 1
            print(f"  [SUPABASE HATASI] {record['name']}: {e}")

        time.sleep(2.0)

    print(f"\n=== Tamamlandı! Kaydedilen: {saved_count} | Hata: {failed_count} ===")


if __name__ == "__main__":
    main()
