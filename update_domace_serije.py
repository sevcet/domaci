import os
import json
import re
import requests
import yt_dlp
import base64
import time
import urllib.parse
from rapidfuzz import fuzz

# =====================================================================
# KONFIGURACIJA
# =====================================================================
CHANNELS_FILE = "channels.json"
MOVIES_DB = "domaci_filmovi_baza.json"
SERIES_DB = "domace_serije_baza.json"
PROCESSED_FILE = "domace_serije_processed.json" 
XML_FILE = "domace_serije.xml"

MIN_DURATION_SERIES = 15 * 60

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

TMDB_GENRES = {
    10759: "Action & Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
    99: "Documentary", 18: "Drama", 10751: "Family", 10762: "Kids", 9648: "Mystery",
    10763: "News", 10764: "Reality", 10765: "Sci-Fi & Fantasy", 10766: "Soap",
    10767: "Talk", 10768: "War & Politics", 37: "Western"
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

def extract_series_info(raw_title: str):
    """Potpuno nova, poboljšana funkcija za čišćenje naslova."""
    t = raw_title.replace("–", "-").strip()
    season, episode = 1, 1
    
    # 1. Pronalazimo Sezonu
    m_season = re.search(r'(?i)(?:sezona|season|s)\s*(\d+)', t)
    if m_season: season = int(m_season.group(1))
    
    # 2. Pronalazimo Epizodu
    m_episode = re.search(r'(?i)(?:epizoda|episode|ep\s*|e\s*)\s*(\d+)', t)
    if m_episode: 
        episode = int(m_episode.group(1))
    else:
        m_x = re.search(r'\b(\d+)\s*x\s*(\d+)\b', t, flags=re.I)
        if m_x:
            season = int(m_x.group(1))
            episode = int(m_x.group(2))
            
    # 3. Ciscenje imena serije
    base = t
    
    # Skidamo sve posle dvostruke kose crte (//)
    if "//" in base:
        base = base.split("//")[0].strip()
        
    # Skidamo sve posle uspravne crte (|)
    if "|" in base:
        base = base.split("|")[0].strip()
        
    # Skidamo sve posle obicne crtice (-)
    if " - " in base:
        parts = base.split(" - ")
        if len(parts[0].strip()) > 2: # Ako je deo pre crtice smislen
            base = parts[0].strip()
            
    # Ako je ostala rec Epizoda/Sezona u imenu, seci tu
    match = re.search(r'(?i)(?:sezona|season|s\s*\d+e\s*\d+|epizoda|episode|ep\s*\d+|e\s*\d+)', base)
    if match:
        base = base[:match.start()].strip(" -|_")
        
    # Finalno ciscenje (zagrade, navodnici, visak razmaka)
    base = re.sub(r'\(.*?\)', '', base)
    base = re.sub(r'[\"\']', '', base) 
    base = re.sub(r'\s+', ' ', base).strip(' -|_')
    
    return base, season, episode

def is_series_title(title: str) -> bool:
    patterns = [
        r"(?i)epizoda\s*\d+",
        r"(?i)sezona\s*\d+",
        r"(?i)\bep\s*\d+\b",
        r"(?i)\bep\d+\b",
        r"(?i)s\d+e\d+",
        r"(?i)\d+\s*x\s*\d+"
    ]
    for pat in patterns:
        if re.search(pat, title):
            return True
    return False

def search_tmdb_tv(title):
    if not TMDB_API_KEY:
        return None
    url = "https://api.themoviedb.org/3/search/tv"
    params = {"api_key": TMDB_API_KEY, "query": title, "language": "sr-RS"}
    try:
        r = requests.get(url, params=params, timeout=10)
        results = r.json().get("results", [])
        if results:
            best_match = results[0]
            if len(results) > 1:
                best_score = 0
                for res in results[:5]:
                    tmdb_title = res.get("name", "")
                    score = fuzz.ratio(title.lower(), tmdb_title.lower())
                    if score > best_score:
                        best_score = score
                        best_match = res

            genre_names = [TMDB_GENRES.get(gid, "Nepoznato") for gid in best_match.get("genre_ids", [])]
            desc = best_match.get("overview", "").strip()
            if not desc: desc = "Nema opisa."
            else: desc = latinize(desc)

            return {
                "title": latinize(best_match.get("name", title)),
                "year": best_match.get("first_air_date", "")[:4] if best_match.get("first_air_date") else "Nedostupno",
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
    
    if "list=" in url:
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        list_id = params.get("list", [None])[0]
        if list_id:
            return f"https://www.youtube.com/playlist?list={list_id}", True
        return url, True
    
    if url.endswith("/videos"):
        url = url.replace("/videos", "")
    return url, False

# =====================================================================
# GLAVNA LOGIKA
# =====================================================================
def process_domace_serije():
    movies_db = load_json(MOVIES_DB, {})
    series_db = load_json(SERIES_DB, {})
    processed_ids = set(load_json(PROCESSED_FILE, []))
    channels = load_json(CHANNELS_FILE, [])

    known_series_ids = set()
    for s_title, s_data in series_db.items():
        for s_num, eps in s_data.get("seasons", {}).items():
            for ep in eps:
                known_series_ids.add(ep["video_id"])
    
    all_known = known_series_ids | processed_ids | set(movies_db.keys())

    print(f"Učitano filmova: {len(movies_db)}, serija: {len(series_db)}, poznatih videa: {len(all_known)}")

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

    total_processed = 0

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
                
                # === FAZA 1: Brzi filter ===
                candidates = []
                for entry in entries:
                    if not entry: continue
                    vid_id = entry.get("id")
                    if not vid_id: continue

                    if vid_id in all_known:
                        existing_streak += 1
                        if existing_streak >= 3:
                            print("  -> 3 uzastopna poznata videa. Prekidam.")
                            break
                        continue
                    else:
                        existing_streak = 0
                        processed_ids.add(vid_id)
                    
                    title = entry.get("title", "")
                    if is_series_title(title):
                        candidates.append((vid_id, title))
                
                print(f"  Pronađeno kandidata (serije): {len(candidates)}")
                
                # === FAZA 2: Detaljna obrada ===
                for vid_id, title in candidates:
                    vid_url = f"https://www.youtube.com/watch?v={vid_id}"
                    
                    try:
                        vid_opts = {
                            'quiet': True,
                            'skip_download': True,
                            'ignore_no_formats_error': True,
                            'js_runtimes': {'deno': {}},
                            'remote_components': ['ejs:github'],
                        }
                        if os.path.exists(COOKIE_FILE):
                            vid_opts['cookiefile'] = COOKIE_FILE
                            
                        with yt_dlp.YoutubeDL(vid_opts) as ydl_vid:
                            info = ydl_vid.extract_info(vid_url, download=False)
                            if not info: continue
                            
                            duration = info.get("duration", 0) or 0
                            if duration < MIN_DURATION_SERIES:
                                continue
                            
                            series_name, season_num, episode_num = extract_series_info(title)
                            print(f"  [SERIJA] {series_name} S{season_num}E{episode_num} ({duration//60}m)")
                            
                            if series_name not in series_db:
                                print(f"    - Nova serija! Tražim TMDB...")
                                tmdb_data = search_tmdb_tv(series_name)
                                series_db[series_name] = {
                                    "title": tmdb_data["title"] if tmdb_data else series_name,
                                    "year": tmdb_data["year"] if tmdb_data else "Nedostupno",
                                    "genre": tmdb_data["genre"] if tmdb_data else "Domaća serija",
                                    "description": tmdb_data["description"] if tmdb_data else "Nema opisa.",
                                    "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg",
                                    "seasons": {}
                                }
                            
                            if str(season_num) not in series_db[series_name]["seasons"]:
                                series_db[series_name]["seasons"][str(season_num)] = []
                                
                            if not any(ep["video_id"] == vid_id for ep in series_db[series_name]["seasons"][str(season_num)]):
                                series_db[series_name]["seasons"][str(season_num)].append({
                                    "video_id": vid_id,
                                    "episode_number": episode_num,
                                    "title": title,
                                    "duration": duration,
                                    "view_count": info.get("view_count", 0),
                                    "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg"
                                })
                            
                            total_processed += 1
                            time.sleep(0.5)
                            
                            if total_processed % 100 == 0:
                                save_json(SERIES_DB, series_db)
                                save_json(PROCESSED_FILE, list(processed_ids))
                                print(f"  [CHECKPOINT] Sačuvano. Ukupno obrađeno: {total_processed}")
                                
                    except Exception as e:
                        pass
        except Exception as e:
            print(f"Greška na {label}u {scan_url}: {e}")

    save_json(SERIES_DB, series_db)
    save_json(PROCESSED_FILE, list(processed_ids))
    print(f"\nUkupno serija u bazi: {len(series_db)}")

    # =====================================================================
    # GENERISANJE XML-a
    # =====================================================================
    print("Generišem domace_serije.xml...")
    sorted_series = sorted(series_db.items(), key=lambda x: str(x[1].get("year", "0")), reverse=True)
    xml_lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<category name="Domace serije">']
    
    for s_name, s_data in sorted_series:
        xml_lines.append("  <movie>")
        xml_lines.append(f"    <title>{s_data.get('title', '')}</title>")
        xml_lines.append(f"    <year>{s_data.get('year', '')}</year>")
        xml_lines.append(f"    <genre>{s_data.get('genre', '')}</genre>")
        xml_lines.append(f"    <type>serija</type>")
        xml_lines.append(f"    <description>{s_data.get('description', '')}</description>")
        xml_lines.append(f"    <imageUrl>{s_data.get('imageUrl', '')}</imageUrl>")
        
        xml_lines.append("    <seasons>")
        for season_num in sorted(s_data["seasons"].keys(), key=int):
            xml_lines.append(f'      <season number="{season_num}">')
            episodes = sorted(s_data["seasons"][season_num], key=lambda x: x["episode_number"])
            for ep in episodes:
                xml_lines.append("        <episode>")
                xml_lines.append("          <title></title>")
                xml_lines.append(f"          <imageUrl>{ep.get('imageUrl', '')}</imageUrl>")
                xml_lines.append(f"          <videoId>{ep.get('video_id', '')}</videoId>")
                xml_lines.append("        </episode>")
            xml_lines.append("      </season>")
        xml_lines.append("    </seasons>")
        xml_lines.append("  </movie>")
        xml_lines.append("")
        
    xml_lines.append("</category>")
    with open(XML_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(xml_lines))
    print(f"✅ Uspešno generisan {XML_FILE}!")

if __name__ == "__main__":
    process_domace_serije()
