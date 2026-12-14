#!/usr/bin/env python3
"""OMNIVIA Radio – 24 Stunden am Tag, nach Sendeplan (wie ein echter Sender).

Läuft jede Stunde (.github/workflows/radio.yml):
  - liest den bisherigen Sendeplan (Zweig „radio-ton“) und behält alles bis zur nächsten vollen Stunde,
  - plant die nächsten 3 Stunden neu: Nachrichten aus data/news.json (dieselben wie im Heft),
    Wetter (Open-Meteo), Wissen (data/wissen.json), Rätsel, Fakten, „Heute vor … Jahren“ (Wikipedia),
    OMNIVIA-Ecke und freie Musik (Zweig „radio-musik“, siehe radio_musik.py),
  - spricht alle neuen Texte mit Piper ein und schreibt radio-ton/sendeplan.json.

Alle hören dasselbe zur selben Zeit: Der Player rechnet aus der Uhrzeit aus, was gerade läuft.
Nachts (22–6 Uhr) läuft fast nur Musik, jede volle Stunde kurze Nachrichten.
"""

import datetime as dt
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
TON = ROOT / "radio-ton"          # gesprochene Teile + Sendeplan (Zweig radio-ton)
MUSIK = ROOT / "radio-musik"      # Musik-Bibliothek (Zweig radio-musik)
DATEN = ROOT / "radio"            # Rätsel, Fakten, Wissen-Ersatz (im Haupt-Zweig)
STIMMEN = ROOT / ".stimmen"
BERLIN = ZoneInfo("Europe/Berlin")
REPO = os.environ.get("GITHUB_REPOSITORY", "kometenwerk/ND")
BASIS = {"s": f"https://raw.githubusercontent.com/{REPO}/radio-ton/", "m": f"https://raw.githubusercontent.com/{REPO}/radio-musik/"}
STUNDEN_VORAUS = 3
STIMME = {"modell": ["de_DE-thorsten-high", "de_DE-thorsten-medium"], "tempo": 1.0}
TAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]
ZAHLWORT = {0: "null", 1: "ein", 2: "zwei", 3: "drei", 4: "vier", 5: "fünf", 6: "sechs", 7: "sieben", 8: "acht", 9: "neun", 10: "zehn", 11: "elf", 12: "zwölf",
            13: "dreizehn", 14: "vierzehn", 15: "fünfzehn", 16: "sechzehn", 17: "siebzehn", 18: "achtzehn", 19: "neunzehn", 20: "zwanzig", 21: "einundzwanzig",
            22: "zweiundzwanzig", 23: "dreiundzwanzig"}
WETTER = {0: "sonnig", 1: "meist sonnig", 2: "wechselnd bewölkt", 3: "bedeckt", 45: "neblig", 48: "neblig", 51: "leichter Nieselregen", 53: "Nieselregen",
          55: "Nieselregen", 56: "gefrierender Nieselregen", 57: "gefrierender Nieselregen", 61: "leichter Regen", 63: "Regen", 65: "starker Regen",
          66: "gefrierender Regen", 67: "gefrierender Regen", 71: "leichter Schneefall", 73: "Schneefall", 75: "starker Schneefall", 77: "Schneegriesel",
          80: "Regenschauer", 81: "Regenschauer", 82: "kräftige Schauer", 85: "Schneeschauer", 86: "Schneeschauer", 95: "Gewitter", 96: "Gewitter mit Hagel", 99: "Gewitter mit Hagel"}
STAEDTE = [("Freiburg", 47.999, 7.842), ("Berlin", 52.52, 13.405), ("Hamburg", 53.551, 9.994), ("München", 48.137, 11.575), ("Köln", 50.938, 6.96)]
SCHLIMM = re.compile(r"(krieg|anschlag|getötet|tote\b|toten|mord|bombe|massaker|hinricht|terror|attentat|völkermord|deport|pogrom|erschoss|hingerichtet|vergewalt|selbstmord|suizid|absturz|katastrophe|epidemie|pandemie)", re.I)


def log(*a):
    print(*a, flush=True)


def holen(url, zeit=30, roh=False):
    req = urllib.request.Request(url, headers={"User-Agent": "OMNIVIA-Radio/1.0 (https://kometenwerk.github.io)"})
    with urllib.request.urlopen(req, timeout=zeit) as r:
        b = r.read()
    return b if roh else json.loads(b.decode("utf8"))


