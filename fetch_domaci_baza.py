import os
import json
import re
import requests
import yt_dlp

# =====================================================================
# KONFIGURACIJA
# =====================================================================
CHANNELS_FILE = "channels.json"
MOVIES_DB = "domaci_filmovi_baza.json"
SERIES_DB = "domace_serije_baza.json"

MIN_DURATION_MINUTES = 70
MIN_DURATION_SECONDS = MIN_DURATION_MINUTES * 60

TMDB_API_KEY = os.environ.get("TMDB_API_KEY")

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
        print("  [TMDB] Nema API kljuca!")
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
        else:
            print(f"  [TMDB] Nema rezultata za: '{title}'")
    except Exception as e:
        print(f"  [TMDB greška]: {e}")
    
    return None

def process_youtube():
    movies_db = load_json(MOVIES_DB, {})
    series_db = load_json(SERIES_DB, {})
    
    if not os.path.exists(CHANNELS_FILE):
        print(f"GREŠKA: {CHANNELS_FILE} ne postoji.")
        return

    with open(CHANNELS_FILE, "r", encoding="utf-8") as f:
        channels = json.load(f)

    print(f"Učitano {len(channels)} kanala iz channels.json")

    existing_movie_ids = set(movies_db.keys())
    existing_series_ids = set()
    for s_title, s_data in series_db.items():
        for season, eps in s_data.get("seasons", {}).items():
            for ep in eps:
                existing_series_ids.add(ep["video_id"])

    for ch in channels:
        url = ch.get("url")
        if not url:
            continue

        print(f"\n==================================================")
        print(f"SKENIRAM KANAL: {url}")
        
        # TESTIRAMO SAMO 5 VIDEA
        ydl_opts = {
            'quiet': True,
            'extract_flat': True,
            'playlistend': 5, 
            'ignoreerrors': True
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                channel_info = ydl.extract_info(url, download=False)
                entries = channel_info.get('entries', [])
                print(f"Pronađeno {len(entries)} videa na kanalu.")
                
                for entry in entries:
                    if not entry: continue
                    vid_id = entry.get("id")
                    if not vid_id: continue
                    
                    if vid_id in existing_movie_ids or vid_id in existing_series_ids:
                        print(f"  [PRESKACEM] Vec u bazi: {vid_id}")
                        continue

                    vid_url = f"https://www.youtube.com/watch?v={vid_id}"
                    print(f"  Proveravam video: {vid_id} ...")
                    
                    try:
                        with yt_dlp.YoutubeDL({'quiet': True, 'skip_download': True}) as ydl_vid:
                            info = ydl_vid.extract_info(vid_url, download=False)
                            
                            raw_title = info.get("title", "")
                            duration = info.get("duration", 0) or 0
                            
                            print(f"    Naslov: {raw_title}")
                            print(f"    Trajanje: {duration // 60} minuta ({duration} sekundi)")
                            
                            is_series, season, episode = parse_series_info(raw_title)
                            
                            if is_series:
                                print(f"    -> PREPOZNATA SERIJA: S{season}E{episode}")
                                # ... (logika za serije ostaje ista)
                            elif duration and duration >= MIN_DURATION_SECONDS:
                                print(f"    -> PREPOZNAT FILM! (Traje duže od 70 min)")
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
                            else:
                                print(f"    -> ODBIJENO: Prekratko za film, a nije prepoznata kao serija.")
                                
                    except Exception as e:
                        print(f"    [GRESKA yt-dlp]: {e}")
                        
        except Exception as e:
            print(f"[GRESKA KANALA]: {e}")

    save_json(MOVIES_DB, movies_db)
    save_json(SERIES_DB, series_db)
    
    print(f"\n✅ Gotovo! Filmova: {len(movies_db)}")

if __name__ == "__main__":
    process_youtube()
