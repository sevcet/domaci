import os
import json
import re
import requests
import yt_dlp
import base64
import urllib.parse
from rapidfuzz import fuzz

# =====================================================================
# KONFIGURACIJA
# =====================================================================
CHANNELS_FILE = "channels.json"
DB_FILE = "domaci_filmovi_baza.json"
XML_FILE = "domaci_filmovi.xml"

MIN_DURATION_MINUTES = 70
MIN_DURATION_SECONDS = MIN_DURATION_MINUTES * 60

TMDB_API_KEY = os.environ.get("TMDB_API_KEY")
YT_COOKIES_B64 = os.environ.get("YT_COOKIES_B64")

COOKIE_FILE = "cookies.txt"
if YT_COOKIES_B64:
    try:
        with open(COOKIE_FILE, "w", encoding="utf-8") as f:
            f.write(base64.b64decode(YT_COOKIES_B64).decode('utf-8'))
        print("✅ YouTube kolačići uspešno učitani.")
    except Exception as e:
        print(f"⚠️ Greška pri učitavanju kolačića: {e}")

# TMDB Žanrovi
TMDB_GENRES = {
    28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
    99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History",
    27: "Horror", 10402: "Music", 9648: "Mystery", 10749: "Romance", 878: "Sci-Fi",
    10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western"
}

