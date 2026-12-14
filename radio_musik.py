#!/usr/bin/env python3
"""OMNIVIA Radio – Musik-Bibliothek mit freier Musik (Creative Commons).

Läuft einmal pro Woche (und von Hand): .github/workflows/radio-musik.yml
Quellen (alle ohne Anmeldung, Jamendo zusätzlich mit Schlüssel):
  - Openverse (durchsucht u. a. Jamendo, ccMixter, Wikimedia) – Lizenzen CC0, CC BY, CC BY-SA, CC BY-NC, CC BY-NC-SA.
    „NC“ = nur nicht-kommerziell: passt, OMNIVIA Radio ist kostenlos und ohne Werbung. „ND“ (keine Bearbeitung) lassen wir weg.
  - ccMixter (ccmixter.org) – viele Songs mit Gesang
  - Internet Archive, Sammlung „netlabels“ – freie Alben kleiner Labels (nur Pop/Elektro)
  - Jamendo direkt, wenn das Geheimnis JAMENDO_CLIENT_ID gesetzt ist (Songs mit Gesang)
Senderstil: gut gelaunter Pop / Elektro. Was nicht passt (Jazz, Reggae, Klavier …), fliegt raus – aber erst, wenn es nicht
mehr im Sendeplan steht. Lied sperren: Kennung (id) in radio/musik-sperre.json eintragen.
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
ZIEL_ANZAHL = 190
MAX_NEU_PRO_LAUF = 170
SUCHEN = ["pop", "pop song", "pop vocal", "female vocals", "male vocals", "singer songwriter pop", "electropop", "dance pop", "indie pop",
          "synthpop", "pop rock", "electro house", "dance", "house music", "summer", "summer pop", "funk", "disco", "happy", "upbeat",
          "love song", "edm", "nu disco", "deutsch pop"]
JAMENDO_TAGS = ["pop", "electronic", "dance", "indiepop", "poprock", "electropop", "house", "funk"]
NICHT_STIL = re.compile(r"(metal|hardcore|grindcore|death|punk|noise|horror|dark|ambient|classical|klassik|piano|jazz|reggae|lofi|lo-fi|sleep|"
                        r"meditation|cinematic|soundtrack|christmas|xmas|weihnacht|drone|experimental|field recording|sound effect|sfx|"
                        r"loop|sample|test|karaoke|instrumental version|nsfw|explicit|fuck|shit|bitch|nigg|sex|drug|weed|kill)", re.I)
UA = {"User-Agent": "OMNIVIA-Radio/2.0 (https://kometenwerk.github.io/ND/)"}


def log(*a):
    print(*a, flush=True)


def holen(url, zeit=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=zeit) as r:
        return r.read()


def holen_json(url, zeit=40, versuche=3):
    for v in range(versuche):
        try:
            return json.loads(holen(url, zeit))
        except urllib.error.HTTPError as e:
            if e.code != 429:
                log(f"  {url[:80]} … {e}")
                return None
            time.sleep(40 * (v + 1))   # zu viele Anfragen – warten
        except Exception as e:
            log(f"  {url[:80]} … {e}")
            return None
    return None


# ---------- Lizenzen ----------
def lizenz_aus_url(url):
    """(erlaubt?, Name) aus einer Creative-Commons-Adresse."""
    u = (url or "").lower()
    if "publicdomain/zero" in u:
        return True, "CC0 (gemeinfrei)"
    if "publicdomain/mark" in u:
        return True, "Public Domain"
    m = re.search(r"/licenses/([a-z\-]+)/([\d.]+)", u)
    if not m:
        return False, ""
    art = m.group(1)
    return ("nd" not in art and art.startswith("by")), f"CC {art.upper()} {m.group(2)}"


def lizenz_ok(code):
    return code in ("cc0", "by", "by-sa", "by-nc", "by-nc-sa", "pdm")


def lizenz_name(code, version=""):
    return {"cc0": "CC0 (gemeinfrei)", "pdm": "Public Domain"}.get(code) or f"CC {code.upper()} {version or ''}".strip()


def kennung(*teile):
    return hashlib.sha1("|".join(str(t) for t in teile).encode()).hexdigest()[:12]


def passt_stil(*texte):
    return not NICHT_STIL.search(" ".join(str(t) for t in texte if t))


# ---------- Quellen: liefern Kandidaten {kid, url, titel, kuenstler, lizenz, lizenz_url, quelle_url, quelle, stil} ----------
def openverse():
    liste = SUCHEN[:]
    random.shuffle(liste)
    for q in liste:
        for seite in (1, 2):
            url = "https://api.openverse.org/v1/audio/?" + urllib.parse.urlencode(
                {"q": q, "license": "cc0,by,by-sa,by-nc,by-nc-sa,pdm", "category": "music", "page_size": 20, "page": seite})
            j = holen_json(url)
            treffer = (j or {}).get("results", [])
            n = 0
            for e in treffer:
                if not lizenz_ok(e.get("license")) or not e.get("url") or e.get("mature"):
                    continue
                if not 100000 <= (e.get("duration") or 0) <= 320000:
                    continue
                tags = [str(g) for g in (e.get("genres") or [])] + [str(t.get("name", "")) for t in (e.get("tags") or [])]
                if not passt_stil(e.get("title"), *tags):
                    continue
                n += 1
                yield {"kid": kennung(e["id"]), "url": e["url"], "titel": e.get("title"), "kuenstler": e.get("creator"),
                       "lizenz": lizenz_name(e["license"], e.get("license_version")), "lizenz_url": e.get("license_url", ""),
                       "quelle_url": e.get("foreign_landing_url", ""), "quelle": "openverse-" + str(e.get("source", "")), "stil": q}
            log(f"Openverse „{q}“ Seite {seite}: {n} passende")
            time.sleep(12)   # Openverse ohne Anmeldung: nur wenige Suchen pro Minute
            if len(treffer) < 20:
                break


def ccmixter():
    for tags in ["vocals,pop", "vocals,electronic", "female_vocals", "vocals,dance", "vocals,funky", "vocals,house", "singing"]:
        for offset in (0, 50):
            j = holen_json("https://ccmixter.org/api/query?" + urllib.parse.urlencode(
                {"f": "json", "tags": tags, "sort": "rank", "limit": 50, "offset": offset}))
            if not isinstance(j, list):
                break
            n = 0
            for u in j:
                ok, lname = lizenz_aus_url(u.get("license_url"))
                if not ok:
                    continue
                datei = next((f for f in (u.get("files") or []) if str(f.get("download_url", "")).lower().endswith(".mp3")), None)
                if not datei:
                    continue
                extra = u.get("upload_extra") if isinstance(u.get("upload_extra"), dict) else {}
                if not passt_stil(u.get("upload_name"), u.get("upload_tags"), extra.get("usertags")):
                    continue
                n += 1
                yield {"kid": "c" + kennung(u.get("upload_id") or datei["download_url"])[:11], "url": datei["download_url"],
                       "titel": u.get("upload_name"), "kuenstler": u.get("user_real_name") or u.get("user_name"),
                       "lizenz": lname, "lizenz_url": u.get("license_url", ""), "quelle_url": u.get("file_page_url", ""),
                       "quelle": "ccmixter", "stil": tags.replace(",", " "), "gesang": True}
            log(f"ccMixter „{tags}“ ab {offset}: {n} passende")
            time.sleep(2)
            if len(j) < 50:
                break


def internet_archive():
    q = ('collection:netlabels AND mediatype:audio AND licenseurl:*creativecommons* AND '
         '(subject:pop OR subject:electropop OR subject:"synth pop" OR subject:"indie pop" OR subject:dance OR subject:house OR subject:disco)')
    j = holen_json("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
        {"q": q, "fl[]": ["identifier", "title", "creator", "licenseurl", "subject"], "rows": 120, "output": "json", "sort[]": "downloads desc"}, doseq=True))
    alben = ((j or {}).get("response") or {}).get("docs", [])
    random.shuffle(alben)
    log(f"Internet Archive: {len(alben)} Alben")
    for a in alben:
        ok, lname = lizenz_aus_url(a.get("licenseurl"))
        if not ok or not passt_stil(a.get("title"), a.get("subject")):
            continue
        meta = holen_json(f"https://archive.org/metadata/{urllib.parse.quote(a['identifier'])}", 30)
        if not meta:
            continue
        stuecke = []
        for f in meta.get("files", []):
            if f.get("format") not in ("VBR MP3", "MP3", "128Kbps MP3") or not str(f.get("name", "")).lower().endswith(".mp3"):
                continue
            try:
                ln = str(f.get("length") or 0)
                laenge = sum(float(x) * 60 ** i for i, x in enumerate(reversed(ln.split(":"))))
            except ValueError:
                laenge = 0
            if 110 <= laenge <= 320 and passt_stil(f.get("title"), f.get("name")):
                stuecke.append(f)
        random.shuffle(stuecke)
        kuenstler = a.get("creator") if isinstance(a.get("creator"), str) else ", ".join(a.get("creator") or [])
        for f in stuecke[:2]:   # höchstens 2 Lieder pro Album – damit es bunt bleibt
            titel = f.get("title") or re.sub(r"^\d+[\s._-]*", "", Path(f["name"]).stem).replace("_", " ")
            yield {"kid": "a" + kennung(a["identifier"], f["name"])[:11],
                   "url": f"https://archive.org/download/{urllib.parse.quote(a['identifier'])}/{urllib.parse.quote(f['name'])}",
                   "titel": titel, "kuenstler": f.get("artist") or f.get("creator") or kuenstler, "lizenz": lname,
                   "lizenz_url": a.get("licenseurl", ""), "quelle_url": f"https://archive.org/details/{a['identifier']}",
                   "quelle": "internet-archive", "stil": "netlabel pop"}
        time.sleep(1)


def jamendo():
    if not JAMENDO:
        return
    gesehen = set()
    for extra in ({"featured": 1}, {}):
        for offset in range(0, 600, 200):
            q = {"client_id": JAMENDO, "format": "json", "limit": 200, "offset": offset, "vocalinstrumental": "vocal",
                 "fuzzytags": "+".join(JAMENDO_TAGS), "order": "popularity_total", "include": "musicinfo licenses",
                 "audioformat": "mp32", "audiodlformat": "mp32", "durationbetween": "120_300", **extra}
            j = holen_json("https://api.jamendo.com/v3.0/tracks/?" + urllib.parse.urlencode(q))
            if not j or (j.get("headers") or {}).get("status") != "success":
                log(f"  Jamendo: {((j or {}).get('headers') or {}).get('error_message')}")
                return
            for t in j.get("results", []):
                mi = t.get("musicinfo") or {}
                tags = (mi.get("tags") or {}).get("genres", []) + (mi.get("tags") or {}).get("vartags", [])
                ok, lname = lizenz_aus_url(t.get("license_ccurl"))
                url = t.get("audiodownload") if t.get("audiodownload_allowed") and t.get("audiodownload") else t.get("audio")
                if t["id"] in gesehen or not ok or not url or not passt_stil(t.get("name"), *tags) or mi.get("vocalinstrumental") == "instrumental":
                    continue
                gesehen.add(t["id"])
                yield {"kid": "j" + kennung(t["id"])[:11], "url": url, "titel": t.get("name"), "kuenstler": t.get("artist_name"),
                       "lizenz": lname, "lizenz_url": t.get("license_ccurl", ""), "quelle_url": t.get("shareurl", ""),
                       "quelle": "jamendo-api", "stil": " ".join(tags[:3]) or "pop", "gesang": True}
            if len(j.get("results", [])) < 200:
                break
            time.sleep(1)


def gemischt(*quellen):
    """Abwechselnd aus allen Quellen nehmen, damit die Bibliothek bunt wird."""
    laeufer = [q() for q in quellen]
    while laeufer:
        for g in list(laeufer):
            try:
                yield next(g)
            except StopIteration:
                laeufer.remove(g)
            except Exception as e:
                log(f"  Quelle ging nicht: {e}")
                laeufer.remove(g)


# ---------- Laden ----------
def dauer(datei):
    q = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(datei)], capture_output=True, text=True)
    try:
        return round(float(q.stdout.strip()), 2)
    except ValueError:
        return 0.0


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


def main():
    MUSIK.mkdir(exist_ok=True)
    (MUSIK / "m").mkdir(exist_ok=True)
    sperre = set(json.loads((ROOT / "radio/musik-sperre.json").read_text("utf8")).get("gesperrt", [])) if (ROOT / "radio/musik-sperre.json").exists() else set()
    alt = json.loads((MUSIK / "musik.json").read_text("utf8")).get("lieder", []) if (MUSIK / "musik.json").exists() else []
    # Lieder, die im aktuellen Sendeplan stehen, dürfen noch nicht gelöscht werden (sonst gäbe es Stille)
    plan = ROOT / "radio-ton-plan.json"
    im_plan = {x.get("d") for x in json.loads(plan.read_text("utf8")).get("plan", [])} if plan.exists() else set()
    lieder = [m for m in alt if m["id"] not in sperre and passt_stil(m.get("titel")) and (MUSIK / m["datei"]).exists()]
    for m in alt:
        if (m["id"] in sperre or not passt_stil(m.get("titel"))) and (MUSIK / m["datei"]).exists() and m["datei"] not in im_plan:
            (MUSIK / m["datei"]).unlink()
            log(f"{'Gesperrt' if m['id'] in sperre else 'Passt nicht zum Senderstil'} – entfernt: {m['titel']}")
    schon = {m["id"] for m in lieder} | sperre
    titel_schon = {(m["titel"].lower(), m["kuenstler"].lower()) for m in lieder}
    pro_kuenstler = {}
    for m in lieder:
        pro_kuenstler[m["kuenstler"].lower()] = pro_kuenstler.get(m["kuenstler"].lower(), 0) + 1
    log(f"Vorhanden: {len(lieder)} Lieder")

    neu = 0
    for c in gemischt(jamendo, ccmixter, openverse, internet_archive):
        if len(lieder) >= ZIEL_ANZAHL or neu >= MAX_NEU_PRO_LAUF:
            break
        titel = html.unescape(str(c.get("titel") or "")).strip()[:80]
        kuenstler = html.unescape(str(c.get("kuenstler") or "")).strip()[:60]
        if not titel or not kuenstler or c["kid"] in schon or (titel.lower(), kuenstler.lower()) in titel_schon:
            continue
        if pro_kuenstler.get(kuenstler.lower(), 0) >= 4:   # nicht zu viel vom selben Künstler
            continue
        schon.add(c["kid"])
        ziel = MUSIK / f"m/{c['kid']}.mp3"
        if not laden(c["url"], ziel):
            continue
        l = dauer(ziel)
        if not 100 <= l <= 330:
            ziel.unlink(missing_ok=True)
            continue
        eintrag = {"id": c["kid"], "datei": f"m/{c['kid']}.mp3", "titel": titel, "kuenstler": kuenstler, "dauer": l, "stil": c.get("stil", ""),
                   "lizenz": c["lizenz"], "lizenz_url": c.get("lizenz_url", ""), "quelle_url": c.get("quelle_url", ""), "quelle": c["quelle"]}
        if c.get("gesang"):
            eintrag["gesang"] = True
        lieder.append(eintrag)
        titel_schon.add((titel.lower(), kuenstler.lower()))
        pro_kuenstler[kuenstler.lower()] = pro_kuenstler.get(kuenstler.lower(), 0) + 1
        neu += 1
        log(f"  ✓ [{c['quelle']}] {titel} – {kuenstler} ({c['lizenz']}, {l:.0f} s)")
        time.sleep(0.5)

    # Übrig gebliebene Dateien ohne Eintrag löschen
    gebraucht = {m["datei"] for m in lieder}
    for f in (MUSIK / "m").glob("*.mp3"):
        if f"m/{f.name}" not in gebraucht and f"m/{f.name}" not in im_plan:
            f.unlink()
    (MUSIK / "musik.json").write_text(json.dumps({"stand": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hinweis": "Freie Musik mit Creative-Commons-Lizenzen (teils nur nicht-kommerziell) über Openverse, ccMixter, Internet Archive und Jamendo. "
                   "OMNIVIA Radio ist kostenlos und ohne Werbung; Künstler und Lizenzen werden in der App genannt.",
        "lieder": lieder}, ensure_ascii=False, indent=1), "utf8")
    quellen = {}
    for m in lieder:
        quellen[m.get("quelle", "?")] = quellen.get(m.get("quelle", "?"), 0) + 1
    log(f"Fertig: {len(lieder)} Lieder in der Bibliothek ({neu} neu). Quellen: {quellen}")
    if not lieder:
        sys.exit("Keine Musik gefunden.")


if __name__ == "__main__":
    main()