def json_lesen(p, standard):
    try:
        return json.loads(Path(p).read_text("utf8"))
    except Exception:
        return standard


def zahl_sprechen(n):
    return ZAHLWORT.get(n, str(n))


def sprechbar(text):
    t = str(text or "")
    for a, b in [("–", ","), ("—", ","), ("„", ""), ("“", ""), ("”", ""), ("»", ""), ("«", ""), ('"', ""), ("%", " Prozent"), ("&", " und "), ("…", "."), ("°C", " Grad"), ("°", " Grad")]:
        t = t.replace(a, b)
    t = re.sub(r"\bz\.\s?B\.", "zum Beispiel", t)
    t = re.sub(r"\bu\.\s?a\.", "unter anderem", t)
    t = re.sub(r"\bca\.", "circa", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if not t or t[-1] in ".!?" else t + "."


def datum_text(t):
    return f"{TAGE[t.weekday()]}, der {t.day}. {MONATE[t.month - 1]}"


# ---------- Ton ----------
def ff(args, eingabe=None):
    p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], input=eingabe, capture_output=True, timeout=600)
    if p.returncode:
        raise RuntimeError("ffmpeg: " + p.stderr.decode("utf8", "ignore")[:300])


def dauer(datei):
    q = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(datei)], capture_output=True, text=True)
    try:
        return round(float(q.stdout.strip()), 2)
    except ValueError:
        return 0.0


