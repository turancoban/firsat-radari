import os
import json
import re
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

def clean_url(u):
    u = u.strip()
    m = re.search(r"https?://[^\s\]\)]+", u)
    return m.group(0).rstrip("/") if m else u.rstrip("/")

SUPABASE_URL = clean_url(os.environ["SUPABASE_URL"])
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"].strip()
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()

# En iyi 10 mobil pazar (Apple RSS ülke kodları)
COUNTRIES = [
    ("us", "ABD"),
    ("gb", "İngiltere"),
    ("ca", "Kanada"),
    ("au", "Avustralya"),
    ("de", "Almanya"),
    ("fr", "Fransa"),
    ("nl", "Hollanda"),
    ("jp", "Japonya"),
    ("kr", "Güney Kore"),
    ("tr", "Türkiye"),
]

BIG_BRANDS = (
    "chatgpt", "claude", "tiktok", "instagram", "facebook", "meta", "whatsapp",
    "youtube", "netflix", "spotify", "google", "amazon", "uber", "snapchat",
    "telegram", "discord", "twitter", "threads", "temu", "shein", "capcut",
    "microsoft", "apple", "cash app", "paypal", "venmo", "doordash", "roblox",
    "binance", "revolut", "paypal", "aliexpress", "trendyol", "hepsiburada",
    "yemeksepeti", "getir", "e-devlet", "garanti", "akbank", "ziraat", "enpara"
)

def fetch_json(url, headers=None, data=None, method="GET", retries=2):
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            if e.code == 503 and attempt < retries - 1:
                print(f"503 yoğunluk algılandı, 8 sn beklenip tekrar deneniyor...")
                time.sleep(8)
                continue
            raise RuntimeError(f"HTTP {e.code}: {err_body}")

def get_available_gemini_model():
    url = "ht" + "tps://" + f"generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    data = fetch_json(url)
    banned = ("tts", "image", "audio", "embedding", "imagen", "veo", "aqa")
    models = [
        m["name"] for m in data.get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
        and not any(b in m["name"].lower() for b in banned)
    ]
    for pref in ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.0-flash", "gemini-2.5-flash"]:
        for m in models:
            if m.endswith(pref):
                return m
    for pref in ["flash", "pro"]:
        for m in models:
            if pref in m.lower():
                return m
    if models:
        return models[0]
    raise RuntimeError("Hesapta uygun metin Gemini modeli bulunamadı.")

def analyze_with_gemini(app_name, category, country_name, model_name):
    prompt = f"""
    {country_name} App Store'da yükselen '{app_name}' (Kategori: {category}) uygulaması için bağımsız bir geliştiricinin klon/iyileştirme fırsatını niş açıdan analiz et.
    Sadece geçerli bir JSON nesnesi döndür (markdown veya ```json kullanma):
    {{
      "type": "Uygulama",
      "score": 82,
      "growth": 240,
      "rating": 3.8,
      "clones": 2,
      "difficulty": "Kolay",
      "revenue": "Abonelik",
      "summary": "Tek cümlelik Türkçe özet.",
      "why_opportunity": "Neden şimdi fırsat olduğunu anlatan 2 cümlelik Türkçe analiz.",
      "complaints": [
        {{"pct": 45, "label": "Olası temel kullanıcı şikayeti 1"}},
        {{"pct": 35, "label": "Olası temel kullanıcı şikayeti 2"}},
        {{"pct": 20, "label": "Olası temel kullanıcı şikayeti 3"}}
      ],
      "roadmap": [
        "MVP için 1. iyileştirme adımı",
        "MVP için 2. iyileştirme adımı",
        "MVP için 3. iyileştirme adımı"
      ]
    }}
    """
    url = "ht" + "tps://" + f"[generativelanguage.googleapis.com/v1beta/](https://generativelanguage.googleapis.com/v1beta/){model_name}:generateContent?key={GEMINI_API_KEY}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"}
    }).encode("utf-8")
    res = fetch_json(url, headers={"Content-Type": "application/json"}, data=payload, method="POST")
    text = res["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)

def upsert_to_supabase(record):
    url = f"{SUPABASE_URL}/rest/v1/opportunities?on_conflict=external_id"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates"
    }
    data = json.dumps(record).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Supabase HTTP {e.code}: {err_body}")

def main():
    print(f"Supabase URL: {SUPABASE_URL}")
    model_name = get_available_gemini_model()
    print(f"Kullanılan Gemini modeli: {model_name}")

    for code, cname in COUNTRIES:
        rss_url = f"[https://rss.applemarketingtools.com/api/v2/](https://rss.applemarketingtools.com/api/v2/){code}/apps/top-free/40/apps.json"
        print(f"\n--- {cname} ({code.upper()}) taranıyor ---")
        try:
            rss = fetch_json(rss_url)
            results = rss.get("feed", {}).get("results", [])
        except Exception as e:
            print(f"RSS hatası ({code}): {e}")
            continue

        picked = 0
        for app in results:
            name = app.get("name", "Bilinmeyen Uygulama")
            name_low = name.lower()
            if any(b in name_low for b in BIG_BRANDS):
                continue

            app_id = app.get("id")
            genres = app.get("genres", [])
            category = genres[0].get("name", "Genel") if genres else "Genel"
            store_url = app.get("url", "")
            external_id = f"ios-{code}-{app_id}"

            print(f"Analiz ediliyor [{code.upper()}]: {name} ({category})")
            try:
                ai = analyze_with_gemini(name, category, cname, model_name)
                record = {
                    "external_id": external_id,
                    "name": name,
                    "icon": "📱",
                    "type": ai.get("type", "Uygulama"),
                    "category": category,
                    "platform": "iOS",
                    "country": code,
                    "score": int(ai.get("score", 75)),
                    "growth": int(ai.get("growth", 150)),
                    "rating": float(ai.get("rating", 4.0)),
                    "clones": int(ai.get("clones", 2)),
                    "difficulty": ai.get("difficulty", "Orta"),
                    "revenue": ai.get("revenue", "Abonelik"),
                    "summary": ai.get("summary", ""),
                    "spark": [15, 22, 30, 45, 62, 78, 90],
                    "why_opportunity": ai.get("why_opportunity", ""),
                    "complaints": ai.get("complaints", []),
                    "roadmap": ai.get("roadmap", []),
                    "store_url": store_url,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }
                status = upsert_to_supabase(record)
                print(f"Supabase kayıt başarılı ({status}): [{code.upper()}] {name}")
                picked += 1
                time.sleep(1.5)
            except Exception as e:
                print(f"Hata ({name}): {e}")

            if picked >= 2:  # Ülke başı günde 2 niş uygulama (toplam ~20)
                break

if __name__ == "__main__":
    main()
