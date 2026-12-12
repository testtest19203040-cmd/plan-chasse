"""Surveillance des documents officiels de l'ANEF (amodiachasse.eauxetforets.gov.ma).

Chaque jour : liste des documents publiés (arrêté annuel de la chasse, jeu de réserves, notes, procédures, CPS…),
empreinte SHA-256 de chaque PDF, comparaison avec anef/documents.json.
Nouveau document, document retiré ou contenu modifié → anef/documents.json est mis à jour, une issue GitHub est
ouverte avec la liste des changements, et le job échoue (GitHub envoie aussi un e-mail au propriétaire).
Site injoignable : simple avertissement, sans alerte (réessai le lendemain).
"""
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

import requests

SITE = "https://amodiachasse.eauxetforets.gov.ma/"
STATE = os.path.join(os.path.dirname(__file__), "..", "anef", "documents.json")
HEADERS = {"User-Agent": "ChasseurPlanWatch/1.0 (+https://chasseurmaroc.com)"}


def get(url, **kw):
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=90, **kw)
            r.raise_for_status()
            return r
        except Exception as error:  # réseau lent depuis l'étranger : on réessaie
            last = error
            time.sleep(10 * (attempt + 1))
    raise last


def documents():
    raw = get(SITE).content
    try:
        page = raw.decode("utf-8")
    except UnicodeDecodeError:          # le site est servi en Windows-1252 (accents des titres)
        page = raw.decode("cp1252", errors="replace")
    found = {}
    for href, inner in re.findall(r'<a[^>]+href="([^"]*uploads/documentsLiens/[^"]+?\.pdf)"[^>]*>(.*?)</a>', page, re.S | re.I):
        url = requests.compat.urljoin(SITE, href.strip())
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip() or os.path.basename(url)
        found.setdefault(url, title)
    if not found:
        title = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
        raise RuntimeError("aucun document trouvé sur la page (%d caractères, titre « %s », début : %r)"
                           % (len(page), title.group(1).strip() if title else "?", page[:300]))
    docs = {}
    for url, title in sorted(found.items()):
        r = get(url)
        docs[url] = {"title": title, "sha256": hashlib.sha256(r.content).hexdigest(), "size": len(r.content),
                     "lastModified": r.headers.get("Last-Modified", "")}
    return docs


def main():
    try:
        current = documents()
    except Exception as error:
        print(f"::warning::Site ANEF injoignable ou illisible : {error}")
        return 0
    previous = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            previous = json.load(f).get("documents", {})

    changes = []
    for url, d in current.items():
        if url not in previous:
            changes.append(f"🆕 Nouveau document : [{d['title']}]({url}) (modifié le {d['lastModified'] or '?'})")
        elif previous[url]["sha256"] != d["sha256"]:
            changes.append(f"✏️ Document modifié : [{d['title']}]({url}) (modifié le {d['lastModified'] or '?'})")
    for url, d in previous.items():
        if url not in current:
            changes.append(f"🗑️ Document retiré du site : {d['title']} ({url})")

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump({"checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "documents": current},
                  f, ensure_ascii=False, indent=1)

    if not previous:
        print(f"Premier relevé : {len(current)} documents enregistrés.")
        return 0
    if not changes:
        print(f"Aucun changement ({len(current)} documents).")
        return 0

    body = "L'ANEF a modifié ses documents officiels :\n\n" + "\n".join("- " + c for c in changes) + \
        "\n\nÀ vérifier dans l'application Chasseur (dates de saison, quotas, jours de chasse, réserves).\n\nSource : " + SITE
    print(body)
    if os.environ.get("CI"):
        title = "ANEF : documents officiels modifiés (" + datetime.now(timezone.utc).strftime("%d/%m/%Y") + ")"
        subprocess.run(["gh", "issue", "create", "--title", title, "--body", body], check=False)
        return 1   # le job échoue : e-mail de GitHub au propriétaire en plus de l'issue
    return 0


if __name__ == "__main__":
    sys.exit(main())