# =====================================================================
# POMOĆNE FUNKCIJE
# =====================================================================
def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return default
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def latinize(s):
    repl = {"А": "A", "Б": "B", "В": "V", "Г": "G", "Д": "D", "Ђ": "Đ", "Е": "E", "Ж": "Ž", "З": "Z", "И": "I", "Ј": "J", "К": "K", "Л": "L", "Љ": "Lj", "М": "M", "Н": "N", "Њ": "Nj", "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "Ћ": "Ć", "У": "U", "Ф": "F", "Х": "H", "Ц": "C", "Ч": "Č", "Џ": "Dž", "Ш": "Š", "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "đ", "е": "e", "ж": "ž", "з": "z", "и": "i", "ј": "j", "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "ћ": "ć", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "č", "џ": "dž", "ш": "š"}
    for c, r in repl.items():
        s = s.replace(c, r)
    return s

def clean_title(raw: str):
    """Napredno čišćenje naslova"""
    title = raw.strip()
    
    # 1. Sklanjamo sve iza uspravne crte (|)
    if "|" in title:
        title = title.split("|")[0].strip()
        
    # 2. Sklanjamo sve iza crtice ako je dupla ili ako je neki kanal dodao na kraj
    title = re.sub(r'\s*-\s*-\s*.*$', '', title) # - - Kosutnjak
    title = re.sub(r'\s*-\s*[A-Za-z0-9\s]+$', '', title) # - Official
    
    # 3. Uklanjamo TV prefikse
    title = re.sub(r"(?i)^tv\s*serija\s*", "", title)
    title = re.sub(r"(?i)^tv\s*drama\s*", "", title)
    title = re.sub(r"(?i)^tv\s*film\s*", "", title)
    title = re.sub(r"(?i)^tv\s*", "", title)
    
    # 4. Uklanjamo nepotrebne fraze
    bad_phrases = [
        r"(?i)\b(film|domaci|domaći|serija|HD|SD|4K|prevod|sa prevodom|ceo film|cijeli film|full movie)\b", 
        r"\[.*?\]", 
        r"\(.*?\)"
    ]
    for pat in bad_phrases:
        title = re.sub(pat, " ", title)
        
    # 5. Vadimo godinu
    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", title)
    year = year_match.group(1) if year_match else ""
    
    # 6. Uklanjamo godinu iz naslova
    title = re.sub(r"\b(19\d{2}|20\d{2})\b", "", title)
    title = re.sub(r"\s+", " ", title).strip(" -")
    
    return title, year

def is_series_title(title: str) -> bool:
    """Prepoznaje da li je naslov epizoda serije"""
    patterns = [
        r"(?i)epizoda\s*\d+",
        r"(?i)ep\s*\d+",
        r"(?i)\bep\d+\b",
        r"(?i)s\d+e\d+",
        r"(?i)\d+\s*x\s*\d+"
    ]
    for pat in patterns:
        if re.search(pat, title):
            return True
    return False

def search_tmdb(title):
    if not TMDB_API_KEY:
        return None
        
    url = "https://api.themoviedb.org/3/search/movie"
    params = {"api_key": TMDB_API_KEY, "query": title, "language": "sr-RS"}
    
    try:
        r = requests.get(url, params=params, timeout=10)
        results = r.json().get("results", [])
        
        if results:
            best_match = results[0]
            if len(results) > 1:
                best_score = 0
                for res in results[:5]:
                    tmdb_title = res.get("title", "") or res.get("original_title", "")
                    score = fuzz.ratio(title.lower(), tmdb_title.lower())
                    if score > best_score:
                        best_score = score
                        best_match = res

            genre_names = [TMDB_GENRES.get(gid, "Nepoznato") for gid in best_match.get("genre_ids", [])]
            
            desc = best_match.get("overview", "").strip()
            if not desc:
                desc = "Nema opisa."
            else:
                desc = latinize(desc)

            return {
                "title": latinize(best_match.get("title", title)),
                "year": best_match.get("release_date", "")[:4] if best_match.get("release_date") else "Nedostupno",
                "description": desc,
                "genre": ", ".join(genre_names) if genre_names else "Nepoznato"
            }
    except Exception as e:
        print(f"TMDB greška: {e}")
    
    return None

# =====================================================================
# NOVO: NORMALIZACIJA URL-a (kanal ili plejlista)
# =====================================================================
def normalize_source_url(url: str):
    """
    Vraća (scan_url, is_playlist).
    - Ako je plejlista: https://www.youtube.com/playlist?list=PLxxx
    - Ako je kanal: skloni /videos sa kraja
    """
    if not url:
        return url, False
    
    # Detekcija plejliste: URL sadrži list=
    if "list=" in url:
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        list_id = params.get("list", [None])[0]
        if list_id:
            return f"https://www.youtube.com/playlist?list={list_id}", True
        # Fallback ako nema list_id (neobično)
        return url, True
    
    # Kanal
    if url.endswith("/videos"):
        url = url.replace("/videos", "")
    return url, False

# =====================================================================
# GLAVNA LOGIKA
# =====================================================================
def process_domaci_filmovi():
    db = load_json(DB_FILE, {})
    
    # --- AUTOMATSKO ČIŠĆENJE BAZE OD SERIJA ---
    initial_count = len(db)
    db = {vid: data for vid, data in db.items() if not is_series_title(data.get("title", ""))}
    if initial_count != len(db):
        print(f"🧹 Očišćeno {initial_count - len(db)} serija iz baze filmova.")

    channels = load_json(CHANNELS_FILE, [])

    print(f"Učitano {len(db)} filmova iz baze i {len(channels)} kanala/plejlisti.")

    ydl_opts = {
        'quiet': True,
        'extract_flat': True,
        'playlistend': 5000,
        'ignoreerrors': True,
        'js_runtimes': {'deno': {}},
        'remote_components': ['ejs:github'],
        'extractor_args': {'youtubetab': {'skip': ['authcheck']}}
    }
    if os.path.exists(COOKIE_FILE):
        ydl_opts['cookiefile'] = COOKIE_FILE

    for ch in channels:
        raw_url = ch.get("url")
        if not raw_url: continue
        
        # NOVO: prepoznaj da li je plejlista ili kanal
        scan_url, is_playlist = normalize_source_url(raw_url)
        label = "plejlistu" if is_playlist else "kanal"
        name = ch.get("name", scan_url)
        
        print(f"\nSkeniram {label}: {name} ({scan_url})")
        existing_streak = 0
        
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                channel_info = ydl.extract_info(scan_url, download=False)
                entries = channel_info.get('entries', []) if channel_info else []
                
                if not entries:
                    print(f"  ⚠️  Nema videa (možda je plejlista privatna ili prazna)")
                    continue
                
                print(f"  Ukupno videa: {len(entries)}")
                
                for entry in entries:
                    if not entry: continue
                    vid_id = entry.get("id")
                    if not vid_id: continue

                    # --- 3-STRIKE LOGIKA ---
                    if vid_id in db:
                        existing_streak += 1
                        print(f"  [PRESKACEM] Vec u bazi ({existing_streak}/3): {vid_id}")
                        if existing_streak >= 3:
                            print("  -> Pronađena 3 uzastopna videa iz baze. Preskačem ostatak.")
                            break
                        continue
                    else:
                        existing_streak = 0

                    vid_url = f"https://www.youtube.com/watch?v={vid_id}"
                    
                    try:
                        vid_opts = {
                            'quiet': True, 
                            'skip_download': True,
                            'js_runtimes': {'deno': {}},
                            'remote_components': ['ejs:github'],
                            'extractor_args': {'youtubetab': {'skip': ['authcheck']}}
                        }
                        if os.path.exists(COOKIE_FILE): 
                            vid_opts['cookiefile'] = COOKIE_FILE
                            
                        with yt_dlp.YoutubeDL(vid_opts) as ydl_vid:
                            info = ydl_vid.extract_info(vid_url, download=False)
                            if not info: continue
                            
                            raw_title = info.get("title", "")
                            
                            # 1. PRESKACEMO SERIJE
                            if is_series_title(raw_title):
                                print(f"  [SERIJA] Preskačem: {raw_title}")
                                continue
                            
                            # 2. PROVERA DUŽINE
                            duration = info.get("duration", 0) or 0
                            if duration < MIN_DURATION_SECONDS:
                                print(f"  [ODBIJENO] Prekratko ({duration//60} min): {raw_title}")
                                continue
                            
                            # 3. PROVERA EMBED-a
                            if not info.get("playable_in_embed", True):
                                print(f"  [ODBIJENO] Zabranjen embed: {raw_title}")
                                continue
                            
                            # 4. OBRADA NASLOVA I TMDB
                            clean_t, year_hint = clean_title(raw_title)
                            
                            print(f"  [FILM] {clean_t} ({duration//60} min) - Tražim TMDB...")
                            tmdb_data = search_tmdb(clean_t)
                            
                            final_title = tmdb_data["title"] if tmdb_data else clean_t
                            final_year = tmdb_data["year"] if tmdb_data else (year_hint or "Nedostupno")
                            final_desc = tmdb_data["description"] if tmdb_data else "Nema opisa."
                            final_genre = tmdb_data["genre"] if tmdb_data else "Domaći film"
                            
                            db[vid_id] = {
                                "video_id": vid_id,
                                "title": final_title,
                                "year": final_year,
                                "genre": final_genre,
                                "description": final_desc,
                                "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg",
                                "duration": duration,
                                "view_count": info.get("view_count", 0),
                                "channel_id": info.get("channel_id", ""),
                                "channel_title": info.get("channel", ""),
                                "type": "film"
                            }
                    except Exception as e:
                        print(f"    Greška pri analizi videa {vid_id}: {e}")
        except Exception as e:
            print(f"Greška na {label}u {scan_url}: {e}")

    save_json(DB_FILE, db)
    print(f"\nUkupno filmova u bazi: {len(db)}")

    # =====================================================================
    # GENERISANJE XML-a
    # =====================================================================
    print("Generišem XML...")
    movies_sorted = sorted(
        [m for m in db.values() if not is_series_title(m.get("title", ""))], 
        key=lambda m: m.get("view_count", 0), 
        reverse=True
    )
    
    xml_lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<category name="Domaci filmovi">']
    
    for m in movies_sorted:
        xml_lines.append("  <movie>")
        xml_lines.append(f"    <title>{m.get('title', '')}</title>")
        xml_lines.append(f"    <year>{m.get('year', '')}</year>")
        xml_lines.append(f"    <genre>{m.get('genre', '')}</genre>")
        xml_lines.append(f"    <type>film</type>")
        xml_lines.append(f"    <description>{m.get('description', '')}</description>")
        xml_lines.append(f"    <imageUrl>{m.get('imageUrl', '')}</imageUrl>")
        xml_lines.append(f"    <videoId>{m.get('video_id', '')}</videoId>")
        xml_lines.append("  </movie>")
        xml_lines.append("")
        
    xml_lines.append("</category>")
    
    with open(XML_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(xml_lines))
        
    print(f"✅ Uspešno generisan {XML_FILE} sa {len(movies_sorted)} filmova!")

if __name__ == "__main__":
    process_domaci_filmovi()
