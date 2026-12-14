#!/usr/bin/env python3
"""OMNIVIA Radio – Musik-Bibliothek mit freier Musik.

Läuft einmal pro Woche (und von Hand): .github/workflows/radio-musik.yml
  - Mit Jamendo-Schlüssel (Geheimnis JAMENDO_CLIENT_ID): Pop/Elektro-Songs MIT GESANG von Jamendo
    (Creative-Commons-Lizenzen, Namensnennung; OMNIVIA Radio ist kostenlos und ohne Werbung).
  - Ohne Schlüssel: Pop/Elektro über Openverse (nur CC0 / CC BY).
  - Lieder, die nicht mehr zum Senderstil passen (Jazz, Reggae, Klavier …), fliegen raus.
  - schreibt radio-musik/musik.json mit Titel, Künstler und Lizenz (für die Ansage und die Liste in der App).

Lied sperren: Kennung (id) in radio/musik-sperre.json eintragen – es fliegt beim nächsten Lauf raus.
"""

import hashlib
import html
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MUSIK = ROOT / "radio-musik"
JAMENDO = os.environ.get("JAMENDO_CLIENT_ID", "").strip()
ZIEL_ANZAHL = 110 if JAMENDO else 70
# Senderstil: gut gelaunter Pop / Elektro (wie ein junger Pop-Sender)
SUCHEN = ["pop", "pop song", "electropop", "dance pop", "indie pop", "synthpop", "pop rock", "electro house", "summer", "funk", "upbeat pop instrumental"]
JAMENDO_TAGS = ["pop", "electronic", "dance", "indiepop", "poprock", "electropop", "house", "funk"]
NICHT_STIL = re.compile(r"(metal|hardcore|grindcore|death|punk|noise|horror|dark|ambient|classical|piano|jazz|reggae|lofi|sleep|meditation|cinematic|soundtrack|christmas|xmas)", re.I)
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


def jamendo_treffer():
    """Pop/Elektro mit Gesang von Jamendo – zuerst die von Jamendo ausgewählten, dann die beliebtesten."""
    out, gesehen = [], set()
    for extra in ({"featured": 1}, {}):
        for offset in range(0, 600, 200):
            q = {"client_id": JAMENDO, "format": "json", "limit": 200, "offset": offset, "vocalinstrumental": "vocal",
                 "fuzzytags": "+".join(JAMENDO_TAGS), "order": "popularity_total", "include": "musicinfo licenses",
                 "audioformat": "mp32", "audiodlformat": "mp32", "durationbetween": "120_300", **extra}
            try:
                j = json.loads(holen("https://api.jamendo.com/v3.0/tracks/?" + urllib.parse.urlencode(q), 40))
            except Exception as e:
                log(f"  Jamendo ging nicht: {e}")
                break
            if (j.get("headers") or {}).get("status") != "success":
                log(f"  Jamendo: {(j.get('headers') or {}).get('error_message')}")
                break
            for t in j.get("results", []):
                mi = t.get("musicinfo") or {}
                tags = " ".join((mi.get("tags") or {}).get("genres", []) + (mi.get("tags") or {}).get("vartags", []))
                if t["id"] in gesehen or NICHT_STIL.search(tags + " " + t.get("name", "")) or mi.get("vocalinstrumental") == "instrumental":
                    continue
                gesehen.add(t["id"])
                out.append(t)
            if len(j.get("results", [])) < 200:
                break
            time.sleep(1)
    random.shuffle(out)
    log(f"Jamendo: {len(out)} passende Songs mit Gesang")
    return out


def lizenz_name(url):
    m = re.search(r"/licenses/([a-z\-]+)/([\d.]+)", url or "")
    return f"CC {m.group(1).upper()} {m.group(2)}" if m else "Creative Commons"


