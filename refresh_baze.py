import os
import json
import re
import time
import base64
import requests
import yt_dlp
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

# =====================================================================
# KONFIGURACIJA
# =====================================================================
MOVIES_DB = "domaci_filmovi_baza.json"
SERIES_DB = "domace_serije_baza.json"
STRANI_DB = "strani_filmovi_baza.json"

STATE_FILE = "refresh_state.json"
XML_DIR_STRANI = "strani_xml"

# DNEVNI LIMIT — prekida rad posle 4 sata (GitHub limit je 6h)
MAX_RUNTIME_SECONDS = 4 * 60 * 60

# Pauza između videa (sekunde)
SLEEP_BETWEEN = 0.5

# Na svakih koliko proverenih videa čuvamo bazu (checkpoint)
CHECKPOINT_EVERY = 50

# Ako želiš da ukloniš embed zabranjene videe (ne samo nedostupne), stavi True
REMOVE_IF_EMBED_DISABLED = True

# Maksimalno videa po jednom pokretanju (0 = bez limita)
MAX_VIDEOS_PER_RUN = 0

TMDB_API_KEY = os.environ.get("TMDB_API_KEY")
YT_COOKIES_B64 = os.environ.get("YT_COOKIES_B64")

COOKIE_FILE = "cookies.txt"
if YT_COOKIES_B64:
    try:
        with open(COOKIE_FILE, "w", encoding="utf-8") as f:
            f.write(base64.b64decode(YT_COOKIES_B64).decode('utf-8'))
        print("✅ YouTube kolačići učitani.")
    except Exception as e:
        print(f"⚠️ Greška pri učitavanju kolačića: {e}")

# Mapa žanrova
FINAL_GENRE_MAP = {
    "action": "Action", "adventure": "Action", "war": "Action",
    "comedy": "Comedy", "drama": "Drama", "history": "Drama", "tv movie": "Drama",
    "thriller": "Thriller", "mystery": "Thriller", "horror": "Horror",
    "romance": "Romance", "music": "Romance", "musical": "Romance",
    "scifi": "SciFi", "sci-fi": "SciFi", "sci fi": "SciFi", "sf": "SciFi",
    "science fiction": "SciFi", "fantasy": "SciFi",
    "crime": "Crime", "documentary": "Documentary", "western": "Western",
    "family": "Family", "animation": "Family", "christmas": "Family",
    "holiday": "Family", "xmas": "Family", "seasonal": "Family",
    "festive": "Family", "classics": "Classics",
}

# =====================================================================
# POMOĆNE FUNKCIJE
# =====================================================================
def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def normalize_genre(g):
    if not g:
        return "Drama"
    return FINAL_GENRE_MAP.get(g.strip().lower(), "Drama")

def is_series_title(title: str) -> bool:
    patterns = [
        r"(?i)epizoda\s*\d+",
        r"(?i)sezona\s*\d+",
        r"(?i)\bep\s*\d+\b",
        r"(?i)\bep\d+\b",
        r"(?i)s\d+e\d+",
        r"(?i)\d+\s*x\s*\d+",
    ]
    return any(re.search(p, title) for p in patterns)

# =====================================================================
# PROVERA DOSTUPNOSTI VIDEA
# =====================================================================
def check_video(video_id: str):
    """
    Vraća (available, info).
    """
    url = f"https://www.youtube.com/watch?v={video_id}"
    opts = {
        "quiet": True,
        "skip_download": True,
        "ignore_no_formats_error": True,
        "js_runtimes": {"deno": {}},
        "remote_components": ["ejs:github"],
        "extractor_args": {"youtubetab": {"skip": ["authcheck"]}},
    }
    if os.path.exists(COOKIE_FILE):
        opts["cookiefile"] = COOKIE_FILE

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return False, None
            if REMOVE_IF_EMBED_DISABLED and not info.get("playable_in_embed", True):
                return False, None
            return True, {
                "view_count": info.get("view_count", 0),
                "duration": info.get("duration", 0) or 0,
            }
    except Exception:
        return False, None

# =====================================================================
# ROTACIJA — STATE MANAGER
# =====================================================================
def load_state():
    return load_json(STATE_FILE, {
        "last_movie_id": None,
        "last_series_id": None,
        "last_episode_id": None,
        "last_strani_id": None,
    })

def save_state(state):
    state["last_run"] = datetime.now().isoformat()
    save_json(STATE_FILE, state)

class TimeBudget:
    def __init__(self, max_seconds):
        self.start = time.time()
        self.max = max_seconds

    def exceeded(self):
        return (time.time() - self.start) >= self.max

    def elapsed_min(self):
        return int((time.time() - self.start) / 60)

