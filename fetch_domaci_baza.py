import os
import json
import re
import requests
import yt_dlp
import base64
import time

# =====================================================================
# KONFIGURACIJA
# =====================================================================
CHANNELS_FILE = "channels.json"
MOVIES_DB = "domaci_filmovi_baza.json"
SERIES_DB = "domace_serije_baza.json"

# Vrati na 70 kada završimo testiranje
MIN_DURATION_MINUTES = 1 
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

TMDB_GENRES = {
    28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
    99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History",
    27: "Horror", 10402: "Music", 9648: "Mystery", 10749: "Romance", 878: "Sci-Fi",
    10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western"
}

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

def clean_title(title):
    title = re.sub(r'\[.*?\]|\(.*?\)', '', title)
    title = re.sub(r'(?i)\b(film|domaci|serija|HD|SD|4K|prevod|sa prevodom|ceo film|cijeli film)\b', '', title)
    return title.strip()

def parse_series_info(title):
    match = re.search(r'(?i)(?:S|Sezona|Season)\s*(\d+)[\s\.\-_]*(?:E|Epizoda|Episode)\s*(\d+)', title)
    if match:
        return True, int(match.group(1)), int(match.group(2))
    
    match = re.search(r'(?i)\b(\d+)\s*x\s*(\d+)\b', title)
    if match:
        return True, int(match.group(1)), int(match.group(2))
        
    return False, None, None

def search_tmdb(title):
    if not TMDB_API_KEY:
        return None
        
    url = "https://api.themoviedb.org/3/search/movie"
    params = {"api_key": TMDB_API_KEY, "query": title, "language": "sr-RS"}
    
    try:
        r = requests.get(url, params=params, timeout=10)
        r.raise_for_status()
        results = r.json().get("results", [])
        
        if results:
            best = results[0]
            genre_names = [TMDB_GENRES.get(gid, "Nepoznato") for gid in best.get("genre_ids", [])]
            return {
                "title": best.get("title", title),
                "year": best.get("release_date", "")[:4] if best.get("release_date") else None,
                "description": best.get("overview", "Nema opisa."),
                "genre": ", ".join(genre_names) if genre_names else "Nepoznato"
            }
    except Exception:
        pass
    
    return None

