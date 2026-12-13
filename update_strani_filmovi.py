import os
import json
import re
import requests
import yt_dlp
import base64
import time
import xml.etree.ElementTree as ET
from datetime import datetime

# =====================================================================
# KONFIGURACIJA
# =====================================================================
CHANNELS_FILE = "strani_channels.json"
DB_FILE = "strani_filmovi_baza.json"
PROCESSED_FILE = "strani_processed.json"
XML_DIR = "strani_xml"

MIN_DURATION_MOVIE = 60 * 60 # 60 minuta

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

# Mapa žanrova (preuzeto iz tvog generate_genre_xml.py)
FINAL_GENRE_MAP = {
    "action": "Action", "adventure": "Action", "war": "Action",
    "comedy": "Comedy", "drama": "Drama", "history": "Drama", "tv movie": "Drama",
    "thriller": "Thriller", "mystery": "Thriller", "horror": "Horror",
    "romance": "Romance", "music": "Romance", "musical": "Romance",
    "scifi": "SciFi", "sci-fi": "SciFi", "sci fi": "SciFi", "sf": "SciFi", "science fiction": "SciFi", "fantasy": "SciFi",
    "crime": "Crime", "documentary": "Documentary", "western": "Western",
    "family": "Family", "animation": "Family", "christmas": "Family", "holiday": "Family", "xmas": "Family", "seasonal": "Family", "festive": "Family",
    "classics": "Classics"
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

def normalize_genre(g):
    if not g: return "Drama"
    g = g.strip().lower()
    return FINAL_GENRE_MAP.get(g, "Drama")

def clean_title(title):
    """Čisti naslov od nepotrebnih reči (HD, film, zagrade...)."""
    title = re.sub(r'\[.*?\]|\(.*?\)', '', title)
    title = re.sub(r'(?i)\b(full movie|full film|film|movie|official trailer|trailer|sa prevodom|with subtitles|eng sub|hd|4k|1080p|720p|remastered)\b', '', title)
    return title.strip()

def extract_subtitles_and_audio(info):
    """Izvlači originalne titlove i audio zapise."""
    subtitles = info.get("subtitles", {}) or {}
    # Čistimo kodove jezika (sklanjamo -holatrtIUCQ)
    clean_subs = list(set([k.split('-')[0] for k in subtitles.keys() if k]))
    
    formats = info.get("formats", [])
    audio_tracks = set()
    for f in formats:
        if f.get("acodec") and f.get("acodec") != "none":
            lang = f.get("language") or "default"
            if lang not in ["unknown", None, "", -1]:
                audio_tracks.add(lang)
    
    return clean_subs, list(audio_tracks) if audio_tracks else ["default"]

def search_tmdb(title):
    if not TMDB_API_KEY:
        return None
    url = "https://api.themoviedb.org/3/search/movie"
    params = {"api_key": TMDB_API_KEY, "query": title, "language": "en-US"}
    try:
        r = requests.get(url, params=params, timeout=10)
        results = r.json().get("results", [])
        if results:
            best_match = results[0]
            genre_names = [g for g in best_match.get("genre_ids", [])]
            
            # Uzimamo prvi žanr i mapiramo ga
            raw_genre = best_match.get("genre_ids", [])
            # Ovde nam treba ID -> Ime mapiranje, ali TMDB search vraća ID-jeve. 
            # Za pojednostavljenje, koristićemo "Drama" ako ne možemo da mapiramo.
            # U tvom kodu si imao poseban poziv za detalje, pa ćemo i ovde.
            movie_id = best_match.get("id")
            d_url = f"https://api.themoviedb.org/3/movie/{movie_id}?api_key={TMDB_API_KEY}&language=en-US"
            details = requests.get(d_url, timeout=10).json()
            
            genres = details.get("genres", [])
            genre_name = genres[0]["name"] if genres else "Drama"
            
            return {
                "title": details.get("title", title),
                "year": details.get("release_date", "")[:4] if details.get("release_date") else "Nedostupno",
                "description": details.get("overview", "Nema opisa."),
                "genre": normalize_genre(genre_name)
            }
    except Exception as e:
        pass
    return None

# =====================================================================
# GLAVNA LOGIKA
# =====================================================================
def process_strani_filmovi():
    db = load_json(DB_FILE, {})
    processed_ids = set(load_json(PROCESSED_FILE, []))
    channels = load_json(CHANNELS_FILE, [])

    known_ids = set(db.keys()) | processed_ids

    print(f"Učitano filmova: {len(db)}, poznatih videa: {len(known_ids)}")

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
        url = ch.get("url")
        if not url: continue
        
        print(f"\nSkeniram kanal: {url}")
        existing_streak = 0
        
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                channel_info = ydl.extract_info(url, download=False)
                entries = channel_info.get('entries', []) if channel_info else []
                
                for entry in entries:
                    if not entry: continue
                    vid_id = entry.get("id")
                    if not vid_id: continue

                    # 3-STRIKE
                    if vid_id in known_ids:
                        existing_streak += 1
                        if existing_streak >= 3:
                            print("  -> 3 uzastopna poznata videa. Prekidam kanal.")
                            break
                        continue
                    else:
                        existing_streak = 0
                        processed_ids.add(vid_id)
                    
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
                            if duration < MIN_DURATION_MOVIE:
                                continue
                            
                            if not info.get("playable_in_embed", True):
                                continue
                            
                            subs, audios = extract_subtitles_and_audio(info)
                            
                            # MORA IMATI BAR JEDAN TITL
                            if not subs:
                                continue
                            
                            raw_title = info.get("title", "")
                            clean_t = clean_title(raw_title)
                            print(f"  [FILM] {clean_t} ({duration//60} min) - Titlovi: {len(subs)}")
                            
                            tmdb_data = search_tmdb(clean_t)
                            
                            final_title = tmdb_data["title"] if tmdb_data else clean_t
                            final_year = tmdb_data["year"] if tmdb_data else (info.get("upload_date", "")[:4] or "Nedostupno")
                            final_desc = tmdb_data["description"] if tmdb_data else "Nema opisa."
                            final_genre = tmdb_data["genre"] if tmdb_data else "Drama"
                            
                            db[vid_id] = {
                                "video_id": vid_id,
                                "title": final_title,
                                "year": final_year,
                                "genre": final_genre,
                                "description": final_desc,
                                "imageUrl": f"https://img.youtube.com/vi/{vid_id}/0.jpg",
                                "duration": duration,
                                "view_count": info.get("view_count", 0),
                                "upload_date": info.get("upload_date", ""),
                                "available_subtitles": subs,
                                "available_audio_tracks": audios
                            }
                            
                            total_processed += 1
                            time.sleep(0.5)
                            
                            if total_processed % 100 == 0:
                                save_json(DB_FILE, db)
                                save_json(PROCESSED_FILE, list(processed_ids))
                                print(f"  [CHECKPOINT] Sačuvano. Ukupno: {total_processed}")
                                
                    except Exception as e:
                        pass
        except Exception as e:
            print(f"Greška na kanalu {url}: {e}")

    save_json(DB_FILE, db)
    save_json(PROCESSED_FILE, list(processed_ids))
    print(f"\nUkupno filmova u bazi: {len(db)}")

    # =====================================================================
    # GENERISANJE XML-a PO ŽANROVIMA
    # =====================================================================
    print("Generišem XML fajlove po žanrovima...")
    os.makedirs(XML_DIR, exist_ok=True)
    
    grouped = {}
    for m in db.values():
        g = m.get("genre", "Drama")
        grouped.setdefault(g, []).append(m)

    for genre, movies in grouped.items():
        # Sortiramo po gledanosti
        movies.sort(key=lambda x: x.get("view_count", 0), reverse=True)
        
        root = ET.Element("category")
        root.set("name", genre)
        
        for m in movies:
            movie_el = ET.SubElement(root, "movie")
            ET.SubElement(movie_el, "title").text = m.get("title", "")
            ET.SubElement(movie_el, "year").text = str(m.get("year", ""))
            ET.SubElement(movie_el, "genre").text = genre
            ET.SubElement(movie_el, "type").text = "film"
            ET.SubElement(movie_el, "description").text = m.get("description", "")
            ET.SubElement(movie_el, "imageUrl").text = m.get("imageUrl", "")
            ET.SubElement(movie_el, "videoId").text = m.get("video_id", "")
            
            subs_parent = ET.SubElement(movie_el, "available_subtitles")
            for s in m.get("available_subtitles", []):
                ET.SubElement(subs_parent, "sub").text = s
                
            audio_parent = ET.SubElement(movie_el, "available_audio")
            for a in m.get("available_audio_tracks", []):
                ET.SubElement(audio_parent, "audio").text = a
                
        # Lepo formatiranje
        ET.indent(root, space="    ", level=0)
        out_path = os.path.join(XML_DIR, f"{genre}.xml")
        ET.ElementTree(root).write(out_path, encoding="utf-8", xml_declaration=True)
        print(f"  -> Generisan {out_path} ({len(movies)} filmova)")

    print("✅ Završeno!")

if __name__ == "__main__":
    process_strani_filmovi()
