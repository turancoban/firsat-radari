import os
import json
import time
import re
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

# Model adı (daha önceki çalışan kurulumuna uygun)
GEMINI_MODEL = "models/gemini-3.5-flash-lite"

COUNTRIES = ["us", "gb", "ca", "au", "de", "fr", "nl", "jp", "kr", "tr"]

# Her ülkeden çekilecek limitler
LIMIT_PER_BUCKET = 3  # 3 iOS App + 3 iOS Game + 3 GP App + 3 GP Game

# Dev markalar filtresi (küçük harf)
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

# Google Play keşif sorguları (ücretsiz popüler niş/yükselen uygulamalar için)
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
    """Tekilleştirme için uygulama adını sadeleştirir."""
    if not name:
        return ""
    base = re.split(r"[:\-–|]", name)[0]
    cleaned = re.sub(r"[^a-z0-9ğüşıöç]", "", base.lower())
    return cleaned.strip()


def is_big_brand(app_name: str, developer: str) -> bool:
    combined = f"{app_name} {developer}".lower()
    for brand in BIG_BRANDS:
        if brand in combined:
            return True
    return False


def fetch_itunes_rss(country: str, feed_type: str, limit: int = 3) -> list[dict]:
    """
    iTunes Marketing Tools RSS beslemesinden uygulama/oyun çeker.
    feed_type: 'apps' veya 'games'
    """
    results = []
    if feed_type == "apps":
        url = f"https://rss.applemarketingtools.com/api/v2/{country}/apps/top-free/30/apps.json"
    else:
        url = f"https://rss.applemarketingtools.com/api/v2/{country}/apps/top-free/30/games.json"

    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code != 200:
            # Yedek eski iTunes RSS endpoint
            genre_id = "6014" if feed_type == "games" else ""
            genre_path = f"/genre={genre_id}" if genre_id else ""
            fallback_url = f"https://itunes.apple.com/{country}/rss/topfreeapplications/limit=30{genre_path}/json"
            resp = requests.get(fallback_url, timeout=15)
            resp.raise_for_status()
            entries = resp.json().get("feed", {}).get("entry", [])
            for e in entries:
                name = e.get("im:name", {}).get("label", "")
                dev = e.get("im:artist", {}).get("label", "")
                if not name or is_big_brand(name, dev):
                    continue
                results.append({
                    "name": name,
                    "developer": dev,
                    "category": e.get("category", {}).get("attributes", {}).get("label", "Genel"),
                    "description": e.get("summary", {}).get("label", "")[:500],
                    "store_url": e.get("link", {}).get("attributes", {}).get("href", ""),
                    "platform": "iOS",
                    "type": "Oyun" if feed_type == "games" else "Uygulama",
                    "country": country,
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
            genres = [g.get("name", "") for g in item.get("genres", []) if g.get("name")]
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
            })
            if len(results) >= limit:
                break
    except Exception as e:
        print(f"  [iOS HATASI] {country.upper()} ({feed_type}): {e}")
    return results


def fetch_google_play(country: str, feed_type: str, limit: int = 3) -> list[dict]:
    """google-play-scraper ile ülke bazlı uygulama veya oyun çeker."""
    results = []
    lang = "tr" if country == "tr" else ("ja" if country == "jp" else ("ko" if country == "kr" else ("de" if country == "de" else ("fr" if country == "fr" else ("nl" if country == "nl" else "en")))))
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
            # Açıklama boşsa detay çekmeyi dene
            if len(desc) < 40:
                try:
                    detail = gp_app(app_id, lang=lang, country=country)
                    desc = detail.get("summary") or detail.get("description", "")
                    genre = detail.get("genre", genre)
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
            })
            if len(results) >= limit:
                break
        time.sleep(0.8)  # Google Play rate-limit nezaketi
    except Exception as e:
        print(f"  [GP HATASI] {country.upper()} ({feed_type}): {e}")
    return results


def deduplicate_candidates(candidates: list[dict]) -> list[dict]:
    """
    Aynı uygulama/oyun hem App Store hem Google Play'de varsa tekilleştirir
    ve platform bilgisini 'iOS & Android' olarak birleştirir.
    """
    seen_names: dict[str, dict] = {}
    unique_list: list[dict] = []

    for c in candidates:
        key = normalize_name(c["name"])
        if not key:
            continue

        if key in seen_names:
            existing = seen_names[key]
            existing_plat = existing.get("platform", "")
            new_plat = c.get("platform", "")
            if existing_plat != new_plat and "iOS & Android" not in existing_plat:
                existing["platform"] = "iOS & Android"
            # Daha uzun açıklama varsa güncelle
            if len(c.get("description", "")) > len(existing.get("description", "")):
                existing["description"] = c["description"]
            continue

        seen_names[key] = c
        unique_list.append(c)

    return unique_list