def process_youtube():
    movies_db = load_json(MOVIES_DB, {})
    series_db = load_json(SERIES_DB, {})
    
    if not os.path.exists(CHANNELS_FILE):
        print(f"GREŠKA: {CHANNELS_FILE} ne postoji.")
        return

    with open(CHANNELS_FILE, "r", encoding="utf-8") as f:
        channels = json.load(f)

    existing_movie_ids = set(movies_db.keys())
    existing_series_ids = set()
    for s_title, s_data in series_db.items():
        for season, eps in s_data.get("seasons", {}).items():
            for ep in eps:
                existing_series_ids.add(ep["video_id"])

    for ch in channels:
        url = ch.get("url")
        if not url: continue

        if url.endswith("/videos"):
            url = url.replace("/videos", "")

        print(f"\nSKENIRAM KANAL: {url}")
        
        # Opcije za listu kanala
        ydl_opts = {
            'quiet': True,
            'extract_flat': True, 
            'playlistend': 15, 
            'ignoreerrors': True,
            'sleep_interval': 2,  # PAUZA: da ne bombardujemo YouTube
            'extractor_args': {'youtubetab': {'skip': ['authcheck']}} # Preskoci proveru za privatne listove
        }
        
        if os.path.exists(COOKIE_FILE):
            ydl_opts['cookiefile'] = COOKIE_FILE

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                channel_info = ydl.extract_info(url, download=False)
                
                if channel_info is None:
                    print("  [GRESKA] Kanal nije dostupan (404 ili blokiran).")
                    continue
                    
                entries = channel_info.get('entries', [])
                print(f"Pronađeno {len(entries)} videa na kanalu.")
                
                for entry in entries:
                    if not entry: continue
                    vid_id = entry.get("id")
                    if not vid_id: continue
                    
                    if vid_id in existing_movie_ids or vid_id in existing_series_ids:
                        continue

                    vid_url = f"https://www.youtube.com/watch?v={vid_id}"
                    print(f"  Proveravam video: {vid_id} ...")
                    
                    try:
                        # Opcije za pojedinacni video (skidamo samo metapodatke)
                        vid_opts = {
                            'quiet': True, 
                            'skip_download': True,
                            'sleep_interval': 3, # Pauza pre svakog videa
                            'ignore_no_formats_error': True
                        }
                        if os.path.exists(COOKIE_FILE):
                            vid_opts['cookiefile'] = COOKIE_FILE
                            
                        with yt_dlp.YoutubeDL(vid_opts) as ydl_vid:
                            info = ydl_vid.extract_info(vid_url, download=False)
                            
                            if not info: 
                                print("    [GRESKA] Nema informacija o videu.")
                                continue
                            
                            raw_title = info.get("title", "")
                            duration = info.get("duration", 0) or 0
                            
                            print(f"    Naslov: {raw_title}")
                            print(f"    Trajanje: {duration // 60} minuta")
                            
                            is_series, season, episode = parse_series_info(raw_title)
                            
                            if is_series:
                                print(f"    -> PREPOZNATA SERIJA")
                                series_clean_name = re.sub(r'(?i)(?:S|Sezona|Season)\s*\d+[\s\.\-_]*(?:E|Epizoda|Episode)\s*\d+', '', raw_title)
                                series_clean_name = re.sub(r'(?i)\b\d+\s*x\s*\d+\b', '', series_clean_name)
                                series_clean_name = clean_title(series_clean_name)
                                
                                tmdb_data = search_tmdb(series_clean_name)
                                
                                if series_clean_name not in series_db:
                                    series_db[series_clean_name] = {
                                        "title": series_clean_name,
                                        "year": tmdb_data["year"] if tmdb_data and tmdb_data["year"] else "N/A",
                                        "genre": tmdb_data["genre"] if tmdb_data else "Domaća serija",
                                        "description": tmdb_data["description"] if tmdb_data else "Nema opisa.",
                                        "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg",
                                        "seasons": {}
                                    }
                                
                                if str(season) not in series_db[series_clean_name]["seasons"]:
                                    series_db[series_clean_name]["seasons"][str(season)] = []
                                    
                                series_db[series_clean_name]["seasons"][str(season)].append({
                                    "video_id": vid_id,
                                    "title": raw_title,
                                    "episode_number": episode,
                                    "duration": duration,
                                    "view_count": info.get("view_count", 0),
                                    "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg"
                                })
                                existing_series_ids.add(vid_id)
                            
                            elif duration and duration >= MIN_DURATION_SECONDS:
                                print(f"    -> PREPOZNAT FILM!")
                                clean_t = clean_title(raw_title)
                                tmdb_data = search_tmdb(clean_t)
                                
                                movies_db[vid_id] = {
                                    "video_id": vid_id,
                                    "title": tmdb_data["title"] if tmdb_data else clean_t,
                                    "year": tmdb_data["year"] if tmdb_data and tmdb_data["year"] else "Nepoznato",
                                    "genre": tmdb_data["genre"] if tmdb_data else "Nepoznato",
                                    "description": tmdb_data["description"] if tmdb_data else "Nema opisa.",
                                    "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg",
                                    "duration": duration,
                                    "view_count": info.get("view_count", 0),
                                    "channel_id": info.get("channel_id", ""),
                                    "channel_title": info.get("channel", ""),
                                    "type": "movie"
                                }
                                existing_movie_ids.add(vid_id)
                                
                    except Exception as e:
                        print(f"    [GRESKA yt-dlp]: {e}")
                        
        except Exception as e:
            print(f"[GRESKA KANALA]: {e}")

    save_json(MOVIES_DB, movies_db)
    save_json(SERIES_DB, series_db)
    print(f"\n✅ Gotovo! Filmova: {len(movies_db)}, Serija: {len(series_db)}")

if __name__ == "__main__":
    process_youtube()
