import os
import base64
import sys
import requests
from pathlib import Path

TOKEN = os.environ.get("MIRROR_TOKEN")
if not TOKEN:
    print("⚠️  MIRROR_TOKEN nije postavljen — preskačem mirror.")
    sys.exit(0)

# Kome ide šta. Ključ = "user/repo", vrednost = lista lokalnih fajlova
# (remote putanja = ime fajla u rootu ciljanog repoa)
MIRROR_FILES = {
    "sevcet/schoder": [
        "domaci_filmovi.xml",
        "domace_serije.xml",
    ],
    "sevcet/exyuflix": [
        "domaci_filmovi.xml",
        "domace_serije.xml",
    ],
}

# strani_xml folder → svi XML fajlovi unutra idu u root ovih repoa
STARANI_XML_DIR = "strani_xml"
STARANI_XML_REPOS = ["sevcet/schoder", "sevcet/exyuflix"]


def upload(repo: str, remote_path: str, local_path: str):
    if not Path(local_path).exists():
        print(f"  [skip] {local_path} ne postoji lokalno")
        return
    content = base64.b64encode(Path(local_path).read_bytes()).decode()
    url = f"https://api.github.com/repos/{repo}/contents/{remote_path}"
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/vnd.github+json",
    }
    r = requests.get(url, headers=headers)
    sha = r.json().get("sha") if r.status_code == 200 else None
    payload = {"message": f"mirror: {remote_path}", "content": content}
    if sha:
        payload["sha"] = sha  # overwrite
    put = requests.put(url, headers=headers, json=payload)
    if put.status_code in (200, 201):
        print(f"  [OK]  {repo}/{remote_path}")
    else:
        print(f"  [ERR] {repo}/{remote_path} → {put.status_code}: {put.text[:200]}")


def main():
    print("=== Mirror u stare repoe ===\n")

    # 1) Domaći fajlovi (filmovi + serije) u oba repoa
    for repo, files in MIRROR_FILES.items():
        print(f"→ {repo}")
        for f in files:
            upload(repo, f, f)

    # 2) Strani XML fajlovi (svi iz strani_xml foldera)
    if Path(STARANI_XML_DIR).exists():
        xml_files = sorted(Path(STARANI_XML_DIR).glob("*.xml"))
        if xml_files:
            print(f"\n→ strani_xml ({len(xml_files)} fajlova)")
            for repo in STARANI_XML_REPOS:
                print(f"   u {repo}:")
                for f in xml_files:
                    upload(repo, f.name, str(f))


if __name__ == "__main__":
    main()
