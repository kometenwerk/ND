#!/usr/bin/env python3
"""OMNIVIA Radio – Musik-Bibliothek mit freier Musik (CC0 und CC BY) über Openverse.

Läuft einmal pro Woche (und von Hand): .github/workflows/radio-musik.yml
  - behält die vorhandenen Lieder (Zweig „radio-musik“),
  - sucht neue Lieder bis zur Zielzahl, lädt sie, macht die Lautstärke gleich und speichert sie,
  - schreibt radio-musik/musik.json mit Titel, Künstler und Lizenz (für die Ansage und die Liste in der App).

Lied sperren: Kennung (id) in radio/musik-sperre.json eintragen – es fliegt beim nächsten Lauf raus.
"""

import hashlib
import json
import random
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MUSIK = ROOT / "radio-musik"
ZIEL_ANZAHL = 60
SUCHEN = ["lofi chill", "lofi hip hop instrumental", "chill electronic", "synthwave", "upbeat pop instrumental", "happy acoustic",
          "acoustic guitar", "piano", "funk", "indie rock instrumental", "jazz", "ambient", "cinematic", "reggae", "electro house", "summer"]
QUELLEN = {"jamendo", "wikimedia_audio", "freesound", "ccmixter"}
UA = {"User-Agent": "OMNIVIA-Radio/1.0 (https://kometenwerk.github.io)"}


def log(*a):
    print(*a, flush=True)


def holen(url, zeit=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=zeit) as r:
        return r.read()


def lizenz_ok(e):
    return e.get("license") in ("cc0", "by", "pdm")


def suchen(q):
    url = "https://api.openverse.org/v1/audio/?" + urllib.parse.urlencode(
        {"q": q, "license": "cc0,by,pdm", "category": "music", "page_size": 20})
    for versuch in range(3):
        try:
            return json.loads(holen(url, 30)).get("results", [])
        except urllib.error.HTTPError as e:
            log(f"  Suche „{q}“: {e}")
            if e.code != 429:
                return []
            time.sleep(40 * (versuch + 1))   # Openverse ohne Anmeldung: nur wenige Suchen pro Minute
        except Exception as e:
            log(f"  Suche „{q}“ ging nicht: {e}")
            return []
    return []


def dauer(datei):
    q = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(datei)], capture_output=True, text=True)
    try:
        return round(float(q.stdout.strip()), 2)
    except ValueError:
        return 0.0


def main():
    MUSIK.mkdir(exist_ok=True)
    (MUSIK / "m").mkdir(exist_ok=True)
    sperre = set(json.loads((ROOT / "radio/musik-sperre.json").read_text("utf8")).get("gesperrt", [])) if (ROOT / "radio/musik-sperre.json").exists() else set()
    alt = json.loads((MUSIK / "musik.json").read_text("utf8")).get("lieder", []) if (MUSIK / "musik.json").exists() else []
    lieder = [m for m in alt if m["id"] not in sperre and (MUSIK / m["datei"]).exists()]
    for m in alt:
        if m["id"] in sperre and (MUSIK / m["datei"]).exists():
            (MUSIK / m["datei"]).unlink()
            log(f"Gesperrt und entfernt: {m['titel']}")
    schon = {m["id"] for m in lieder} | sperre
    log(f"Vorhanden: {len(lieder)} Lieder")

    suchen_liste = SUCHEN[:]
    random.shuffle(suchen_liste)
    for q in suchen_liste:
        if len(lieder) >= ZIEL_ANZAHL:
            break
        treffer = [e for e in suchen(q) if lizenz_ok(e) and e.get("source") in QUELLEN and e.get("url") and not e.get("mature")]
        # Länge: zwischen 1:40 und 5:30 Minuten (Openverse gibt Millisekunden an)
        treffer = [e for e in treffer if 100000 <= (e.get("duration") or 0) <= 330000]
        log(f"„{q}“: {len(treffer)} passende Treffer")
        neu_hier = 0
        for e in treffer:
            if len(lieder) >= ZIEL_ANZAHL or neu_hier >= 5:
                break
            kid = hashlib.sha1(e["id"].encode()).hexdigest()[:12]
            if kid in schon:
                continue
            schon.add(kid)
            titel = (e.get("title") or "").strip()[:80]
            kuenstler = (e.get("creator") or "").strip()[:60]
            if not titel or not kuenstler:
                continue
            roh = MUSIK / f"_roh_{kid}"
            ziel = MUSIK / f"m/{kid}.mp3"
            try:
                roh.write_bytes(holen(e["url"], 120))
                # Gleiche Lautstärke, Stille am Anfang/Ende weg, 96 kbit/s Stereo
                p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(roh), "-vn",
                                    "-af", "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse,loudnorm=I=-15:TP=-1.5:LRA=11,afade=t=in:d=0.3",
                                    "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "96k", str(ziel)], capture_output=True, timeout=300)
                if p.returncode or not ziel.exists():
                    raise RuntimeError(p.stderr.decode("utf8", "ignore")[:200])
            except Exception as ex:
                log(f"  ✗ {titel}: {ex}")
                ziel.unlink(missing_ok=True)
                continue
            finally:
                roh.unlink(missing_ok=True)
            l = dauer(ziel)
            if not 90 <= l <= 340:
                ziel.unlink(missing_ok=True)
                continue
            lizenz = {"cc0": "CC0 (gemeinfrei)", "pdm": "Public Domain", "by": f"CC BY {e.get('license_version') or ''}".strip()}[e["license"]]
            lieder.append({"id": kid, "datei": f"m/{kid}.mp3", "titel": titel, "kuenstler": kuenstler, "dauer": l, "stil": q,
                           "lizenz": lizenz, "lizenz_url": e.get("license_url", ""), "quelle_url": e.get("foreign_landing_url", ""),
                           "quelle": e.get("source", ""), "openverse_id": e["id"]})
            neu_hier += 1
            log(f"  ✓ {titel} – {kuenstler} ({lizenz}, {l:.0f} s)")
            time.sleep(1)
        time.sleep(12)

    # Übrig gebliebene Dateien ohne Eintrag löschen
    gebraucht = {m["datei"] for m in lieder}
    for f in (MUSIK / "m").glob("*.mp3"):
        if f"m/{f.name}" not in gebraucht:
            f.unlink()
    (MUSIK / "musik.json").write_text(json.dumps({"stand": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hinweis": "Freie Musik über Openverse (openverse.org). Lizenzen: CC0, Public Domain oder CC BY (Namensnennung) – die Namen werden im Radio und in der App genannt.",
        "lieder": lieder}, ensure_ascii=False, indent=1), "utf8")
    log(f"Fertig: {len(lieder)} Lieder in der Bibliothek.")
    if not lieder:
        sys.exit("Keine Musik gefunden.")


if __name__ == "__main__":
    main()