# =====================================================================
# REFRESH — DOMAĆI FILMOVI
# =====================================================================
def refresh_domaci_filmovi(state, budget):
    db = load_json(MOVIES_DB, {})
    if not db:
        print("⚠️  domaci_filmovi_baza.json je prazan.")
        return 0, 0, True  # finished

    # Uklonimo serije greškom ubačene
    before = len(db)
    db = {vid: data for vid, data in db.items() if not is_series_title(data.get("title", ""))}
    if before != len(db):
        print(f"🧹 Očišćeno {before - len(db)} serija iz filmova.")

    keys = list(db.keys())
    # Rotacija — nađi indeks poslednjeg ID-ja
    last_id = state.get("last_movie_id")
    if last_id and last_id in keys:
        start_idx = keys.index(last_id) + 1
        if start_idx >= len(keys):
            start_idx = 0
    else:
        start_idx = 0

    print(f"\n📺 Domaći filmovi: {len(db)} u bazi. Nastavljam od indeksa {start_idx}.")
    removed, updated = 0, 0
    processed = 0
    finished = False

    for offset in range(len(keys)):
        if budget.exceeded():
            print(f"⏰ Dnevni limit dostignut ({budget.elapsed_min()} min). Prekidam domaće filmove.")
            break

        idx = (start_idx + offset) % len(keys)
        vid_id = keys[idx]
        data = db.get(vid_id)
        if not data:
            continue

        available, info = check_video(vid_id)
        processed += 1

        if not available:
            print(f"  ❌ NEDOSTUPAN → brišem: {vid_id} ({data.get('title', '')[:40]})")
            del db[vid_id]
            removed += 1
        else:
            new_vc = info.get("view_count", 0)
            if new_vc != data.get("view_count", 0):
                data["view_count"] = new_vc
                updated += 1
            if info.get("duration"):
                data["duration"] = info["duration"]

        state["last_movie_id"] = vid_id
        if processed % CHECKPOINT_EVERY == 0:
            save_json(MOVIES_DB, db)
            save_state(state)

        time.sleep(SLEEP_BETWEEN)

        if offset == len(keys) - 1:
            finished = True

    save_json(MOVIES_DB, db)
    if finished:
        state["last_movie_id"] = None  # reset za sledeći krug
    save_state(state)
    print(f"✅ Domaći filmovi: {removed} obrisano, {updated} ažurirano, {processed} provereno.")
    return removed, updated, finished

# =====================================================================
# REFRESH — DOMAĆE SERIJE
# =====================================================================
def refresh_domace_serije(state, budget):
    series_db = load_json(SERIES_DB, {})
    if not series_db:
        print("⚠️  domace_serije_baza.json je prazan.")
        return 0, 0, True

    # Spisak svih (serija, sezona, video_id) — flatten
    all_eps = []
    for s_name, s_data in series_db.items():
        for season_num, eps in s_data.get("seasons", {}).items():
            for ep in eps:
                if ep.get("video_id"):
                    all_eps.append((s_name, season_num, ep["video_id"]))

    if not all_eps:
        print("⚠️  Nema epizoda u serijama.")
        return 0, 0, True

    # Rotacija
    last_id = state.get("last_episode_id")
    ids = [e[2] for e in all_eps]
    if last_id and last_id in ids:
        start_idx = ids.index(last_id) + 1
        if start_idx >= len(all_eps):
            start_idx = 0
    else:
        start_idx = 0

    print(f"\n🎬 Domaće serije: {len(series_db)} serija, {len(all_eps)} epizoda. Nastavljam od indeksa {start_idx}.")
    removed_eps, removed_series, updated = 0, 0, 0
    processed = 0
    finished = False

    for offset in range(len(all_eps)):
        if budget.exceeded():
            print(f"⏰ Dnevni limit dostignut ({budget.elapsed_min()} min). Prekidam serije.")
            break

        idx = (start_idx + offset) % len(all_eps)
        s_name, season_num, vid_id = all_eps[idx]

        available, info = check_video(vid_id)
        processed += 1

        if not available:
            print(f"  ❌ Epizoda nedostupna → brišem: {s_name} S{season_num} ({vid_id})")
            if s_name in series_db and season_num in series_db[s_name].get("seasons", {}):
                eps = series_db[s_name]["seasons"][season_num]
                series_db[s_name]["seasons"][season_num] = [e for e in eps if e["video_id"] != vid_id]
                removed_eps += 1
        else:
            # Ažuriraj view_count
            if s_name in series_db and season_num in series_db[s_name].get("seasons", {}):
                for ep in series_db[s_name]["seasons"][season_num]:
                    if ep["video_id"] == vid_id:
                        if info.get("view_count", 0) != ep.get("view_count", 0):
                            ep["view_count"] = info["view_count"]
                            updated += 1
                        if info.get("duration"):
                            ep["duration"] = info["duration"]
                        break

        state["last_episode_id"] = vid_id
        if processed % CHECKPOINT_EVERY == 0:
            save_json(SERIES_DB, series_db)
            save_state(state)

        time.sleep(SLEEP_BETWEEN)

        if offset == len(all_eps) - 1:
            finished = True

    # Čišćenje praznih sezona i serija
    for s_name in list(series_db.keys()):
        seasons = series_db[s_name].get("seasons", {})
        for season_num in list(seasons.keys()):
            if not seasons[season_num]:
                del seasons[season_num]
        if not seasons:
            print(f"  ❌ Serija bez epizoda → brišem: {s_name}")
            del series_db[s_name]
            removed_series += 1

    save_json(SERIES_DB, series_db)
    if finished:
        state["last_episode_id"] = None
    save_state(state)
    print(f"✅ Domaće serije: {removed_series} serija, {removed_eps} epizoda obrisano, {updated} ažurirano, {processed} provereno.")
    return removed_series + removed_eps, updated, finished