def laden(url, ziel):
    roh = ziel.with_suffix(".roh")
    try:
        roh.write_bytes(holen(url, 120))
        # Gleiche Lautstärke, Stille am Anfang/Ende weg, 96 kbit/s Stereo
        p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(roh), "-vn",
                            "-af", "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse,loudnorm=I=-14:TP=-1.5:LRA=9,afade=t=in:d=0.2",
                            "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "96k", str(ziel)], capture_output=True, timeout=300)
        if p.returncode or not ziel.exists():
            raise RuntimeError(p.stderr.decode("utf8", "ignore")[:200])
        return True
    except Exception as ex:
        log(f"  ✗ {ex}")
        ziel.unlink(missing_ok=True)
        return False
    finally:
        roh.unlink(missing_ok=True)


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
    # Lieder, die im aktuellen Sendeplan stehen, dürfen noch nicht gelöscht werden (sonst gäbe es Stille)
    plan = ROOT / "radio-ton-plan.json"
    im_plan = {x.get("d") for x in json.loads(plan.read_text("utf8")).get("plan", [])} if plan.exists() else set()
    passt = lambda m: m.get("quelle") == "jamendo-api" or (m.get("stil") in SUCHEN and not NICHT_STIL.search(m.get("titel", "")))
    lieder = [m for m in alt if m["id"] not in sperre and passt(m) and (MUSIK / m["datei"]).exists()]
    for m in alt:
        if (m["id"] in sperre or not passt(m)) and (MUSIK / m["datei"]).exists() and m["datei"] not in im_plan:
            (MUSIK / m["datei"]).unlink()
            log(f"{'Gesperrt' if m['id'] in sperre else 'Passt nicht zum Senderstil'} – entfernt: {m['titel']}")
    schon = {m["id"] for m in lieder} | sperre
    log(f"Vorhanden: {len(lieder)} Lieder")

    if JAMENDO:
        for t in jamendo_treffer():
            if len(lieder) >= ZIEL_ANZAHL:
                break
            kid = "j" + hashlib.sha1(str(t["id"]).encode()).hexdigest()[:11]
            if kid in schon:
                continue
            schon.add(kid)
            titel, kuenstler = html.unescape(t.get("name") or "").strip()[:80], html.unescape(t.get("artist_name") or "").strip()[:60]
            url = t.get("audiodownload") if t.get("audiodownload_allowed") and t.get("audiodownload") else t.get("audio")
            if not titel or not kuenstler or not url:
                continue
            ziel = MUSIK / f"m/{kid}.mp3"
            if not laden(url, ziel):
                continue
            l = dauer(ziel)
            if not 100 <= l <= 320:
                ziel.unlink(missing_ok=True)
                continue
            mi = t.get("musicinfo") or {}
            lieder.append({"id": kid, "datei": f"m/{kid}.mp3", "titel": titel, "kuenstler": kuenstler, "dauer": l,
                           "stil": " ".join((mi.get("tags") or {}).get("genres", [])[:3]) or "pop", "gesang": True, "sprache": mi.get("lang", ""),
                           "lizenz": lizenz_name(t.get("license_ccurl")), "lizenz_url": t.get("license_ccurl", ""),
                           "quelle_url": t.get("shareurl", ""), "quelle": "jamendo-api", "jamendo_id": t["id"]})
            log(f"  ✓ {titel} – {kuenstler} ({lieder[-1]['lizenz']}, {l:.0f} s)")
            time.sleep(0.5)

    suchen_liste = SUCHEN[:]
    random.shuffle(suchen_liste)
    for q in suchen_liste:
        if len(lieder) >= ZIEL_ANZAHL:
            break
        treffer = [e for e in suchen(q) if lizenz_ok(e) and e.get("source") in QUELLEN and e.get("url") and not e.get("mature")
                   and not NICHT_STIL.search(" ".join([e.get("title") or ""] + [str(g) for g in (e.get("genres") or [])] + [str(t.get("name", "")) for t in (e.get("tags") or [])]))]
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
            titel = html.unescape(e.get("title") or "").strip()[:80]
            kuenstler = html.unescape(e.get("creator") or "").strip()[:60]
            if not titel or not kuenstler:
                continue
            ziel = MUSIK / f"m/{kid}.mp3"
            if not laden(e["url"], ziel):
                continue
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
        if f"m/{f.name}" not in gebraucht and f"m/{f.name}" not in im_plan:
            f.unlink()
    (MUSIK / "musik.json").write_text(json.dumps({"stand": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hinweis": "Freie Musik von Jamendo (jamendo.com) und über Openverse (openverse.org) mit Creative-Commons-Lizenzen. "
                   "OMNIVIA Radio ist kostenlos und ohne Werbung; Künstler und Lizenzen werden in der App genannt.",
        "lieder": lieder}, ensure_ascii=False, indent=1), "utf8")
    log(f"Fertig: {len(lieder)} Lieder in der Bibliothek.")
    if not lieder:
        sys.exit("Keine Musik gefunden.")


if __name__ == "__main__":
    main()
