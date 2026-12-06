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

# BEZBEDNOST: API ključ se čita isključivo iz okruženja (GitHub Secrets)
TMDB_API_KEY = os.environ.get("TMDB_API_KEY")

# TMDB žanrovi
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

def clean_title(title):
    """Čisti naslov od nepotrebnih reči (HD, film, zagrade...)."""
    title = re.sub(r'\[.*?\]|\(.*?\)', '', title)
    title = re.sub(r'(?i)\b(film|domaci|serija|HD|SD|4K|prevod|sa prevodom|ceo film|cijeli film)\b', '', title)
    return title.strip()

def parse_series_info(title):
    """Prepoznaje da li je naslov epizoda serije (npr. S01E05, 1x05, Sezona 1 Epizoda 5)."""
    # Format: S01E05 ili S1 E5
    match = re.search(r'(?i)(?:S|Sezona|Season)\s*(\d+)[\s\.\-_]*(?:E|Epizoda|Episode)\s*(\d+)', title)
    if match:
        return True, int(match.group(1)), int(match.group(2))
    
    # Format: 1x05
    match = re.search(r'(?i)\b(\d+)\s*x\s*(\d+)\b', title)
    if match:
        return True, int(match.group(1)), int(match.group(2))
        
    return False, None, None

def search_tmdb(title):
    """Traži film na TMDB-u i vraća opis, godinu i žanr."""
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
    except Exception as e:
        print(f"  [TMDB greška]: {e}")
    
    return None

# =====================================================================
# GLAVNA LOGIKA
# =====================================================================
def process_youtube():
    # Učitavamo baze (da ne bismo ponovo skidali ono što već imamo)
    movies_db = load_json(MOVIES_DB, {})
    series_db = load_json(SERIES_DB, {})
    
    if not os.path.exists(CHANNELS_FILE):
        print(f"GREŠKA: {CHANNELS_FILE} ne postoji.")
        return

    with open(CHANNELS_FILE, "r", encoding="utf-8") as f:
        channels = json.load(f)

    # Prvo napravimo set svih postojećih video_id-jeva da bismo preskočili duplikate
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

        print(f"\nSkeniram kanal: {url}")
        
        # Uzimamo poslednjih 50 videa sa kanala (možeš povećati ako želiš više)
        ydl_opts = {
            'quiet': True,
            'extract_flat': True,
            'playlistend': 50,
            'ignoreerrors': True
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                channel_info = ydl.extract_info(url, download=False)
                entries = channel_info.get('entries', [])
                
                for entry in entries:
                    if not entry: continue
                    vid_id = entry.get("id")
                    if not vid_id: continue
                    
                    # Ako je video već u nekoj od baza, preskačemo ga (štedimo vreme)
                    if vid_id in existing_movie_ids or vid_id in existing_series_ids:
                        continue

                    # Moramo da izvučemo detalje za pojedinačni video
                    vid_url = f"https://www.youtube.com/watch?v={vid_id}"
                    try:
                        with yt_dlp.YoutubeDL({'quiet': True, 'skip_download': True}) as ydl_vid:
                            info = ydl_vid.extract_info(vid_url, download=False)
                            
                            raw_title = info.get("title", "")
                            duration = info.get("duration", 0)
                            view_count = info.get("view_count", 0)
                            channel_id = info.get("channel_id", "")
                            channel_title = info.get("channel", "")
                            
                            # --- PROVERA 1: DA LI JE SERIJA? ---
                            is_series, season, episode = parse_series_info(raw_title)
                            
                            if is_series:
                                print(f"  [SERIJA] {raw_title} (S{season}E{episode})")
                                series_clean_name = re.sub(r'(?i)(?:S|Sezona|Season)\s*\d+[\s\.\-_]*(?:E|Epizoda|Episode)\s*\d+', '', raw_title)
                                series_clean_name = re.sub(r'(?i)\b\d+\s*x\s*\d+\b', '', series_clean_name)
                                series_clean_name = clean_title(series_clean_name)
                                
                                # TMDB pretraga za seriju (koristimo movie search za sada jer nam treba samo žanr/opis)
                                tmdb_data = search_tmdb(series_clean_name)
                                genre = tmdb_data["genre"] if tmdb_data else "Domaća serija"
                                description = tmdb_data["description"] if tmdb_data else "Nema opisa."
                                year = tmdb_data["year"] if tmdb_data and tmdb_data["year"] else "N/A"
                                
                                if series_clean_name not in series_db:
                                    series_db[series_clean_name] = {
                                        "title": series_clean_name,
                                        "year": year,
                                        "genre": genre,
                                        "description": description,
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
                                    "view_count": view_count,
                                    "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg"
                                })
                                existing_series_ids.add(vid_id)
                            
                            # --- PROVERA 2: DA LI JE FILM (traje duže od 70 min)? ---
                            elif duration and duration >= MIN_DURATION_SECONDS:
                                print(f"  [FILM] {raw_title} ({duration//60} min)")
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
                                    "view_count": view_count,
                                    "channel_id": channel_id,
                                    "channel_title": channel_title,
                                    "type": "movie"
                                }
                                existing_movie_ids.add(vid_id)
                                
                    except Exception as e:
                        print(f"  Greška pri analizi videa {vid_id}: {e}")
                        
        except Exception as e:
            print(f"Greška na kanalu {url}: {e}")

    # Sortiramo serije po sezonama i epizodama pre snimanja
    for s_title, s_data in series_db.items():
        for season, eps in s_data["seasons"].items():
            eps.sort(key=lambda x: x["episode_number"])

    # Snimamo u velike JSON fajlove
    save_json(MOVIES_DB, movies_db)
    save_json(SERIES_DB, series_db)
    
    print(f"\n✅ Gotovo!")
    print(f"Ukupno filmova u bazi: {len(movies_db)}")
    print(f"Ukupno serija u bazi: {len(series_db)}")

if __name__ == "__main__":
    process_youtube()