# =====================================================================
# REFRESH — STRANI FILMOVI
# =====================================================================
def refresh_strani_filmovi(state, budget):
    db = load_json(STRANI_DB, {})
    if not db:
        print("⚠️  strani_filmovi_baza.json je prazan.")
        return 0, 0, True

    keys = list(db.keys())
    last_id = state.get("last_strani_id")
    if last_id and last_id in keys:
        start_idx = keys.index(last_id) + 1
        if start_idx >= len(keys):
            start_idx = 0
    else:
        start_idx = 0

    print(f"\n🌍 Strani filmovi: {len(db)} u bazi. Nastavljam od indeksa {start_idx}.")
    removed, updated = 0, 0
    processed = 0
    finished = False

    for offset in range(len(keys)):
        if budget.exceeded():
            print(f"⏰ Dnevni limit dostignut ({budget.elapsed_min()} min). Prekidam strane filmove.")
            break

        idx = (start_idx + offset) % len(keys)
        vid_id = keys[idx]
        data = db.get(vid_id)
        if not data:
            continue

        available, info = check_video(vid_id)
        processed += 1

        if not available:
            print(f"  ❌ NEDOSTUPAN → brišem: {vid_id} ({data.get('title', '')[:40]})")
            del db[vid_id]
            removed += 1
        else:
            new_vc = info.get("view_count", 0)
            if new_vc != data.get("view_count", 0):
                data["view_count"] = new_vc
                updated += 1
            if info.get("duration"):
                data["duration"] = info["duration"]

        state["last_strani_id"] = vid_id
        if processed % CHECKPOINT_EVERY == 0:
            save_json(STRANI_DB, db)
            save_state(state)

        time.sleep(SLEEP_BETWEEN)

        if offset == len(keys) - 1:
            finished = True

    save_json(STRANI_DB, db)
    if finished:
        state["last_strani_id"] = None
    save_state(state)
    print(f"✅ Strani filmovi: {removed} obrisano, {updated} ažurirano, {processed} provereno.")
    return removed, updated, finished

# =====================================================================
# REGENERACIJA XML-a (ista logika kao ranije)
# =====================================================================
def regenerate_domaci_filmovi_xml():
    db = load_json(MOVIES_DB, {})
    print("\n📝 Generišem domaci_filmovi.xml...")
    movies_sorted = sorted(
        [m for m in db.values() if not is_series_title(m.get("title", ""))],
        key=lambda m: m.get("view_count", 0),
        reverse=True,
    )

    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<category name="Domaci filmovi">']
    for m in movies_sorted:
        lines.append("  <movie>")
        lines.append(f"    <title>{m.get('title', '')}</title>")
        lines.append(f"    <year>{m.get('year', '')}</year>")
        lines.append(f"    <genre>{m.get('genre', '')}</genre>")
        lines.append(f"    <type>film</type>")
        lines.append(f"    <description>{m.get('description', '')}</description>")
        lines.append(f"    <imageUrl>{m.get('imageUrl', '')}</imageUrl>")
        lines.append(f"    <videoId>{m.get('video_id', '')}</videoId>")
        lines.append("  </movie>")
        lines.append("")
    lines.append("</category>")

    with open("domaci_filmovi.xml", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"✅ domaci_filmovi.xml ({len(movies_sorted)} filmova)")