def analyze_with_gemini(candidate: dict) -> dict | None:
    """Gemini API ile fırsat analizi yapar (503 retry ve bekleme süreli)."""
    country_label = COUNTRY_LABELS.get(candidate["country"], candidate["country"].upper())
    prompt = f"""
Sen bir mobil uygulama ve mikro-SaaS pazar analistisin. Aşağıdaki yükselen {candidate['type'].lower()} adayını Türkiye pazarı ve global indie geliştirici gözüyle değerlendir.

Ad: {candidate['name']}
Platform: {candidate['platform']}
Tür: {candidate['type']}
Kategori: {candidate['category']}
Ülke: {country_label} ({candidate['country'].upper()})
Geliştirici: {candidate['developer']}
Özet: {candidate['description']}

Sadece geçerli bir JSON objesi döndür (markdown kod bloğu olmadan). JSON alanları:
{{
  "app_name": "{candidate['name']}",
  "category": "{candidate['category']}",
  "summary": "Ne işe yaradığını anlatan 1-2 cümlelik net Türkçe özet",
  "why_trending": "Neden şu an ilgi gördüğüne dair 1-2 cümlelik Türkçe analiz",
  "clone_opportunity": "Bir solo geliştirici bu fikri nasıl farklılaştırıp daha iyi/niş bir versiyonunu yapabilir? (2 cümle Türkçe)",
  "monetization": "Önerilen gelir modeli (ör. Freemium + Haftalık Abonelik, Reklam + IAP vb.)",
  "difficulty": "Düşük | Orta | Yüksek",
  "score": 1 ile 100 arasında tam sayı fırsat puanı,
  "mvp_prompt": "Bu uygulamanın MVP'sini Lovable/Bolt/Cursor'da kurmak için kısa, net Türkçe prompt"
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
                wait_sec = 4 * (2 ** (attempt - 1))  # 4s -> 8s -> 16s
                print(f"    [RETRY {attempt}/{max_retries}] {candidate['name']} için {wait_sec}s bekleniyor... ({err_str[:80]})")
                time.sleep(wait_sec)
            else:
                print(f"    [GEMINI HATASI] {candidate['name']}: {err_str[:120]}")
                return None
    return None


def main():
    print("=== Fırsat Radarı Scraper v3 Başlatıldı ===")
    all_candidates: list[dict] = []

    for country in COUNTRIES:
        print(f"\n[{country.upper()}] Veriler çekiliyor...")
        ios_apps = fetch_itunes_rss(country, "apps", LIMIT_PER_BUCKET)
        ios_games = fetch_itunes_rss(country, "games", LIMIT_PER_BUCKET)
        gp_apps = fetch_google_play(country, "apps", LIMIT_PER_BUCKET)
        gp_games = fetch_google_play(country, "games", LIMIT_PER_BUCKET)

        country_total = ios_apps + ios_games + gp_apps + gp_games
        print(f"  -> iOS App: {len(ios_apps)}, iOS Game: {len(ios_games)}, GP App: {len(gp_apps)}, GP Game: {len(gp_games)}")
        all_candidates.extend(country_total)
        time.sleep(0.5)

    # App Store & Google Play ortak olanları tekilleştir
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
            "app_name": analysis.get("app_name", candidate["name"]),
            "category": analysis.get("category", candidate["category"]),
            "platform": candidate["platform"],
            "country": candidate["country"],
            "store_url": candidate["store_url"],
            "summary": analysis.get("summary", ""),
            "why_trending": analysis.get("why_trending", ""),
            "clone_opportunity": analysis.get("clone_opportunity", ""),
            "monetization": analysis.get("monetization", ""),
            "difficulty": analysis.get("difficulty", "Orta"),
            "score": int(analysis.get("score", 70)),
            "mvp_prompt": analysis.get("mvp_prompt", ""),
        }

        try:
            supabase.table("opportunities").insert(record).execute()
            saved_count += 1
            print(f"  [KAYDEDİLDİ] {record['app_name']} -> Puan: {record['score']} | Platform: {record['platform']}")
        except Exception as e:
            failed_count += 1
            print(f"  [SUPABASE HATASI] {record['app_name']}: {e}")

        # Gemini ücretsiz katman rate-limit koruması
        time.sleep(1.5)

    print(f"\n=== Tamamlandı! Kaydedilen: {saved_count} | Hata: {failed_count} ===")


if __name__ == "__main__":
    main()
