#!/usr/bin/env python3
"""OMNIVIA Radio – 24 Stunden am Tag, nach Sendeplan, mit echtem Radio-Klang.

Läuft jede Stunde (.github/workflows/radio.yml) und plant die nächsten 3 Stunden.

Wie ein echter Sender klingt (und was dieses Programm dafür macht):
  - Senderkennungen („Sweeper“): Stimme + Musik + Effekt. Einmal mit der natürlichen Gemini-Stimme
    aufgenommen (wenn das Kontingent reicht), sonst mit Piper – und dann immer wiederverwendet.
  - Musikbett: Unter Nachrichten, Wetter, Wissen, Rätsel liegt leise Musik, die beim Sprechen leiser wird.
  - Überblenden: Lieder gehen ineinander über, Wortbeiträge setzen über dem Liedende ein.
  - Moderation über dem Liedende (die Musik wird leiser, die Stimme kommt drüber) statt Stille.
  - Alles auf dieselbe Lautstärke (−15 LUFS).
  - Zwei Stimmen: Nachrichten (ruhig, klar) und Moderation (lebendiger).

Der Player (radio-live.js) spielt die Teile nach Uhrzeit ab und mischt sie. Felder im Plan:
  t Start (Unix-Sekunden), l Länge, d Datei, fi/fo Ein-/Ausblenden (s), o=1 Stimme über Musik (duckt).
"""

import base64
import datetime as dt
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
TON = ROOT / "radio-ton"          # Gesprochenes, Jingles, Sendeplan (Zweig radio-ton)
MUSIK = ROOT / "radio-musik"      # musik.json (Lieder im Zweig radio-musik)
MUSIK_REF = os.environ.get("RADIO_MUSIK_REF", "origin/radio-musik")
DATEN = ROOT / "radio"
STIMMEN = ROOT / ".stimmen"
BERLIN = ZoneInfo("Europe/Berlin")
REPO = os.environ.get("GITHUB_REPOSITORY", "kometenwerk/ND")
BASIS = {"s": f"https://raw.githubusercontent.com/{REPO}/radio-ton/", "m": f"https://raw.githubusercontent.com/{REPO}/radio-musik/"}
STUNDEN_VORAUS = 3
LAUT = -15  # LUFS für alles

# Piper-Stimmen. "sprecher" = Stimmfärbung bei Modellen mit mehreren Sprechern.
STIMMEN_CFG = {
    "nachrichten": [{"modell": "de_DE-thorsten-high", "tempo": 1.02}],
    "moderation": [{"modell": "de_DE-thorsten_emotional-medium", "sprecher": "amused", "tempo": 0.98},
                   {"modell": "de_DE-thorsten-high", "tempo": 0.95}],
}
GEMINI_TTS_MODELLE = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]
GEMINI_TTS_PRO_LAUF = 3   # Gratis-Kontingent ist sehr klein – nur wenige Aufnahmen pro Lauf

ZAHL = ["null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn",
        "sechzehn", "siebzehn", "achtzehn", "neunzehn", "zwanzig", "einundzwanzig", "zweiundzwanzig", "dreiundzwanzig"]
WETTER = {0: "sonnig", 1: "meist sonnig", 2: "wechselnd bewölkt", 3: "bedeckt", 45: "neblig", 48: "neblig", 51: "leichter Nieselregen", 53: "Nieselregen",
          55: "Nieselregen", 56: "gefrierender Nieselregen", 57: "gefrierender Nieselregen", 61: "leichter Regen", 63: "Regen", 65: "starker Regen",
          66: "gefrierender Regen", 67: "gefrierender Regen", 71: "leichter Schneefall", 73: "Schneefall", 75: "starker Schneefall", 77: "Schneegriesel",
          80: "Regenschauer", 81: "Regenschauer", 82: "kräftige Schauer", 85: "Schneeschauer", 86: "Schneeschauer", 95: "Gewitter", 96: "Gewitter mit Hagel", 99: "Gewitter mit Hagel"}
STAEDTE = [("Freiburg", 47.999, 7.842), ("Berlin", 52.52, 13.405), ("Hamburg", 53.551, 9.994), ("München", 48.137, 11.575), ("Köln", 50.938, 6.96)]
SCHLIMM = re.compile(r"(krieg|anschlag|getötet|tote\b|toten|mord|bombe|massaker|hinricht|terror|attentat|völkermord|deport|pogrom|erschoss|hingerichtet|vergewalt|selbstmord|suizid|absturz|katastrophe|epidemie|pandemie)", re.I)