def regenerate_domace_serije_xml():
    series_db = load_json(SERIES_DB, {})
    print("\n📝 Generišem domace_serije.xml...")
    sorted_series = sorted(series_db.items(), key=lambda x: str(x[1].get("year", "0")), reverse=True)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<category name="Domace serije">']

    for s_name, s_data in sorted_series:
        lines.append("  <movie>")
        lines.append(f"    <title>{s_data.get('title', '')}</title>")
        lines.append(f"    <year>{s_data.get('year', '')}</year>")
        lines.append(f"    <genre>{s_data.get('genre', '')}</genre>")
        lines.append(f"    <type>serija</type>")
        lines.append(f"    <description>{s_data.get('description', '')}</description>")
        lines.append(f"    <imageUrl>{s_data.get('imageUrl', '')}</imageUrl>")
        lines.append("    <seasons>")
        for season_num in sorted(s_data.get("seasons", {}).keys(), key=int):
            lines.append(f'      <season number="{season_num}">')
            episodes = sorted(s_data["seasons"][season_num], key=lambda x: x["episode_number"])
            for ep in episodes:
                lines.append("        <episode>")
                lines.append("          <title></title>")
                lines.append(f"          <imageUrl>{ep.get('imageUrl', '')}</imageUrl>")
                lines.append(f"          <videoId>{ep.get('video_id', '')}</videoId>")
                lines.append("        </episode>")
            lines.append("      </season>")
        lines.append("    </seasons>")
        lines.append("  </movie>")
        lines.append("")
    lines.append("</category>")

    with open("domace_serije.xml", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"✅ domace_serije.xml ({len(sorted_series)} serija)")

def _indent_xml(elem, level=0):
    i = "\n" + level * "    "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "    "
        for e in elem:
            _indent_xml(e, level + 1)
        if not e.tail or not e.tail.strip():
            e.tail = i
    if level and (not elem.tail or not elem.tail.strip()):
        elem.tail = i

def _build_strani_xml_root(genre, movies):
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
    _indent_xml(root)
    return root

def regenerate_strani_xml():
    db = load_json(STRANI_DB, {})
    print("\n📝 Generišem strani_xml/...")
    os.makedirs(XML_DIR_STRANI, exist_ok=True)

    grouped = {}
    for m in db.values():
        g = normalize_genre(m.get("genre", ""))
        grouped.setdefault(g, []).append(m)

    for genre, movies in grouped.items():
        by_views = sorted(movies, key=lambda x: int(x.get("view_count", 0) or 0), reverse=True)
        ET.ElementTree(_build_strani_xml_root(genre, by_views)).write(
            os.path.join(XML_DIR_STRANI, f"{genre}.xml"),
            encoding="utf-8", xml_declaration=True,
        )
        by_date = sorted(movies, key=lambda x: str(x.get("upload_date", "00000000")), reverse=True)
        top100 = by_date[:100]
        ET.ElementTree(_build_strani_xml_root(genre, top100)).write(
            os.path.join(XML_DIR_STRANI, f"{genre}_100.xml"),
            encoding="utf-8", xml_declaration=True,
        )
        print(f"  → {genre}: {len(by_views)} ukupno, {len(top100)} TOP100")

# =====================================================================
# MAIN
# =====================================================================
def main():
    print("=" * 60)
    print(f"🔁 Refresh baze — {datetime.now().isoformat()}")
    print("=" * 60)

    state = load_state()
    budget = TimeBudget(MAX_RUNTIME_SECONDS)

    r1, u1, f1 = refresh_domaci_filmovi(state, budget)
    if not budget.exceeded():
        r2, u2, f2 = refresh_domace_serije(state, budget)
    else:
        r2, u2, f2 = 0, 0, False
    if not budget.exceeded():
        r3, u3, f3 = refresh_strani_filmovi(state, budget)
    else:
        r3, u3, f3 = 0, 0, False

    print("\n" + "=" * 60)
    print(f"📊 REZIME:")
    print(f"   Domaći filmovi: {r1} obrisano, {u1} ažurirano (završeno: {f1})")
    print(f"   Domaće serije:  {r2} obrisano, {u2} ažurirano (završeno: {f2})")
    print(f"   Strani filmovi: {r3} obrisano, {u3} ažurirano (završeno: {f3})")
    print(f"   Vreme: {budget.elapsed_min()} min")
    print("=" * 60)

    regenerate_domaci_filmovi_xml()
    regenerate_domace_serije_xml()
    regenerate_strani_xml()

    print("\n✅ Refresh završen.")

if __name__ == "__main__":
    main()