class Sprecher:
    def __init__(self):
        from piper import PiperVoice
        from piper.download_voices import download_voice
        STIMMEN.mkdir(parents=True, exist_ok=True)
        self.voice = None
        for name in STIMME["modell"]:
            try:
                d = STIMMEN / f"{name}.onnx"
                if not d.exists():
                    log(f"Lade Stimme {name} …")
                    download_voice(name, STIMMEN)
                self.voice = PiperVoice.load(d)
                break
            except Exception as e:
                log(f"Stimme {name} geht nicht: {e}")
        if not self.voice:
            sys.exit("Keine Stimme verfügbar.")
        self.neu = 0

    def sprich(self, text):
        """Spricht text ein (oder nimmt die schon vorhandene Datei). Gibt (datei, dauer) zurück."""
        from piper.config import SynthesisConfig
        t = sprechbar(text)
        name = "s/" + hashlib.sha1(("v1|" + t).encode("utf8")).hexdigest()[:14] + ".mp3"
        ziel = TON / name
        if ziel.exists() and ziel.stat().st_size > 1000:
            return name, dauer(ziel)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        v = self.voice
        conf = SynthesisConfig(length_scale=(getattr(v.config, "length_scale", 1.0) or 1.0) * STIMME["tempo"], noise_scale=0.6, noise_w_scale=0.8, normalize_audio=True)
        pcm = b"".join(c.audio_int16_bytes for c in v.synthesize(t, conf))
        ff(["-f", "s16le", "-ar", str(v.config.sample_rate), "-ac", "1", "-i", "pipe:0",
            "-af", "apad=pad_dur=0.35,highpass=f=70,acompressor=threshold=-20dB:ratio=3:attack=8:release=200,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "64k", str(ziel)], pcm)
        self.neu += 1
        return name, dauer(ziel)


def jingles():
    """Selbst gebaute Töne (keine fremde Musik)."""
    out = {}
    noten = [523.25, 659.25, 783.99, 1046.5]
    melodie = "+".join(f"0.25*sin(2*PI*{f}*t)*between(t,{i * 0.16},{i * 0.16 + 0.7})*exp(-4*(t-{i * 0.16}))" for i, f in enumerate(noten))
    teppich = "0.06*sin(2*PI*130.81*t)+0.05*sin(2*PI*196*t)+0.04*sin(2*PI*261.63*t)"
    arten = {
        "kennung": f"aevalsrc='{melodie}+({teppich})*min(1,t/0.3)*max(0,1-(t-1.4)/0.6)':s=44100:d=2",
        "nachrichten": "aevalsrc='0.22*sin(2*PI*880*t)*exp(-3*t)*lt(t,0.6)+0.22*sin(2*PI*660*(t-0.25))*between(t,0.25,1)*exp(-3*(t-0.25))+0.22*sin(2*PI*990*(t-0.5))*between(t,0.5,2)*exp(-2.5*(t-0.5))':s=44100:d=2.2",
        "uebergang": "aevalsrc='0.22*sin(2*PI*880*t)*exp(-5*t)+0.18*sin(2*PI*1318.5*(t-0.12))*between(t,0.12,2)*exp(-5*(t-0.12))':s=44100:d=0.9",
        "raetsel": "aevalsrc='" + "+".join(f"0.2*sin(2*PI*{f}*(t-{i * 0.12}))*between(t,{i * 0.12},{i * 0.12 + 0.5})*exp(-6*(t-{i * 0.12}))" for i, f in enumerate([392, 523.25, 392, 659.25, 783.99])) + "':s=44100:d=1.4",
    }
    for name, quelle in arten.items():
        d = TON / f"j/{name}.mp3"
        if not d.exists():
            d.parent.mkdir(parents=True, exist_ok=True)
            ff(["-f", "lavfi", "-i", quelle, "-af", "aecho=0.6:0.5:60:0.2,loudnorm=I=-18:TP=-2", "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "64k", str(d)])
        out[name] = (f"j/{name}.mp3", dauer(d))
    return out


# ---------- Inhalte ----------
def nachrichten():
    n = json_lesen(ROOT / "data/news.json", {}).get("nachrichten", [])
    n = [x for x in n if x.get("titel")]
    sport = [x for x in n if x.get("rubrik") == "Sport"][:1]
    rest = [x for x in n if x.get("rubrik") != "Sport"]
    eil = [x for x in rest if x.get("eil")]
    haupt = (eil + [x for x in rest if not x.get("eil")])[:5] + sport
    return haupt


def nachrichten_text(haupt, stunde, kurz=False):
    if not haupt:
        return f"Es ist {zahl_sprechen(stunde)} Uhr. Gerade gibt es keine neuen Nachrichten. Mehr im Nachrichten-Heft."
    if kurz:
        return f"Die Nachrichten in Kürze. " + " … ".join(sprechbar(x["titel"]) for x in haupt[:3]) + " Mehr dazu im Nachrichten-Heft."
    teile = [f"OMNIVIA Radio, es ist {zahl_sprechen(stunde)} Uhr. Die Nachrichten."]
    for x in haupt:
        teile.append(sprechbar(x["titel"]) + " " + sprechbar(x.get("vorspann", "")))
    teile.append("Alle Hintergründe und Quellen findest du im Nachrichten-Heft.")
    return " … ".join(teile)


def wetter_text(kurz=False):
    url = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(str(s[1]) for s in STAEDTE) + "&longitude=" + ",".join(str(s[2]) for s in STAEDTE)
           + "&current=temperature_2m,weather_code&daily=temperature_2m_max,temperature_2m_min&timezone=Europe%2FBerlin&forecast_days=1")
    try:
        j = holen(url)
        j = j if isinstance(j, list) else [j]
    except Exception as e:
        log(f"Wetter nicht erreichbar: {e}")
        return None
    grad = lambda x: f"minus {abs(round(x))}" if round(x) < 0 else str(round(x))
    teile = []
    for (name, _, _), w in zip(STAEDTE, j):
        c, d = w["current"], w["daily"]
        teile.append(f"{name} {grad(c['temperature_2m'])} Grad, {WETTER.get(c['weather_code'], 'wechselhaft')}" + ("" if kurz else f", später bis {grad(d['temperature_2m_max'][0])} Grad"))
    return ("Das Wetter. " if not kurz else "Kurz zum Wetter: ") + ". ".join(teile) + "."


def wissen_stuecke():
    s = json_lesen(ROOT / "data/wissen.json", {}).get("stuecke", [])
    out = []
    for x in s:
        text = x.get("vorspann", "")
        for abschnitt in (x.get("artikel") or [])[:1]:
            text += " " + " ".join((abschnitt.get("absaetze") or [])[:2])
        woerter = text.split()
        if len(woerter) > 260:
            text = " ".join(woerter[:260])
            text = text[: text.rfind(".") + 1] or text
        if x.get("titel") and len(woerter) > 40:
            out.append({"id": x.get("id") or x["titel"], "titel": x["titel"], "text": text})
    return out


_heute_cache = None
def heute_vor(jetzt):
    """Ein Ereignis von heute aus Wikipedia (freundliche Themen: Wissenschaft, Technik, Kultur, Sport)."""
    global _heute_cache
    if _heute_cache is not None:
        return _heute_cache
    _heute_cache = []
    try:
        j = holen(f"https://api.wikimedia.org/feed/v1/wikipedia/de/onthisday/selected/{jetzt.month:02d}/{jetzt.day:02d}", 20)
        for e in j.get("selected", []):
            t, jahr = e.get("text", ""), e.get("year")
            if not t or not isinstance(jahr, int) or SCHLIMM.search(t) or jahr > jetzt.year - 1:
                continue
            _heute_cache.append({"jahr": jahr, "text": t})
    except Exception as e:
        log(f"Wikipedia nicht erreichbar: {e}")
    return _heute_cache


def apps_liste():
    try:
        return [a for a in holen("https://kometenwerk.github.io/shared/thorsten/apps.json", 20)["apps"] if a.get("status") == "fertig"]
    except Exception:
        return []


# ---------- Musik ----------
class Musik:
    def __init__(self, zuletzt):
        # Nur die Liste wird gebraucht – die Lieder selbst liegen im Zweig radio-musik
        gesperrt = set(json_lesen(DATEN / "musik-sperre.json", {}).get("gesperrt", []))
        self.lieder = [m for m in json_lesen(MUSIK / "musik.json", {}).get("lieder", []) if m.get("datei") and m.get("dauer") and m.get("id") not in gesperrt]
        self.zuletzt = dict(zuletzt)   # datei -> Zeit, wann zuletzt gespielt
        log(f"Musik-Bibliothek: {len(self.lieder)} Lieder")

    def naechstes(self, t, passend_bis=None):
        if not self.lieder:
            return None
        frisch = sorted(self.lieder, key=lambda m: self.zuletzt.get(m["datei"], 0))
        kandidaten = frisch[: max(3, len(frisch) // 3)]
        if passend_bis is not None:
            gut = [m for m in frisch if m["dauer"] <= passend_bis + 45]
            if gut:
                kandidaten = sorted(gut[: max(3, len(gut) // 2)], key=lambda m: abs(passend_bis - m["dauer"]))[:3]
        m = random.choice(kandidaten)
        self.zuletzt[m["datei"]] = t
        return m


# ---------- Sendeplan ----------
class Planer:
    def __init__(self, sp, j, musik, jetzt):
        self.sp, self.j, self.musik, self.jetzt = sp, j, musik, jetzt
        self.haupt = nachrichten()
        self.wissen = wissen_stuecke()
        self.raetsel = json_lesen(DATEN / "raetsel.json", {}).get("raetsel", [])
        self.fakten = json_lesen(DATEN / "fakten.json", {}).get("fakten", [])
        self.apps = apps_liste()
        self.wetter_lang = wetter_text()
        self.wetter_kurz = wetter_text(True)
        self.items = []

    def wort(self, t, text, art, titel, **mehr):
        d, l = self.sp.sprich(text)
        self.items.append({"t": round(t, 2), "l": l, "d": d, "art": art, "titel": titel, "text": sprechbar(text), **mehr})
        return t + l

    def ton(self, t, name, art="jingle", titel="OMNIVIA Radio"):
        d, l = self.j[name]
        self.items.append({"t": round(t, 2), "l": l, "d": d, "art": art, "titel": titel})
        return t + l

    def lied(self, t, passend_bis=None, ansagen=True):
        m = self.musik.naechstes(t, passend_bis)
        if not m:
            return self.ton(t, "uebergang")
        self.items.append({"t": round(t, 2), "l": m["dauer"], "d": m["datei"], "art": "musik", "titel": m["titel"], "kuenstler": m["kuenstler"],
                           "lizenz": m.get("lizenz", ""), "lizenz_url": m.get("lizenz_url", ""), "quelle": m.get("quelle_url", "")})
        t += m["dauer"]
        if ansagen and random.random() < 0.45:
            t = self.wort(t, random.choice(["Das war {t} von {k}.", "Gerade lief {t} von {k}.", "{t} von {k} – freie Musik auf OMNIVIA Radio."]).format(t=m["titel"], k=m["kuenstler"]),
                          "moderation", "Moderation")
        return t

    def musik_bis(self, t, ende, ansagen=True):
        """Musik spielen, bis die Zeit ende erreicht ist (das letzte Lied wird passend ausgesucht)."""
        while ende - t > 60:
            if not self.musik.lieder:
                return t   # noch keine Musik: Pause bis zum nächsten Teil
            rest = ende - t
            t = self.lied(t, rest if rest < 420 else None, ansagen)
        return t

    def stunde(self, h0):
        """Plant eine Stunde ab h0 (datetime, volle Stunde). Gibt das Ende zurück."""
        h = h0.hour
        start = h0.timestamp()
        # Direkt an das Vorherige anschließen (keine Stille). Endet es ein paar Sekunden vor der vollen Stunde,
        # kommen die Nachrichten eben so viel früher – wie bei echten Sendern.
        vorher = self.items[-1]["t"] + self.items[-1]["l"] if self.items else None
        t = vorher if vorher is not None and vorher > start - 120 else start
        ende = start + 3600
        nacht = h >= 22 or h < 6
        rnd = random.Random(int(start))
        # volle Stunde: Nachrichten
        t = self.ton(t, "nachrichten", "jingle", "Nachrichten")
        if nacht:
            t = self.wort(t, f"OMNIVIA Radio, es ist {zahl_sprechen(h)} Uhr. " + nachrichten_text(self.haupt, h, kurz=True), "nachrichten", "Nachrichten in Kürze")
            if self.wetter_kurz and h in (22, 5):
                t = self.wort(t, self.wetter_kurz, "wetter", "Wetter")
            t = self.wort(t, rnd.choice(["Hier ist OMNIVIA Nachtmusik. Lehn dich zurück.", "OMNIVIA Nachtmusik. Ruhige Musik für die Nacht.", "Du hörst OMNIVIA Nachtmusik."]), "show", "OMNIVIA Nachtmusik")
            t = self.musik_bis(t, start + 1500, ansagen=False)
            t = self.ton(t, "kennung")
            t = self.musik_bis(t, start + 3000, ansagen=False)
            t = self.ton(t, "kennung")
            return self.musik_bis(t, ende, ansagen=False)

        t = self.wort(t, nachrichten_text(self.haupt, h), "nachrichten", "Nachrichten", quellen=[x.get("id") for x in self.haupt])
        if self.wetter_lang:
            t = self.wort(t, self.wetter_lang, "wetter", "Wetter")
        gruss = "Guten Morgen! " if h < 10 else "Guten Abend! " if h >= 18 else ""
        musik_am_stueck = h in (13, 17, 20)
        if musik_am_stueck:
            t = self.wort(t, gruss + "Und jetzt: Musik am Stück. Eine halbe Stunde nur Musik, ganz ohne Quatschen.", "show", "Musik am Stück")
            t = self.musik_bis(t, start + 1900, ansagen=False)
            t = self.ton(t, "kennung")
        else:
            t = self.wort(t, gruss + rnd.choice(["Du hörst OMNIVIA Radio. Nachrichten, Wissen und gute Musik.", "OMNIVIA Radio – schön, dass du dabei bist.",
                                                 "Hier ist OMNIVIA Radio. Gleich gibt's Musik, und danach wird's spannend."]), "moderation", "Moderation")
            t = self.lied(t)
            # Rätsel der Stunde
            r = self.raetsel[(int(start) // 3600) % len(self.raetsel)] if self.raetsel else None
            if r:
                t = self.ton(t, "raetsel", "jingle", "Rätsel der Stunde")
                t = self.wort(t, f"Das Rätsel der Stunde: {r['frage']} Denk mal drüber nach – die Lösung gibt's nach der Musik.", "raetsel", "Rätsel der Stunde")
            t = self.lied(t)
            t = self.lied(t)
            if r:
                t = self.wort(t, f"Die Lösung vom Rätsel: {r['antwort']}", "raetsel", "Rätsel: die Lösung")
            # Wissen oder Heute vor …
            if self.wissen and h % 2 == 0:
                w = self.wissen[(int(start) // 7200) % len(self.wissen)]
                t = self.wort(t, f"Und jetzt: Warum eigentlich? Heute: {w['titel']} {w['text']}", "wissen", "Warum eigentlich: " + w["titel"])
            else:
                hv = heute_vor(dt.datetime.fromtimestamp(start, BERLIN))
                if hv:
                    e = hv[(int(start) // 3600) % len(hv)]
                    vor = dt.datetime.fromtimestamp(start, BERLIN).year - e["jahr"]
                    t = self.wort(t, f"Heute vor {vor} Jahren. Im Jahr {e['jahr']}: {e['text']} So steht es bei Wikipedia.", "heute", f"Heute vor {vor} Jahren")
            t = self.musik_bis(t, start + 1740)
        # halbe Stunde: Kurz-Nachrichten
        t = self.ton(t, "nachrichten", "jingle", "Nachrichten")
        t = self.wort(t, f"Es ist {zahl_sprechen(h)} Uhr dreißig. " + nachrichten_text(self.haupt, h, kurz=True), "nachrichten", "Nachrichten in Kürze")
        t = self.lied(t)
        if self.fakten:
            f = self.fakten[(int(start) // 3600 + 7) % len(self.fakten)]
            t = self.wort(t, f"Schon gewusst? {f}", "fakt", "Schon gewusst?")
        t = self.lied(t)
        if self.apps and h % 3 == 1:
            a = self.apps[(int(start) // 10800) % len(self.apps)]
            punkte = [p for p in a.get("punkte", []) if p][:3]
            t = self.wort(t, f"Die OMNIVIA-Ecke. Heute: {a['name']}." + (" " + ", ".join(punkte) + "." if punkte else "") + " Kostenlos auf kometenwerk punkt github punkt io.", "ecke", "OMNIVIA-Ecke: " + a["name"])
        t = self.ton(t, "kennung")
        return self.musik_bis(t, ende)


def main():
    jetzt = dt.datetime.now(BERLIN)
    TON.mkdir(exist_ok=True)
    alt = json_lesen(TON / "sendeplan.json", {})
    naechste = (jetzt.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1))
    behalten = [x for x in alt.get("plan", []) if x["t"] < naechste.timestamp() and x["t"] + x["l"] > jetzt.timestamp() - 3 * 3600]
    zuletzt = {}
    for x in alt.get("plan", []):
        if x.get("art") == "musik":
            zuletzt[x["d"]] = x["t"]
    if not behalten:
        log("Kein alter Plan – fange mit der aktuellen Stunde an.")
        naechste = jetzt.replace(minute=0, second=0, microsecond=0)

    sp = Sprecher()
    musik = Musik(zuletzt)
    p = Planer(sp, jingles(), musik, jetzt)
    p.items = list(behalten)
    for i in range(STUNDEN_VORAUS + (0 if behalten else 1)):
        h0 = naechste + dt.timedelta(hours=i)
        p.stunde(h0)
        log(f"  {h0:%H} Uhr geplant ({sum(1 for x in p.items if x['t'] >= h0.timestamp())} Teile)")

    plan = [x for x in p.items]
    (TON / "sendeplan.json").write_text(json.dumps({"stand": jetzt.isoformat(timespec="seconds"), "basis": BASIS,
                                                     "hinweis": "Wird jede Stunde neu geplant. Alle Stimmen sind Computerstimmen (Piper). Musik: freie Lizenzen (siehe musik.json im Zweig radio-musik).",
                                                     "plan": plan}, ensure_ascii=False, separators=(",", ":")), "utf8")
    # Alte gesprochene Dateien wegräumen
    gebraucht = {x["d"] for x in plan}
    weg = 0
    for f in (TON / "s").glob("*.mp3"):
        if f"s/{f.name}" not in gebraucht:
            f.unlink(); weg += 1
    ende = dt.datetime.fromtimestamp(plan[-1]["t"] + plan[-1]["l"], BERLIN)
    log(f"Fertig: {len(plan)} Teile bis {ende:%d.%m. %H:%M}, {sp.neu} neu eingesprochen, {weg} alte Dateien gelöscht.")


if __name__ == "__main__":
    main()