# Senderkennungen (einmal aufgenommen, immer wieder benutzt)
KENNUNGEN = {
    "news": "OMNIVIA Radio. Die Nachrichten.",
    "id2": "Du hörst OMNIVIA Radio. Mehr Wissen, gute Musik.",
    "raetsel": "Das Rätsel der Stunde!",
    "id1": "OMNIVIA Radio.",
    "id3": "OMNIVIA Radio. Rund um die Uhr.",
    "wissen": "Warum eigentlich? Das Wissen auf OMNIVIA Radio.",
    "id4": "Das hier ist OMNIVIA Radio. Und das nächste Lied ist für dich.",
    "id5": "Nonstop Musik. OMNIVIA Radio.",
    "stueck": "Musik am Stück. Auf OMNIVIA Radio.",
    "nacht": "OMNIVIA Nachtmusik.",
}
STIL_ANSAGE = "Sprich wie ein gut gelaunter, energiegeladener Radiosprecher eines jungen Radiosenders, kurz und knackig: "


def log(*a):
    print(*a, flush=True)


def holen(url, zeit=30, daten=None, kopf=None):
    req = urllib.request.Request(url, data=daten, headers={"User-Agent": "OMNIVIA-Radio/2.0 (https://kometenwerk.github.io)", **(kopf or {})})
    with urllib.request.urlopen(req, timeout=zeit) as r:
        return json.loads(r.read().decode("utf8"))


def json_lesen(p, standard):
    try:
        return json.loads(Path(p).read_text("utf8"))
    except Exception:
        return standard


def h12(*teile):
    return hashlib.sha1("|".join(str(t) for t in teile).encode("utf8")).hexdigest()[:14]


def sprechbar(text):
    t = str(text or "")
    for a, b in [("–", ","), ("—", ","), ("„", ""), ("“", ""), ("”", ""), ("»", ""), ("«", ""), ('"', ""), ("%", " Prozent"), ("&", " und "), ("…", "."), ("°C", " Grad"), ("°", " Grad")]:
        t = t.replace(a, b)
    t = re.sub(r"\bz\.\s?B\.", "zum Beispiel", t)
    t = re.sub(r"\bu\.\s?a\.", "unter anderem", t)
    t = re.sub(r"\bca\.", "circa", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if not t or t[-1] in ".!?" else t + "."


def uhrzeit(t):
    """„vierzehn Uhr 23“ (für die Ansage)."""
    d = dt.datetime.fromtimestamp(t, BERLIN)
    return f"{ZAHL[d.hour]} Uhr" + (f" {d.minute}" if d.minute else "")


# ---------- ffmpeg ----------
def ff(args, eingabe=None):
    p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], input=eingabe, capture_output=True, timeout=900)
    if p.returncode:
        raise RuntimeError("ffmpeg: " + p.stderr.decode("utf8", "ignore")[-400:])


def dauer(datei):
    q = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(datei)], capture_output=True, text=True)
    try:
        return round(float(q.stdout.strip()), 2)
    except ValueError:
        return 0.0


