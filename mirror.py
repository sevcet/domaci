import os
import base64
import sys
import requests
from pathlib import Path

TOKEN = os.environ.get("MIRROR_TOKEN")
if not TOKEN:
    print("⚠️  MIRROR_TOKEN nije postavljen — preskačem mirror.")
    sys.exit(0)

# Mapping: strani XML fajlovi iz strani_xml/ → schoder (u koren repoa)
STARANI_XML_DIR = "strani_xml"
STARANI_XML_REPO = "sevcet/schoder"

# Domaći fajlovi → exyuflix (u koren repoa)
DOMACI_FILES = ["domaci_filmovi.xml", "domace_serije.xml"]
DOMACI_REPO = "sevcet/exyuflix"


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

    # 1) Domaći fajlovi → exyuflix
    print(f"→ {DOMACI_REPO}")
    for f in DOMACI_FILES:
        upload(DOMACI_REPO, f, f)

    # 2) Strani XML fajlovi → schoder (flatten: iz strani_xml/ u koren)
    if Path(STARANI_XML_DIR).exists():
        xml_files = sorted(Path(STARANI_XML_DIR).glob("*.xml"))
        if xml_files:
            print(f"\n→ {STARANI_XML_REPO} ({len(xml_files)} fajlova iz strani_xml/)")
            for f in xml_files:
                upload(STARANI_XML_REPO, f.name, str(f))


if __name__ == "__main__":
    main()