def mp3(eingang, ziel, lufs=LAUT):
    ff(["-i", str(eingang), "-af", f"loudnorm=I={lufs}:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "80k", str(ziel)])


# ---------- Stimmen ----------
class Sprecher:
    def __init__(self):
        from piper import PiperVoice
        from piper.download_voices import download_voice
        STIMMEN.mkdir(parents=True, exist_ok=True)
        self.v = {}
        for rolle, liste in STIMMEN_CFG.items():
            for s in liste:
                try:
                    d = STIMMEN / f"{s['modell']}.onnx"
                    if not d.exists():
                        log(f"Lade Stimme {s['modell']} …")
                        download_voice(s["modell"], STIMMEN)
                    voice = PiperVoice.load(d)
                    sid = None
                    if s.get("sprecher"):
                        sid = (getattr(voice.config, "speaker_id_map", None) or {}).get(s["sprecher"])
                        if sid is None:
                            raise RuntimeError(f"Sprecher {s['sprecher']} fehlt")
                    self.v[rolle] = (voice, sid, s.get("tempo", 1.0))
                    log(f"Stimme {rolle}: {s['modell']} {s.get('sprecher', '')}")
                    break
                except Exception as e:
                    log(f"Stimme {s['modell']} geht nicht: {e}")
        for a, b in (("nachrichten", "moderation"), ("moderation", "nachrichten")):
            if a not in self.v and b in self.v:
                self.v[a] = self.v[b]
        if not self.v:
            sys.exit("Keine Stimme verfügbar.")
        self.neu = 0

    def wav(self, text, rolle, ziel):
        from piper.config import SynthesisConfig
        voice, sid, tempo = self.v[rolle]
        kw = dict(length_scale=(getattr(voice.config, "length_scale", 1.0) or 1.0) * tempo, noise_scale=0.6, noise_w_scale=0.8, normalize_audio=True)
        if sid is not None:
            kw["speaker_id"] = sid
        pcm = b"".join(c.audio_int16_bytes for c in voice.synthesize(sprechbar(text), SynthesisConfig(**kw)))
        ff(["-f", "s16le", "-ar", str(voice.config.sample_rate), "-ac", "1", "-i", "pipe:0",
            "-af", "highpass=f=70,acompressor=threshold=-20dB:ratio=3:attack=8:release=200", "-ar", "44100", str(ziel)], pcm)
        self.neu += 1
        return ziel


def gemini_tts(text, ziel):
    """Natürliche Stimme von Google – nur für Senderkennungen (das Gratis-Kontingent ist sehr klein)."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    body = {"contents": [{"parts": [{"text": STIL_ANSAGE + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Puck"}}}}}
    for modell in GEMINI_TTS_MODELLE:
        try:
            j = holen(f"https://generativelanguage.googleapis.com/v1beta/models/{modell}:generateContent", 90, json.dumps(body).encode(),
                      {"Content-Type": "application/json", "x-goog-api-key": key})
            teil = j["candidates"][0]["content"]["parts"][0]["inlineData"]
            rate = int((re.search(r"rate=(\d+)", teil.get("mimeType", "")) or [0, 24000])[1])
            ff(["-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                "-af", "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse",
                "-ar", "44100", str(ziel)], base64.b64decode(teil["data"]))
            log(f"  Gemini-Stimme ({modell}): {text}")
            return ziel
        except Exception as e:
            log(f"  Gemini-Stimme {modell} geht nicht: {str(e)[:120]}")
            if "429" in str(e):
                return None
    return None


# ---------- Musik ----------
def lied_lokal(m):
    """Holt ein Lied aus dem Zweig radio-musik (für Betten und Kennungen)."""
    if (MUSIK / m["datei"]).exists():
        return MUSIK / m["datei"]
    ziel = Path(tempfile.gettempdir()) / f"radio_{m['id']}.mp3"
    if not ziel.exists():
        p = subprocess.run(["git", "show", f"{MUSIK_REF}:{m['datei']}"], cwd=ROOT, capture_output=True)
        if p.returncode or len(p.stdout) < 10000:
            return None
        ziel.write_bytes(p.stdout)
    return ziel


class Musik:
    def __init__(self, zuletzt):
        gesperrt = set(json_lesen(DATEN / "musik-sperre.json", {}).get("gesperrt", []))
        self.lieder = [m for m in json_lesen(MUSIK / "musik.json", {}).get("lieder", []) if m.get("datei") and m.get("dauer") and m.get("id") not in gesperrt]
        self.zuletzt = dict(zuletzt)   # datei -> wann zuletzt gespielt
        log(f"Musik-Bibliothek: {len(self.lieder)} Lieder")

    def naechstes(self, t, passend_bis=None):
        if not self.lieder:
            return None
        frisch = sorted(self.lieder, key=lambda m: self.zuletzt.get(m["datei"], 0))
        kandidaten = frisch[: max(3, len(frisch) // 3)]
        if passend_bis is not None:
            gut = [m for m in frisch[: max(6, len(frisch) // 2)] if passend_bis - 30 <= m["dauer"] <= passend_bis + 40]
            if gut:
                kandidaten = gut
        m = random.choice(kandidaten)
        self.zuletzt[m["datei"]] = t
        return m

    def auswahl(self, stile, n=3):
        l = [m for m in self.lieder if any(s in (m.get("stil") or "") for s in stile)] or self.lieder
        return sorted(l, key=lambda m: m["id"])[:n]


# ---------- Klang-Baukasten ----------
class Studio:
    def __init__(self, sp, musik):
        self.sp, self.musik = sp, musik
        self.tmp = Path(tempfile.mkdtemp(prefix="radio_"))
        (TON / "j").mkdir(parents=True, exist_ok=True)
        (TON / "s").mkdir(parents=True, exist_ok=True)
        self.gemini_rest = GEMINI_TTS_PRO_LAUF
        self.effekte = self._effekte()
        self.betten = self._betten()
        self.kennung = self._kennungen()

    def _effekte(self):
        out = {}
        e = {
            "whoosh": "anoisesrc=d=0.9:c=pink:a=0.6,highpass=f=600,lowpass=f=9000,afade=t=in:d=0.55:curve=exp,afade=t=out:st=0.55:d=0.35,aecho=0.5:0.4:40:0.3",
            "ping": "aevalsrc='0.35*sin(2*PI*1318.5*t)*exp(-5*t)+0.25*sin(2*PI*1975.5*t)*exp(-6*t)':s=44100:d=1.2,aecho=0.6:0.5:80:0.3",
        }
        for name, quelle in e.items():
            d = self.tmp / f"{name}.wav"
            ff(["-f", "lavfi", "-i", quelle, "-ar", "44100", "-ac", "1", str(d)])
            out[name] = d
        return out

    def _betten(self):
        """Musikbetten aus ruhigen freien Liedern: 2 Minuten, weich, zum Unterlegen."""
        out = []
        for m in self.musik.auswahl(("ambient", "piano", "cinematic", "jazz", "chill", "lofi", "acoustic")):
            ziel = TON / f"j/bett_{m['id']}.mp3"
            if not ziel.exists():
                q = lied_lokal(m)
                if not q:
                    continue
                ff(["-ss", "25", "-t", "125", "-i", str(q), "-af", "lowpass=f=6000,afade=t=in:d=1,afade=t=out:st=122:d=3,loudnorm=I=-15:TP=-2",
                    "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "80k", str(ziel)])
            out.append(ziel)
        log(f"Musikbetten: {len(out)}")
        return out

    def _kennungen(self):
        """Senderkennungen: Stimme (Gemini, sonst Piper) + Musik + Whoosh. Werden aufgehoben und wiederverwendet."""
        out = {}
        flott = [f for f in (lied_lokal(m) for m in self.musik.auswahl(("electro", "pop", "funk", "dance", "synthwave", "summer", "happy", "upbeat"))) if f]
        for i, (key, text) in enumerate(KENNUNGEN.items()):
            gem, pip = TON / f"j/k_{key}_gem.mp3", TON / f"j/k_{key}_pip.mp3"
            if gem.exists():
                out[key] = gem
                continue
            stimme, ziel = None, pip
            if self.gemini_rest > 0:
                self.gemini_rest -= 1
                stimme = gemini_tts(text, self.tmp / f"k_{key}.wav")
                if stimme:
                    ziel = gem
                else:
                    self.gemini_rest = 0   # Kontingent leer – beim nächsten Lauf wieder versuchen
            if not stimme:
                if pip.exists():
                    out[key] = pip
                    continue
                stimme = self.sp.wav(text, "moderation", self.tmp / f"k_{key}.wav")
            self._kennung_bauen(stimme, flott[i % len(flott)] if flott else None, ziel)
            if ziel == gem:
                pip.unlink(missing_ok=True)
            out[key] = ziel
        return out

    def _kennung_bauen(self, stimme, bett, ziel):
        lang = dauer(stimme) + 2.6
        if bett:
            fc = (f"[0:a]atrim=40:{40 + lang},asetpts=PTS-STARTPTS,afade=t=in:d=0.4,afade=t=out:st={lang - 1.2}:d=1.2[b];"
                  f"[1:a]adelay=500|500,apad=pad_dur=2,asplit[v1][v2];[b][v1]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=350[bd];"
                  f"[bd][v2][2:a]amix=inputs=3:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5")
            ff(["-i", str(bett), "-i", str(stimme), "-i", str(self.effekte["whoosh"]), "-filter_complex", fc,
                "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "80k", str(ziel)])
        else:
            fc = "[1:a]adelay=500|500[v];[0:a][v][2:a]amix=inputs=3:normalize=0,loudnorm=I=-14:TP=-1.5"
            ff(["-i", str(self.effekte["whoosh"]), "-i", str(stimme), "-i", str(self.effekte["ping"]), "-filter_complex", fc,
                "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "80k", str(ziel)])

    def beitrag(self, text, rolle="nachrichten", bett=True, vorne=None):
        """Wortbeitrag: (Kennung vorne) + Stimme über einem leisen Musikbett. Gibt (datei, länge) zurück."""
        bnr = (int(h12(text), 16) % len(self.betten)) if (bett and self.betten) else -1
        vk = self.kennung.get(vorne).name if vorne and vorne in self.kennung else ""
        name = f"s/{h12('b3', rolle, text, bnr, vk)}.mp3"
        ziel = TON / name
        if not ziel.exists():
            stimme = self.sp.wav(text, rolle, self.tmp / "v.wav")
            lang = dauer(stimme) + 2.8
            mix = self.tmp / "mix.wav"
            if bnr >= 0:
                fc = (f"[0:a]atrim=0:{lang},asetpts=PTS-STARTPTS,afade=t=in:d=0.8,afade=t=out:st={lang - 1.6}:d=1.6,volume=0.55[b];"
                      f"[1:a]adelay=900|900,apad=pad_dur=2,asplit[v1][v2];[b][v1]sidechaincompress=threshold=0.02:ratio=12:attack=20:release=500[bd];"
                      f"[bd][v2]amix=inputs=2:normalize=0:duration=first")
                ff(["-stream_loop", "-1", "-i", str(self.betten[bnr]), "-i", str(stimme), "-filter_complex", fc, "-ar", "44100", "-ac", "1", str(mix)])
            else:
                ff(["-i", str(stimme), "-af", "adelay=200|200,apad=pad_dur=0.4", "-ar", "44100", "-ac", "1", str(mix)])
            teile = [mix]
            if vk:
                ff(["-i", str(self.kennung[vorne]), "-ar", "44100", "-ac", "1", str(self.tmp / "vorne.wav")])
                teile.insert(0, self.tmp / "vorne.wav")
            liste = self.tmp / "liste.txt"
            liste.write_text("".join(f"file '{p}'\n" for p in teile))
            ff(["-f", "concat", "-safe", "0", "-i", str(liste), "-ar", "44100", "-ac", "1", str(self.tmp / "ganz.wav")])
            mp3(self.tmp / "ganz.wav", ziel)
        return name, dauer(ziel)

    def ueber(self, text):
        """Kurze Moderation, die ÜBER dem Ende eines Lieds läuft (die Musik wird im Player leiser)."""
        name = f"s/{h12('u2', text)}.mp3"
        ziel = TON / name
        if not ziel.exists():
            stimme = self.sp.wav(text, "moderation", self.tmp / "u.wav")
            ff(["-i", str(stimme), "-af", "apad=pad_dur=0.3", str(self.tmp / "u2.wav")])
            mp3(self.tmp / "u2.wav", ziel, lufs=-13)
        return name, dauer(ziel)


# ---------- Inhalte ----------
def nachrichten_liste():
    n = [x for x in json_lesen(ROOT / "data/news.json", {}).get("nachrichten", []) if x.get("titel")]
    sport = [x for x in n if x.get("rubrik") == "Sport"][:1]
    rest = [x for x in n if x.get("rubrik") != "Sport"]
    return ([x for x in rest if x.get("eil")] + [x for x in rest if not x.get("eil")])[:5] + sport


def radio_nachrichten(haupt):
    """Macht aus den Heft-Meldungen kurze Radio-Meldungen (KI, nur mit den gegebenen Fakten). Wird aufgehoben."""
    if not haupt:
        return []
    key = h12("n3", *[x.get("id") or x["titel"] for x in haupt], *[x.get("vorspann", "")[:60] for x in haupt])
    cache = TON / f"cache/nachrichten_{key}.json"
    if cache.exists():
        return json_lesen(cache, [])
    meldungen = [sprechbar(x["titel"]) + " " + sprechbar(x.get("vorspann", "")) for x in haupt]
    try:
        sys.path.insert(0, str(ROOT))
        from podcast import ki
        liste = "\n".join(f"{i + 1}. {x['titel']} – {x.get('vorspann', '')} " + " ".join((x.get('zusammenfassung') or [])[:3]) for i, x in enumerate(haupt))
        antwort = ki("Du bist Nachrichtenredakteur bei OMNIVIA Radio, einem Radio für Jugendliche und Familien.",
                     "Schreib aus diesen Meldungen Radionachrichten zum Vorlesen. Regeln: je Meldung 2 bis 3 kurze, klare Sätze, "
                     "das Wichtigste zuerst, nur Fakten aus dem Text (nichts erfinden), völlig neutral, keine Wertung, keine Abkürzungen. "
                     "Gib genau eine Meldung pro Zeile aus, in derselben Reihenfolge, ohne Nummern.\n\n" + liste, 1500)
        if isinstance(antwort, (list, tuple)):
            roh = [str(z.get("text") if isinstance(z, dict) else z) for z in antwort]
        elif isinstance(antwort, dict):
            roh = [str(z) for z in (antwort.get("meldungen") or list(antwort.values()))]
        else:
            roh = str(antwort).splitlines()
        zeilen = [z.strip(" -•*0123456789.") for z in roh if len(str(z).strip()) > 30]
        if len(zeilen) >= max(2, len(haupt) - 2):
            meldungen = [sprechbar(z) for z in zeilen[: len(haupt)]]
            log(f"Radio-Nachrichten von der KI ({len(meldungen)})")
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(json.dumps(meldungen, ensure_ascii=False), "utf8")   # nur Gelungenes aufheben
    except Exception as e:
        log(f"KI für Nachrichten nicht da – nehme die Heft-Texte: {str(e)[:120]}")
    return meldungen


def wetter_text(kurz=False):
    url = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(str(s[1]) for s in STAEDTE) + "&longitude=" + ",".join(str(s[2]) for s in STAEDTE)
           + "&current=temperature_2m,weather_code&daily=temperature_2m_max&timezone=Europe%2FBerlin&forecast_days=1")
    try:
        j = holen(url)
        j = j if isinstance(j, list) else [j]
    except Exception as e:
        log(f"Wetter nicht erreichbar: {e}")
        return None
    grad = lambda x: f"minus {abs(round(x))}" if round(x) < 0 else str(round(x))
    teile = [f"{name} {grad(w['current']['temperature_2m'])} Grad, {WETTER.get(w['current']['weather_code'], 'wechselhaft')}" for (name, _, _), w in zip(STAEDTE, j)]
    if kurz:
        return "Das Wetter: " + ", ".join(teile[:3]) + "."
    hoch = max(round(w["daily"]["temperature_2m_max"][0]) for w in j)
    return "Und das Wetter. Gerade sind es in " + ". In ".join(teile) + f". Heute wird es bis zu {grad(hoch)} Grad warm."


def wissen_stuecke():
    out = []
    for x in json_lesen(ROOT / "data/wissen.json", {}).get("stuecke", []):
        text = x.get("vorspann", "")
        for a in (x.get("artikel") or [])[:1]:
            text += " " + " ".join((a.get("absaetze") or [])[:2])
        w = text.split()
        if len(w) > 200:
            text = " ".join(w[:200])
            text = text[: text.rfind(".") + 1] or text
        if x.get("titel") and len(w) > 40:
            out.append({"titel": x["titel"], "text": text})
    return out


_heute = None
def heute_vor(jetzt):
    global _heute
    if _heute is None:
        _heute = []
        try:
            j = holen(f"https://api.wikimedia.org/feed/v1/wikipedia/de/onthisday/selected/{jetzt.month:02d}/{jetzt.day:02d}", 20)
            _heute = [{"jahr": e["year"], "text": e["text"]} for e in j.get("selected", [])
                      if e.get("text") and isinstance(e.get("year"), int) and not SCHLIMM.search(e["text"]) and e["year"] < jetzt.year]
        except Exception as e:
            log(f"Wikipedia nicht erreichbar: {e}")
    return _heute


def apps_liste():
    try:
        return [a for a in holen("https://kometenwerk.github.io/shared/thorsten/apps.json", 20)["apps"] if a.get("status") == "fertig"]
    except Exception:
        return []


# ---------- Sendeplan ----------
class Planer:
    def __init__(self, studio, musik):
        self.st, self.musik = studio, musik
        self.meldungen = radio_nachrichten(nachrichten_liste())
        self.wissen = wissen_stuecke()
        self.raetsel = json_lesen(DATEN / "raetsel.json", {}).get("raetsel", [])
        self.fakten = json_lesen(DATEN / "fakten.json", {}).get("fakten", [])
        self.apps = apps_liste()
        self.wetter = wetter_text()
        self.wetter_kurz = wetter_text(True)
        self.items = []
        self.ende = None   # Ende der Hauptspur
        self.stunde_t = None  # zu welcher Stunde ein Teil gehört (damit beim Neuplanen nichts doppelt kommt)

    def letzte(self):
        return next((x for x in reversed(self.items) if not x.get("o")), None)

    def _setzen(self, d, l, art, titel, ueberlapp=0.0, fi=0.0, fo=0.0, **mehr):
        vor = self.letzte()
        if not vor or self.ende is None:
            ueberlapp = 0
        t = self.ende - ueberlapp
        if ueberlapp and vor:
            vor["fo"] = max(vor.get("fo", 0), ueberlapp)
        x = {"t": round(t, 2), "l": l, "d": d, "art": art, "titel": titel, "fi": fi, "fo": fo, "h": self.stunde_t, **mehr}
        self.items.append(x)
        self.ende = t + l
        return x

    def wort(self, text, art, titel, rolle="moderation", bett=True, vorne=None):
        d, l = self.st.beitrag(text, rolle, bett, vorne)
        vor = self.letzte()
        return self._setzen(d, l, art, titel, ueberlapp=1.2 if vor and vor["art"] == "musik" else 0.3, fi=0.2, fo=0.6, text=sprechbar(text))

    def kennung(self, key):
        if key not in self.st.kennung:
            return None
        f = self.st.kennung[key]
        vor = self.letzte()
        return self._setzen(f"j/{f.name}", dauer(f), "jingle", "OMNIVIA Radio", ueberlapp=1.5 if vor and vor["art"] == "musik" else 0.2, fi=0.1, fo=0.4)

    def lied(self, passend_bis=None):
        m = self.musik.naechstes(self.ende, passend_bis)
        if not m:
            return None
        vor = self.letzte()
        mm = vor and vor["art"] == "musik"
        return self._setzen(m["datei"], m["dauer"], "musik", m["titel"], ueberlapp=2.0 if mm else 0.6, fi=0.6 if mm else 0.2, fo=2.0,
                            kuenstler=m["kuenstler"], lizenz=m.get("lizenz", ""), lizenz_url=m.get("lizenz_url", ""), quelle=m.get("quelle_url", ""))

    def drueber(self, lied, text, titel="Moderation"):
        """Moderation über dem Ende eines Lieds (Musik wird leiser, Stimme drüber)."""
        if not lied or lied["art"] != "musik" or not text:
            return
        d, l = self.st.ueber(text)
        if l > lied["l"] - 25:
            return
        self.items.append({"t": round(lied["t"] + lied["l"] - l - 2.5, 2), "l": l, "d": d, "art": "moderation", "titel": titel,
                           "o": 1, "fi": 0, "fo": 0.2, "h": lied.get("h"), "text": sprechbar(text)})

    def musik_bis(self, ende, kennungen=("id1", "id3", "id5"), moderieren=True):
        rnd = random.Random(int(ende))
        n = 0
        while ende - self.ende > 45:
            rest = ende - self.ende
            l = self.lied(rest if rest < 400 else None)
            if not l:
                return
            n += 1
            if moderieren and rnd.random() < 0.35:
                self.drueber(l, rnd.choice([
                    "{t} von {k}. Hier ist OMNIVIA Radio.", "Das war {k} mit {t}. Und weiter geht's!",
                    "{k}, {t}. Freie Musik auf OMNIVIA Radio.", "Gerade lief {t} von {k}. Es ist {u}."]).format(
                    t=l["titel"], k=l["kuenstler"], u=uhrzeit(l["t"] + l["l"])))
            elif kennungen and n % 2 == 0 and ende - self.ende > 120:
                self.kennung(rnd.choice(kennungen))

    def stunde(self, h0):
        start, h = h0.timestamp(), h0.hour
        self.stunde_t = int(start)
        if self.ende is None or self.ende < start - 120:
            self.ende = start
        ende = start + 3600
        rnd = random.Random(int(start))
        kurz = " ".join(self.meldungen[:3]) if self.meldungen else "Gerade gibt es keine neuen Meldungen."

        if h >= 22 or h < 6:   # Nacht: kurze Nachrichten, dann Musik
            self.wort(f"Es ist {ZAHL[h]} Uhr. Die Nachrichten in Kürze. {kurz}", "nachrichten", "Nachrichten in Kürze", "nachrichten", vorne="news")
            self.kennung("nacht")
            self.musik_bis(start + 1800, kennungen=("nacht",), moderieren=False)
            self.kennung("nacht")
            return self.musik_bis(ende, kennungen=("nacht",), moderieren=False)

        # --- volle Stunde ---
        alle = " … ".join(self.meldungen) if self.meldungen else "Gerade gibt es keine neuen Meldungen."
        self.wort(f"Es ist {ZAHL[h]} Uhr. {alle} Alle Hintergründe und Quellen findest du im Nachrichten-Heft.", "nachrichten", "Nachrichten", "nachrichten", vorne="news")
        if self.wetter:
            self.wort(self.wetter, "wetter", "Wetter", "nachrichten")
        gruss = "Guten Morgen! " if h < 10 else "Guten Abend! " if h >= 18 else ""
        if h in (13, 17, 20):
            self.kennung("stueck")
            l = self.lied()
            self.drueber(l, gruss + "Eine halbe Stunde Musik am Stück. Ganz ohne Gequatsche. Viel Spaß!")
            self.musik_bis(start + 1800, kennungen=("id5",), moderieren=False)
        else:
            self.kennung(rnd.choice(["id2", "id4"]))
            l = self.lied()
            r = self.raetsel[(int(start) // 3600) % len(self.raetsel)] if self.raetsel else None
            if l:
                self.drueber(l, f"{gruss}Es ist {uhrzeit(l['t'] + l['l'])}, schön, dass du dabei bist. Gleich: {'das Rätsel der Stunde' if r else 'jede Menge Musik'}!")
            if r:
                self.wort(f"{r['frage']} Denk mal drüber nach. Die Lösung gibt's nach dem nächsten Lied.", "raetsel", "Rätsel der Stunde", vorne="raetsel")
                l = self.lied()
                self.drueber(l, "Na, hast du's? Die Lösung kommt jetzt!")
                self.wort(f"Die Lösung: {r['antwort']}", "raetsel", "Rätsel: die Lösung", bett=False)
            l = self.lied()
            if self.wissen and h % 2 == 0:
                w = self.wissen[(int(start) // 7200) % len(self.wissen)]
                self.drueber(l, "Gleich wird's schlau!")
                self.wort(f"{w['titel']} {w['text']}", "wissen", "Warum eigentlich: " + w["titel"], "nachrichten", vorne="wissen")
            else:
                hv = heute_vor(h0)
                if hv:
                    e = hv[(int(start) // 3600) % len(hv)]
                    vor = h0.year - e["jahr"]
                    self.drueber(l, "Zeit für eine kleine Zeitreise.")
                    self.wort(f"Heute vor {vor} Jahren, im Jahr {e['jahr']}: {e['text']} So steht's bei Wikipedia.", "heute", f"Heute vor {vor} Jahren")
            self.musik_bis(start + 1740)

        # --- halbe Stunde ---
        self.wort(f"Es ist {ZAHL[h]} Uhr dreißig. Die Nachrichten in Kürze. {kurz}", "nachrichten", "Nachrichten in Kürze", "nachrichten", vorne="news")
        if self.wetter_kurz:
            self.wort(self.wetter_kurz, "wetter", "Wetter", "nachrichten")
        self.kennung(rnd.choice(["id1", "id3"]))
        l = self.lied()
        if self.fakten:
            f = self.fakten[(int(start) // 3600 + 7) % len(self.fakten)]
            self.drueber(l, "Und jetzt was zum Angeben auf dem Schulhof.")
            self.wort(f"Schon gewusst? {f}", "fakt", "Schon gewusst?")
        l = self.lied()
        if self.apps and h % 3 == 1:
            a = self.apps[(int(start) // 10800) % len(self.apps)]
            punkte = [p for p in a.get("punkte", []) if p][:3]
            self.drueber(l, "Gleich: die OMNIVIA-Ecke!")
            self.wort(f"Die OMNIVIA-Ecke. Heute: {a['name']}." + (" " + ", ".join(punkte) + "." if punkte else "")
                      + " Kostenlos auf kometenwerk punkt github punkt io.", "ecke", "OMNIVIA-Ecke: " + a["name"])
        self.musik_bis(ende)


def main():
    jetzt = dt.datetime.now(BERLIN)
    TON.mkdir(exist_ok=True)
    alt = json_lesen(TON / "sendeplan.json", {})
    naechste = jetzt.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
    altplan = alt.get("plan", []) if alt.get("version") == 2 else []
    # Behalten: alles, was zu einer Stunde VOR der nächsten vollen Stunde gehört (auch wenn es erst kurz danach endet)
    stunde_von = lambda x: x["h"] if x.get("h") else (int(x["t"] + 300) // 3600) * 3600   # ältere Pläne ohne „h“
    behalten = [x for x in altplan if stunde_von(x) < naechste.timestamp() and x["t"] + x["l"] > jetzt.timestamp() - 2 * 3600]
    zuletzt = {x["d"]: x["t"] for x in altplan if x.get("art") == "musik"}
    if not behalten:
        log("Kein passender alter Plan – fange mit der aktuellen Stunde an.")
        naechste = jetzt.replace(minute=0, second=0, microsecond=0)

    sp = Sprecher()
    musik = Musik(zuletzt)
    studio = Studio(sp, musik)
    p = Planer(studio, musik)
    p.items = list(behalten)
    haupt = [x for x in behalten if not x.get("o")]
    p.ende = (haupt[-1]["t"] + haupt[-1]["l"]) if haupt else None
    for i in range(STUNDEN_VORAUS + (0 if behalten else 1)):
        h0 = naechste + dt.timedelta(hours=i)
        vorher = len(p.items)
        p.stunde(h0)
        log(f"  {h0:%H} Uhr geplant ({len(p.items) - vorher} Teile)")

    plan = sorted(p.items, key=lambda x: x["t"])
    (TON / "sendeplan.json").write_text(json.dumps({"version": 2, "stand": jetzt.isoformat(timespec="seconds"), "basis": BASIS,
        "hinweis": "Wird jede Stunde neu geplant. Computerstimmen (Piper, Senderkennungen teils Gemini). Musik: freie Lizenzen (musik.json im Zweig radio-musik).",
        "plan": plan}, ensure_ascii=False, separators=(",", ":")), "utf8")
    gebraucht = {x["d"] for x in plan}
    weg = 0
    for f in (TON / "s").glob("*.mp3"):
        if f"s/{f.name}" not in gebraucht:
            f.unlink()
            weg += 1
    if (TON / "cache").exists():
        for f in (TON / "cache").glob("*.json"):
            if f.stat().st_mtime < jetzt.timestamp() - 2 * 86400:
                f.unlink()
    ende = max(x["t"] + x["l"] for x in plan)
    log(f"Fertig: {len(plan)} Teile bis {dt.datetime.fromtimestamp(ende, BERLIN):%d.%m. %H:%M}, {sp.neu} Aufnahmen neu, {weg} alte gelöscht.")


if __name__ == "__main__":
    main()
