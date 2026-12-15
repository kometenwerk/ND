#!/usr/bin/env python3
"""OMNIVIA Radio – 24 Stunden am Tag, nach Sendeplan, mit eigenem Sender-Sound.

Läuft jede Stunde (.github/workflows/radio.yml) und plant die nächsten 24 Stunden neu
(GitHub lässt zeitgesteuerte Läufe oft ausfallen – mit einem ganzen Tag Vorrat läuft das Radio trotzdem weiter).

So klingt es wie ein echter Sender:
  - Eigenes Sound-Paket (radio/sound, gebaut mit radio/sound_bauen.py): Sound-Logo, Nachrichten-Opener,
    durchgehendes Nachrichten-Bett, Wetter- und Verkehrs-Sounder, Nachrichten-Ende, Trenner, Show-Bett.
  - Nachrichtenblock aus einem Guss: Opener → Nachrichten → Wetter → Verkehr → Ende, alles über einem Bett.
  - Zwei Moderatoren (Mia und Jonas) mit eigenen Stimmen; die KI schreibt kurze Dialoge.
    Ein paar Gespräche am Tag spricht die natürliche Gemini-Stimme (das Gratis-Kontingent ist klein).
  - Moderation über dem Intro des nächsten Lieds (die Musik wird leiser), Trenner zwischen Liedern.
  - Verkehrsservice aus den Autobahn-Meldungen (dieselben Daten wie OMNIVIA Karten),
    dringende Meldungen (Falschfahrer, Vollsperrung) kommen sofort über das nächste Lied.
  - Alles auf dieselbe Lautstärke; im Player sorgt zusätzlich ein „Sendersound-Regler“ für dichten Klang.

Sendungen: 6–10 Der Morgen mit Mia und Jonas · 10–15 Jonas am Mittag · 15–19 Mia und Jonas am Nachmittag
· 19–22 Der Abend mit Mia · 22–6 OMNIVIA Nachtmusik
(nachts: volle Nachrichten mit Wetter und Verkehr, Kurznachrichten zur halben Stunde, ein ruhiges Wissensstück). Musik am Stück um 13, 17 und 20 Uhr.

Felder im Plan: t Start (Unix-Sekunden), l Länge, d Datei, fi/fo Ein-/Ausblenden (s), o=1 Stimme über Musik (duckt),
h Stunde, zu der der Teil gehört, wer (wer spricht – für die Anzeige).
"""

import base64
import datetime as dt
import hashlib
import html
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parent
TON = ROOT / "radio-ton"          # Gesprochenes, Jingles, Sendeplan (Zweig radio-ton)
MUSIK = ROOT / "radio-musik"      # musik.json (Lieder im Zweig radio-musik)
MUSIK_REF = os.environ.get("RADIO_MUSIK_REF", "origin/radio-musik")
DATEN = ROOT / "radio"
SOUND = DATEN / "sound"
STIMMEN = ROOT / ".stimmen"
BERLIN = ZoneInfo("Europe/Berlin")
REPO = os.environ.get("GITHUB_REPOSITORY", "kometenwerk/ND")
BASIS = {"s": f"https://raw.githubusercontent.com/{REPO}/radio-ton/", "m": f"https://raw.githubusercontent.com/{REPO}/radio-musik/"}
STUNDEN_VORAUS = 24   # GitHub startet zeitgesteuerte Läufe oft stundenlang nicht – darum einen ganzen Tag vorausplanen
LAUT = -15  # LUFS für alles
SR = 44100
VERKEHR_URL = "https://kometenwerk.github.io/karten/daten/verkehr.json"

# Piper-Stimmen (die erste, die geht, wird genommen)
STIMMEN_CFG = {
    "nachrichten": [{"modell": "de_DE-thorsten-high", "tempo": 1.0}],
    "jonas": [{"modell": "de_DE-thorsten_emotional-medium", "sprecher": "amused", "tempo": 0.96},
              {"modell": "de_DE-thorsten-high", "tempo": 0.94}],
    "mia": [{"modell": "de_DE-kerstin-low", "tempo": 0.95}, {"modell": "de_DE-ramona-low", "tempo": 0.95},
            {"modell": "de_DE-eva_k-x_low", "tempo": 0.95}],
}
LEUTE = {"Mia": "mia", "Jonas": "jonas", "Sprecher": "nachrichten"}
GEMINI_STIMME = {"Mia": "Aoede", "Jonas": "Puck", "Sprecher": "Charon"}
GEMINI_TTS_MODELLE = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]
GEMINI_DIALOGE_PRO_LAUF = 2      # Gespräche mit der natürlichen Stimme (Kontingent ist klein)
GEMINI_KENNUNGEN_PRO_LAUF = 1
GEMINI_STUNDEN = {7, 8, 16}      # in diesen Stunden spricht Gemini das Rätsel-Gespräch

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
    "id1": "OMNIVIA Radio.",
    "id2": "Du hörst OMNIVIA Radio. Mehr Wissen, gute Musik.",
    "id3": "OMNIVIA Radio. Rund um die Uhr.",
    "id4": "Das hier ist OMNIVIA Radio. Und das nächste Lied ist für dich.",
    "id5": "Nonstop Musik. OMNIVIA Radio.",
    "raetsel": "Das Rätsel der Stunde!",
    "wissen": "Warum eigentlich? Das Wissen auf OMNIVIA Radio.",
    "stueck": "Musik am Stück. Auf OMNIVIA Radio.",
    "nacht": "OMNIVIA Nachtmusik.",
    "show_morgen": "OMNIVIA Radio. Der Morgen mit Mia und Jonas.",
    "show_mittag": "OMNIVIA Radio. Jonas am Mittag.",
    "show_nachmittag": "OMNIVIA Radio. Mia und Jonas am Nachmittag.",
    "show_abend": "OMNIVIA Radio. Der Abend mit Mia.",
}
STIL_ANSAGE = "Sprich wie ein gut gelaunter, energiegeladener Radiosprecher eines jungen Pop-Radiosenders, kurz und knackig: "
STIL_DIALOG = ("Lies dieses Gespräch wie zwei gut gelaunte Moderatoren eines jungen Pop-Radiosenders: locker, natürlich, "
               "mit Lächeln in der Stimme, in normalem Radio-Tempo.\n\n")


def log(*a):
    print(*a, flush=True)


def holen(url, zeit=30, daten=None, kopf=None):
    req = urllib.request.Request(url, data=daten, headers={"User-Agent": "OMNIVIA-Radio/3.0 (https://kometenwerk.github.io)", **(kopf or {})})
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


# Aussprache: feste Liste (radio/aussprache.json) + was die KI für fremde Namen in den Nachrichten vorschlägt
AUSSPRACHE = dict(json_lesen(DATEN / "aussprache.json", {}).get("woerter", {}))
# Buchstaben, die die deutsche Computerstimme nicht kennt → so, wie man sie spricht
UMSCHRIFT = {"č": "tsch", "ć": "tsch", "Č": "Tsch", "Ć": "Tsch", "š": "sch", "ś": "sch", "Š": "Sch", "Ś": "Sch", "ž": "sch", "ź": "sch", "ż": "sch",
             "Ž": "Sch", "Ż": "Sch", "ř": "rsch", "Ř": "Rsch", "ł": "w", "Ł": "W", "ñ": "nj", "ø": "ö", "Ø": "Ö", "å": "o", "Å": "O", "ı": "i",
             "ğ": "", "ş": "sch", "Ş": "Sch", "ç": "tsch", "Ç": "Tsch", "ě": "je", "ň": "nj", "ď": "dj", "ť": "tj", "đ": "dsch", "Đ": "Dsch",
             "ő": "ö", "ű": "ü", "ã": "an", "õ": "on", "ë": "e", "ï": "i", "é": "e", "è": "e", "ê": "e", "á": "a", "à": "a", "â": "a",
             "í": "i", "ì": "i", "ó": "o", "ò": "o", "ô": "o", "ú": "u", "ù": "u", "û": "u", "ý": "i"}


def fuer_piper(text):
    """Aussprache-Hilfen nur für die Computerstimme (der Text in der App bleibt richtig geschrieben)."""
    t = sprechbar(text)
    for wort in sorted(AUSSPRACHE, key=len, reverse=True):
        if wort and AUSSPRACHE[wort] and wort != AUSSPRACHE[wort]:
            t = re.sub(r"(?<!\w)" + re.escape(wort) + r"(?!\w)", AUSSPRACHE[wort], t)
    t = "".join(UMSCHRIFT.get(c, c) for c in t)
    t = re.sub(r"\bA ?(\d{1,3})\b", lambda m: "A " + m.group(1), t)
    return t


def uhrzeit(t):
    """„vierzehn Uhr 23“ (für die Ansage)."""
    d = dt.datetime.fromtimestamp(t, BERLIN)
    return f"{ZAHL[d.hour]} Uhr" + (f" {d.minute}" if d.minute else "")


def titel_ok(titel, kuenstler):
    """Nur saubere Titel werden angesagt – „Track 2 (u-zona-reggae)“ nicht."""
    return bool(titel and kuenstler) and len(titel) <= 34 and len(kuenstler) <= 28 and len(titel.split()) <= 5 \
        and not re.search(r"(track|\d|[()\[\]_/|#&;]|mix|remix|feat|instru|loop|master|version|official|edit|\s-\s)", titel + " " + kuenstler, re.I)


# ---------- ffmpeg / Audio ----------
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


def lade(datei):
    """Datei → Mono-Samples (float32, 44,1 kHz)."""
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(datei), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"], capture_output=True, timeout=300)
    if p.returncode:
        raise RuntimeError("ffmpeg lesen: " + p.stderr.decode("utf8", "ignore")[-300:])
    return np.frombuffer(p.stdout, np.float32).copy()


def speichern(a, ziel, lufs=LAUT):
    ff(["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0", "-af", f"loudnorm=I={lufs}:TP=-1.5:LRA=11",
        "-ar", str(SR), "-ac", "1", "-c:a", "libmp3lame", "-b:a", "80k", str(ziel)], np.clip(a, -1, 1).astype(np.float32).tobytes())


def sek(a):
    return len(a) / SR


class Mischer:
    """Kleines Mischpult für einen Beitrag: Teile an Zeitpunkte legen, Bett drunter, das unter der Stimme leiser wird."""

    def __init__(self):
        self.teile, self.betten, self.stimmen = [], [], []

    def dazu(self, a, t, g=1.0, stimme=False):
        self.teile.append((t, a, g))
        if stimme:
            self.stimmen.append((t, t + sek(a)))
        return t + sek(a)

    def bett(self, a, von, bis, laut=0.5, unter=0.17, fi=1.0, fo=1.6):
        self.betten.append((a, von, bis, laut, unter, fi, fo))

    def fertig(self):
        ende = max([t + sek(a) for t, a, _ in self.teile] + [b[2] for b in self.betten] + [0.1])
        out = np.zeros(int(ende * SR) + SR // 10, np.float32)
        for t, a, g in self.teile:
            i = int(t * SR)
            out[i:i + len(a)] += a[: len(out) - i] * g
        for a, von, bis, laut, unter, fi, fo in self.betten:
            n = int((bis - von) * SR)
            if n <= 0:
                continue
            schleife = np.tile(a, n // len(a) + 1)[:n]
            g = np.full(n, laut, np.float32)
            for s, e in self.stimmen:   # unter der Stimme leiser (mit weichen Rampen)
                i, j = int((s - von - 0.2) * SR), int((e - von + 0.35) * SR)
                g[max(0, i):max(0, min(n, j))] = unter
            k = int(0.25 * SR)
            g = np.convolve(g, np.ones(k, np.float32) / k, mode="same")
            g[: int(fi * SR)] *= np.linspace(0, 1, min(n, int(fi * SR)), dtype=np.float32)
            if fo:
                m = min(n, int(fo * SR))
                g[n - m:] *= np.linspace(1, 0, m, dtype=np.float32)
            i = int(von * SR)
            out[i:i + n] += (schleife * g)[: len(out) - i]
        return out


# ---------- Stimmen ----------
class Sprecher:
    KETTE = ("highpass=f=75,equalizer=f=190:t=q:w=1.2:g=-2,equalizer=f=3200:t=q:w=1.0:g=3,"
             "acompressor=threshold=-24dB:ratio=4:attack=4:release=120:makeup=4,alimiter=limit=0.9")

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
                    self.v[rolle] = (voice, sid, s.get("tempo", 1.0), s["modell"].endswith("low"))
                    log(f"Stimme {rolle}: {s['modell']} {s.get('sprecher', '')}")
                    break
                except Exception as e:
                    log(f"Stimme {s['modell']} geht nicht: {e}")
        self.hat_mia = "mia" in self.v
        for a, b in (("nachrichten", "jonas"), ("jonas", "nachrichten"), ("mia", "jonas")):
            if a not in self.v and b in self.v:
                self.v[a] = self.v[b]
        if not self.v:
            sys.exit("Keine Stimme verfügbar.")
        self.neu = 0
        self.cache = {}

    def stimme(self, text, rolle):
        """Text → bearbeitete Stimme (Mono-Samples)."""
        key = (rolle, text)
        if key in self.cache:
            return self.cache[key]
        from piper.config import SynthesisConfig
        voice, sid, tempo, dumpf = self.v[rolle]
        kw = dict(length_scale=(getattr(voice.config, "length_scale", 1.0) or 1.0) * tempo, noise_scale=0.6, noise_w_scale=0.8, normalize_audio=True)
        if sid is not None:
            kw["speaker_id"] = sid
        pcm = b"".join(c.audio_int16_bytes for c in voice.synthesize(fuer_piper(text), SynthesisConfig(**kw)))
        kette = self.KETTE
        p = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(voice.config.sample_rate), "-ac", "1", "-i", "pipe:0",
                            "-af", kette, "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"], input=pcm, capture_output=True, timeout=300)
        a = np.frombuffer(p.stdout, np.float32).copy()
        # auf ungefähr gleiche Lautheit bringen (RMS)
        rms = float(np.sqrt(np.mean(a ** 2))) if len(a) else 0
        if rms > 1e-4:
            a *= 0.12 / rms
        self.neu += 1
        self.cache[key] = a
        return a


def gemini_audio(text, sprecher=None, zeit=120):
    """Natürliche Stimme(n) von Google. sprecher=None: eine Stimme (Puck); sonst Liste der Namen im Dialog."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    if sprecher:
        sc = {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [
            {"speaker": n, "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": GEMINI_STIMME.get(n, "Puck")}}} for n in sprecher]}}
    else:
        sc = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Puck"}}}
    body = {"contents": [{"parts": [{"text": text}]}], "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": sc}}
    for modell in GEMINI_TTS_MODELLE:
        try:
            j = holen(f"https://generativelanguage.googleapis.com/v1beta/models/{modell}:generateContent", zeit, json.dumps(body).encode(),
                      {"Content-Type": "application/json", "x-goog-api-key": key})
            teil = j["candidates"][0]["content"]["parts"][0]["inlineData"]
            rate = int((re.search(r"rate=(\d+)", teil.get("mimeType", "")) or [0, 24000])[1])
            p = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                                "-af", "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                                + "highpass=f=70,acompressor=threshold=-22dB:ratio=3:attack=5:release=150:makeup=3,alimiter=limit=0.9",
                                "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"], input=base64.b64decode(teil["data"]), capture_output=True, timeout=120)
            a = np.frombuffer(p.stdout, np.float32).copy()
            if sek(a) < 0.5:
                raise RuntimeError("zu kurz")
            rms = float(np.sqrt(np.mean(a ** 2)))
            a *= 0.12 / max(rms, 1e-4)
            log(f"  Gemini-Stimme ({modell}): {text[-70:]!r}")
            return a
        except Exception as e:
            log(f"  Gemini-Stimme {modell} geht nicht: {str(e)[:120]}")
            if "429" in str(e):
                return None
    return None


# ---------- Musik ----------
def lied_lokal(m):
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
        for m in self.lieder:
            m["titel"], m["kuenstler"] = html.unescape(m.get("titel", "")), html.unescape(m.get("kuenstler", ""))
        self.zuletzt = dict(zuletzt)   # datei -> wann zuletzt gespielt
        log(f"Musik-Bibliothek: {len(self.lieder)} Lieder ({sum(1 for m in self.lieder if m.get('gesang'))} mit Gesang)")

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


# ---------- Klang-Baukasten ----------
class Studio:
    SOUNDS = ["logo", "nachrichten_opener", "nachrichten_ende", "wetter", "verkehr", "trenner", "whoosh",
              "bett_nachrichten", "bett_show", "bett_wissen", "bett_kennung"]

    def __init__(self, sp):
        self.sp = sp
        self.tmp = Path(tempfile.mkdtemp(prefix="radio_"))
        for o in ("j", "s"):
            (TON / o).mkdir(parents=True, exist_ok=True)
        self.gem_dialoge = GEMINI_DIALOGE_PRO_LAUF
        self.gem_kennungen = GEMINI_KENNUNGEN_PRO_LAUF
        self.snd, self.snd_datei = {}, {}
        for n in self.SOUNDS:
            q = SOUND / f"{n}.mp3"
            ziel = TON / f"j/snd1_{n}.mp3"   # zum direkten Abspielen (Stereo, 128k)
            if not ziel.exists():
                shutil.copy(q, ziel)
            self.snd[n] = lade(q)
            self.snd_datei[n] = ziel
        self.kennung = {k: self._kennung(k, t) for k, t in KENNUNGEN.items()}
        log(f"Kennungen: {sum(1 for f in self.kennung.values() if '_g' in f.stem or '_gem' in f.stem)} mit Gemini-Stimme von {len(self.kennung)}")

    # --- Senderkennungen: Stimme über Kennungs-Bett, am Ende das Sound-Logo ---
    def _kennung(self, key, text):
        roh_gem = TON / f"j/kv_{key}_gem.mp3"
        fertig_gem, fertig_pip, alt_gem = TON / f"j/k2_{key}_g.mp3", TON / f"j/k2_{key}_p.mp3", TON / f"j/k_{key}_gem.mp3"
        if fertig_gem.exists():
            return fertig_gem
        stimme = None
        if roh_gem.exists():
            stimme = lade(roh_gem)
        elif self.gem_kennungen > 0:
            self.gem_kennungen -= 1
            stimme = gemini_audio(STIL_ANSAGE + text)
            if stimme is not None:
                speichern(stimme, roh_gem, lufs=-16)
            else:
                self.gem_kennungen = 0
        if stimme is not None:
            self._kennung_bauen(stimme, fertig_gem)
            fertig_pip.unlink(missing_ok=True)
            return fertig_gem
        if alt_gem.exists():
            return alt_gem
        if not fertig_pip.exists():
            self._kennung_bauen(self.sp.stimme(text, "jonas"), fertig_pip)
        return fertig_pip

    def _kennung_bauen(self, stimme, ziel):
        m = Mischer()
        ende = m.dazu(stimme, 0.45, 1.25, stimme=True)
        m.dazu(self.snd["whoosh"], 0.0, 0.7)
        logo_ab = max(0.3, ende - 0.9)
        m.dazu(self.snd["logo"], logo_ab, 1.0)
        m.bett(self.snd["bett_kennung"], 0.0, logo_ab + 1.1, laut=0.75, unter=0.35, fi=0.25, fo=0.5)
        speichern(m.fertig(), ziel, lufs=-14)

    # --- Stimmen für Zeilen [(wer, text)] ---
    def zeilen_stimme(self, zeilen, gemini=False):
        """Gibt (Samples, [(start, ende)]) zurück. gemini=True: ganzes Gespräch mit Gemini (wenn Kontingent da)."""
        if gemini and self.gem_dialoge > 0 and len({w for w, _ in zeilen}) >= 2:
            self.gem_dialoge -= 1
            text = STIL_DIALOG + "\n".join(f"{w}: {sprechbar(t)}" for w, t in zeilen)
            a = gemini_audio(text, sorted({w for w, _ in zeilen}), 180)
            if a is not None:
                return a, [(0, sek(a))], True
            self.gem_dialoge = 0
        teile, stellen, t = [], [], 0.0
        rnd = random.Random(h12(*[z for _, z in zeilen]))
        for i, (wer, text) in enumerate(zeilen):
            a = self.sp.stimme(text, LEUTE.get(wer, "jonas"))
            if i:
                pause = rnd.uniform(0.12, 0.3)
                teile.append(np.zeros(int(pause * SR), np.float32))
                t += pause
            teile.append(a)
            stellen.append((t, t + sek(a)))
            t += sek(a)
        return (np.concatenate(teile) if teile else np.zeros(1, np.float32)), stellen, False

    def nachrichtenblock(self, nachrichten, wetter=None, verkehr=None):
        """Opener → Nachrichten → (Wetter) → (Verkehr) → Ende, alles über einem durchgehenden Bett."""
        name = f"s/{h12('nb1', nachrichten, wetter, verkehr, self.sp.v['nachrichten'][2])}.mp3"
        ziel = TON / name
        if not ziel.exists():
            m = Mischer()
            op = self.snd["nachrichten_opener"]
            m.dazu(op, 0, 1.0)
            bett_ab = 8 * 60 / 124   # Schlag am Ende des Openers
            t = m.dazu(self.sp.stimme(nachrichten, "nachrichten"), bett_ab + 0.35, stimme=True)
            for snd, text in (("wetter", wetter), ("verkehr", verkehr)):
                if text:
                    s = self.snd[snd]
                    m.dazu(s, t + 0.35, 0.9)
                    t = m.dazu(self.sp.stimme(text, "nachrichten"), t + 0.35 + sek(s) * 0.7, stimme=True)
            ende_ab = t + 0.25
            m.dazu(self.snd["nachrichten_ende"], ende_ab, 0.95)
            m.bett(self.snd["bett_nachrichten"], bett_ab - 0.1, ende_ab + 0.5, laut=0.55, unter=0.2, fi=0.3, fo=0.9)
            speichern(m.fertig(), ziel)
        return name, dauer(ziel)

    def beitrag(self, zeilen, bett="show", vorne=None, gemini=False):
        """Wortbeitrag: (Kennung/Sound vorne) + Stimme(n) über einem Bett. vorne = Kennungs-Schlüssel oder Sound-Name."""
        vk = self.kennung[vorne].name if vorne in self.kennung else (vorne if vorne in self.snd else "")
        basis = h12("b4", zeilen, bett, vk)
        gem_name, pip_name = f"s/{basis}g.mp3", f"s/{basis}.mp3"
        if (TON / gem_name).exists():
            return gem_name, dauer(TON / gem_name), True
        if (TON / pip_name).exists() and not (gemini and self.gem_dialoge > 0):
            return pip_name, dauer(TON / pip_name), False
        stimme, stellen, ist_gem = self.zeilen_stimme(zeilen, gemini)
        m = Mischer()
        t0 = 0.6
        if vorne in self.kennung:
            v = lade(self.kennung[vorne])
            m.dazu(v, 0, 1.0)
            t0 = sek(v) - 0.25
        elif vorne in self.snd:
            v = self.snd[vorne]
            m.dazu(v, 0, 1.0)
            t0 = {"logo": 2.4, "trenner": 1.5}.get(vorne, sek(v) - 0.4)
        m.dazu(stimme, t0)
        m.stimmen += [(t0 + a, t0 + b) for a, b in stellen]
        ende = t0 + sek(stimme)
        if bett:
            m.bett(self.snd[f"bett_{bett}"], max(0, t0 - 0.9), ende + 1.8, laut=0.5, unter=0.16, fi=0.8, fo=1.6)
        name = gem_name if ist_gem else pip_name
        speichern(m.fertig(), TON / name)
        return name, dauer(TON / name), ist_gem

    def ueber(self, zeilen):
        """Moderation, die ÜBER einem Lied läuft (die Musik wird im Player leiser)."""
        name = f"s/{h12('u3', zeilen)}.mp3"
        ziel = TON / name
        if not ziel.exists():
            stimme, _, _ = self.zeilen_stimme(zeilen)
            speichern(np.concatenate([stimme, np.zeros(int(0.3 * SR), np.float32)]), ziel, lufs=-13)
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
    key = h12("n4", *[x.get("id") or x["titel"] for x in haupt], *[x.get("vorspann", "")[:60] for x in haupt])
    cache = TON / f"cache/nachrichten_{key}.json"
    if cache.exists():
        c = json_lesen(cache, {})
        AUSSPRACHE.update({k: v for k, v in (c.get("aussprache") or {}).items() if k not in AUSSPRACHE})
        return c.get("meldungen", [])
    meldungen = [sprechbar(x["titel"]) + " " + sprechbar(x.get("vorspann", "")) for x in haupt]
    try:
        sys.path.insert(0, str(ROOT))
        from podcast import ki
        liste = "\n".join(f"{i + 1}. {x['titel']} – {x.get('vorspann', '')} " + " ".join((x.get('zusammenfassung') or [])[:3]) for i, x in enumerate(haupt))
        antwort = ki("Du bist Nachrichtenredakteur bei OMNIVIA Radio, einem Radio für Jugendliche und Familien.",
                     "Schreib aus diesen Meldungen Radionachrichten zum Vorlesen. Regeln: je Meldung 2 bis 3 kurze, klare Sätze, "
                     "das Wichtigste zuerst, nur Fakten aus dem Text (nichts erfinden), völlig neutral, keine Wertung, keine Abkürzungen. "
                     "Gib JSON zurück: {\"meldungen\": [eine Meldung pro Eintrag, in derselben Reihenfolge, ohne Nummern], "
                     "\"aussprache\": {fremder Name oder schwieriges Wort genau wie im Text: so geschrieben, wie ein Deutscher es aussprechen soll}}. "
                     "In aussprache alle nicht-deutschen Namen von Personen, Orten und Firmen (zum Beispiel \"De Wever\": \"De Weewer\", "
                     "\"Barič\": \"Baritsch\", \"Macron\": \"Makrong\"). Deutsche Wörter nicht.\n\n" + liste, 2000)
        neu_aus = {}
        if isinstance(antwort, dict) and isinstance(antwort.get("aussprache"), dict):
            neu_aus = {str(k).strip(): str(v).strip() for k, v in antwort["aussprache"].items()
                       if 1 < len(str(k).strip()) <= 40 and 0 < len(str(v).strip()) <= 50 and not re.search(r"[<>{}\[\]]", str(v))}
            AUSSPRACHE.update({k: v for k, v in neu_aus.items() if k not in AUSSPRACHE})
        if isinstance(antwort, (list, tuple)):
            roh = [str(z.get("text") if isinstance(z, dict) else z) for z in antwort]
        elif isinstance(antwort, dict):
            roh = [str(z.get("text") if isinstance(z, dict) else z) for z in (antwort.get("meldungen") or [])]
        else:
            roh = str(antwort).splitlines()
        zeilen = [z.strip(" -•*0123456789.") for z in roh if len(str(z).strip()) > 30]
        if len(zeilen) >= max(2, len(haupt) - 2):
            meldungen = [sprechbar(z) for z in zeilen[: len(haupt)]]
            log(f"Radio-Nachrichten von der KI ({len(meldungen)})")
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(json.dumps({"meldungen": meldungen, "aussprache": neu_aus}, ensure_ascii=False), "utf8")   # nur Gelungenes aufheben
            if neu_aus:
                log(f"  Aussprache-Hilfen: {neu_aus}")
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




# ---------- Verkehr ----------
URSACHEN = ["Falschfahrer", "Geisterfahrer", "Unfall", "Pannenfahrzeug", "liegengebliebenes Fahrzeug", "Gegenstände auf der Fahrbahn",
            "Bergungsarbeiten", "Glätte", "Fahrzeugbrand", "Brand", "Tiere auf der Fahrbahn", "Personen auf der Fahrbahn", "Rettungseinsatz"]


def verkehr_lage(jetzt):
    """Autobahn-Meldungen (Autobahn GmbH, Kopie von OMNIVIA Karten) → Radiotext. Gibt dict oder None zurück."""
    try:
        d = holen(VERKEHR_URL, 25)
    except Exception as e:
        log(f"Verkehr nicht erreichbar: {e}")
        return None
    meld, gesehen = [], set()
    for art in ("warning", "closure"):
        for x in (d.get("roh") or {}).get(art, []):
            titel = str(x.get("title") or "")
            if "|" not in titel:
                continue
            strasse, strecke = [s.strip() for s in titel.split("|", 1)]
            if not re.match(r"^A\s?\d{1,3}$", strasse):
                continue
            besch = " ".join(str(z) for z in (x.get("description") or []))
            if art == "closure":
                if "Bauphase" in besch or x.get("display_type") != "CLOSURE":
                    continue   # Dauerbaustellen nerven im Radio
                try:
                    seit = dt.datetime.fromisoformat(str(x.get("startTimestamp")).replace("Z", "+00:00"))
                    if (jetzt - seit).total_seconds() > 12 * 3600:
                        continue
                except Exception:
                    continue
            nr = re.sub(r"\D", "", strasse)
            teil = [s.strip() for s in re.split(r"\s+-\s+", strecke) if s.strip()]
            zwischen = f"zwischen {teil[0]} und {teil[1]}" if len(teil) == 2 else (f"bei {teil[0]}" if teil else "")
            richt = [s.strip() for s in str(x.get("subtitle") or "").split("->")]
            richtung = f"{richt[0]} Richtung {richt[1]}" if len(richt) == 2 and richt[0] and richt[1] else ""
            schluessel = (nr, zwischen, richtung)
            if schluessel in gesehen:
                continue
            gesehen.add(schluessel)
            ursache = next((u for u in URSACHEN if u.lower() in besch.lower()), "")
            verzug = int(x["delayTimeValue"]) if str(x.get("delayTimeValue") or "").isdigit() else 0
            if art == "closure" or str(x.get("isBlocked")) == "true":
                was = "gesperrt"
            elif "Stillstand" in besch or x.get("abnormalTrafficType") == "STATIONARY_TRAFFIC":
                was = "Stillstand"
            elif x.get("abnormalTrafficType") == "QUEUING_TRAFFIC" or "Stau" in besch:
                was = "Stau"
            elif x.get("abnormalTrafficType") == "SLOW_TRAFFIC" or "Stockend" in besch or "stockend" in besch:
                was = "stockender Verkehr"
            else:
                was = ursache or "Behinderungen"
            satz = f"A {nr}" + (f" {richtung}" if richtung else "") + f": {zwischen} {was}".rstrip()
            if ursache and ursache != was:
                satz += f" nach {'einem' if ursache in ('Unfall', 'Fahrzeugbrand', 'Brand', 'Rettungseinsatz') else ''} {ursache}".replace("  ", " ")
            if verzug >= 5:
                satz += f", Zeitverlust etwa {verzug} Minuten"
            satz += "."
            if ursache in ("Falschfahrer", "Geisterfahrer"):
                satz = f"Achtung! Auf der A {nr}" + (f" {richtung}" if richtung else "") + f" {zwischen} kommt Ihnen ein Falschfahrer entgegen. Bitte fahren Sie ganz rechts und überholen Sie nicht."
            dringend = ursache in ("Falschfahrer", "Geisterfahrer") or was == "gesperrt" and art == "warning" or verzug >= 25
            meld.append({"id": h12(x.get("identifier") or titel), "text": satz, "dringend": dringend, "gewicht": (2 if dringend else 0, verzug)})
    meld.sort(key=lambda m: m["gewicht"], reverse=True)
    if not meld:
        return {"text": "Der Verkehr: Auf den Autobahnen bei uns im Südwesten ist gerade alles frei. Gute Fahrt!",
                "kurz": "Der Verkehr: Auf den Autobahnen bei uns ist alles frei.", "dringend": []}
    return {"text": "Der Verkehr auf den Autobahnen bei uns im Südwesten. " + " ".join(m["text"] for m in meld[:4]),
            "kurz": "Der Verkehr. " + " ".join(m["text"] for m in meld[:2]),
            "dringend": [m for m in meld if m["dringend"]][:2]}


# ---------- Sendungen und Moderation ----------
def sendung(h, hat_mia=True):
    """Welche Sendung läuft zu dieser Stunde? None = Nacht."""
    if h >= 22 or h < 6:
        return None
    if h < 10:
        s = {"key": "morgen", "name": "Der Morgen mit Mia und Jonas", "leute": ["Jonas", "Mia"]}
    elif h < 15:
        s = {"key": "mittag", "name": "Jonas am Mittag", "leute": ["Jonas"]}
    elif h < 19:
        s = {"key": "nachmittag", "name": "Mia und Jonas am Nachmittag", "leute": ["Mia", "Jonas"]}
    else:
        s = {"key": "abend", "name": "Der Abend mit Mia", "leute": ["Mia"]}
    if not hat_mia and "Mia" in s["leute"]:
        s = {"key": "", "name": "OMNIVIA Radio mit Jonas", "leute": ["Jonas"]}
    return s


def moderation(h0, show, r, fakt, wissen, hv, app, gruss):
    """Moderationstexte für eine Stunde – von der KI geschrieben, sonst aus Vorlagen. Immer Listen von (wer, text)."""
    leute = show["leute"]
    a, b = leute[0], leute[-1]
    duo = len(leute) > 1
    vorlage = {
        "start": [(a, f"{gruss}Hier ist OMNIVIA Radio, {show['name']}." + (f" Und ich bin heute mit {b} hier!" if duo else " Schön, dass du dabei bist!"))]
                 + ([(b, "Gleich gibt's das Rätsel der Stunde. Erst mal: Musik!")] if duo else []),
        "raetsel": ([(a, f"Zeit fürs Rätsel der Stunde! {b}, bist du bereit?"), (b, "Immer! Leg los."), (a, r["frage"] if r else ""),
                     (b, "Hm. Gute Frage. Ich denk noch drüber nach.")] if duo else
                    [(a, "Zeit fürs Rätsel der Stunde!"), (a, (r["frage"] if r else "") + " Denk mal drüber nach. Die Lösung gibt's nach dem nächsten Lied.")]),
        "raetsel_teaser": [(b, "Na, hast du's? Die Lösung kommt jetzt!")],
        "loesung": [(a, f"Die Lösung vom Rätsel: {r['antwort'] if r else ''}")] + ([(b, "Ach so! Wär ich nie drauf gekommen.")] if duo else []),
        "wissen_an": [(b, f"Und jetzt wird's schlau. Es geht um: {wissen['titel']}.")] if wissen else [],
        "heute_an": [(b, "Zeit für eine kleine Zeitreise.")],
        "fakt": [(a, "Und jetzt was zum Angeben auf dem Schulhof."), (b if duo else a, f"Schon gewusst? {fakt}")] if fakt else [],
        "ecke": [(a, f"Die OMNIVIA-Ecke! Heute: {app['name']}. " + ", ".join([p for p in app.get('punkte', []) if p][:3]) + ". Kostenlos auf kometenwerk punkt github punkt io.")] if app else [],
        "halb": [(b, f"OMNIVIA Radio, {show['name']}. Und weiter geht's!")],
    }
    key = h12("mod2", h0.strftime("%Y%m%d%H"), leute, r and r.get("frage"), fakt, wissen and wissen["titel"], hv and hv["text"], app and app["name"])
    cache = TON / f"cache/mod_{key}.json"
    ki_teil = json_lesen(cache, None)
    if ki_teil is None:
        ki_teil = {}
        try:
            sys.path.insert(0, str(ROOT))
            from podcast import ki
            rollen = ("Mia (schlagfertig, witzig, neugierig) und Jonas (gut gelaunt, ein bisschen tollpatschig, liebt Fakten)" if duo
                      else f"{a} ({'schlagfertig, witzig, neugierig' if a == 'Mia' else 'gut gelaunt, ein bisschen tollpatschig, liebt Fakten'}), allein im Studio")
            infos = {"uhrzeit": f"{h0.hour} Uhr", "sendung": show["name"], "begruessung": gruss.strip() or "keine besondere",
                     "raetsel": r, "fakt": fakt, "wissen_thema": wissen and wissen["titel"],
                     "heute_vor": hv and {"jahr": hv["jahr"], "text": hv["text"]}, "app": app and {"name": app["name"], "punkte": app.get("punkte", [])[:4]}}
            frage = lambda: ki(
                "Du schreibst Moderationen für OMNIVIA Radio, einen jungen Pop-Radiosender (so locker wie SWR3) für Jugendliche und Familien. "
                f"Moderation: {rollen}. Gesprochenes Deutsch, kurze Sätze, natürlich und witzig, Hörer mit du ansprechen. "
                "Keine Emojis, keine Abkürzungen, keine Zahlen als Ziffern außer Jahreszahlen, keine Songtitel, keine Nachrichten, keine Politik, "
                "nichts erfinden: Fakten nur aus den Infos. Niemanden lächerlich machen.",
                "Schreib die Moderationen für diese Stunde. Infos: " + json.dumps(infos, ensure_ascii=False) + "\n\n"
                "Gib JSON zurück. Jeder Schlüssel ist eine Liste von Zeilen {\"wer\": \"Mia\" oder \"Jonas\", \"text\": \"…\"}"
                + ("" if duo else f" (wer ist immer {a})") + ". Schlüssel:\n"
                "start: Begrüßung über dem Intro eines Lieds, 1 bis 2 Zeilen, zusammen höchstens 25 Wörter.\n"
                "raetsel: Das Rätsel stellen, 2 bis 4 Zeilen, die Frage wörtlich drin" + (", einer rät falsch und witzig" if duo else "")
                + ", Lösung NICHT verraten, am Ende: Lösung nach dem nächsten Lied.\n"
                "raetsel_teaser: 1 Zeile, höchstens 10 Wörter, die Lösung kommt gleich.\n"
                "loesung: 2 bis 3 Zeilen, die Lösung klar sagen.\n"
                "wissen_an: 1 bis 2 Zeilen, höchstens 25 Wörter, kündigt das Wissens-Thema an.\n"
                "heute_an: 1 Zeile, kündigt die Zeitreise (heute vor … Jahren) an, ohne das Ereignis zu verraten.\n"
                "fakt: 2 bis 3 Zeilen, der Fakt genau wie in den Infos plus eine kurze Reaktion.\n"
                "ecke: 2 bis 3 Zeilen über die App, nur mit den Infos, am Ende: kostenlos auf kometenwerk punkt github punkt io.\n"
                "halb: 1 Zeile, höchstens 14 Wörter, nach den Kurznachrichten zur halben Stunde, leitet zum Lied über.", 2500)
            try:
                antwort = frage()
            except Exception as e:   # KI kurz überlastet? Einmal kurz warten und nochmal
                log(f"  KI für Moderation: zweiter Versuch ({str(e)[:80]})")
                time.sleep(20)
                antwort = frage()
            if isinstance(antwort, dict):
                for k, v in antwort.items():
                    if k not in vorlage or not isinstance(v, list):
                        continue
                    z = [(str(x.get("wer")), sprechbar(x.get("text"))) for x in v if isinstance(x, dict)]
                    z = [(w if w in leute else a, t) for w, t in z if 3 <= len(t) <= 320]
                    if z and len(z) <= 5:
                        ki_teil[k] = z
                log(f"  Moderation von der KI ({len(ki_teil)} Teile)")
                if len(ki_teil) >= 5:
                    cache.parent.mkdir(exist_ok=True)
                    cache.write_text(json.dumps(ki_teil, ensure_ascii=False), "utf8")
        except Exception as e:
            log(f"  KI für Moderation nicht da – nehme Vorlagen: {str(e)[:120]}")
    out = {}
    for k, v in vorlage.items():
        out[k] = [tuple(z) for z in ki_teil.get(k, [])] or [(w, sprechbar(t)) for w, t in v if t]
    # Sicherheit: Rätsel-Frage muss drin sein, Lösung im Lösungsteil
    if r and not any(r["frage"][:25].lower() in t.lower() for _, t in out["raetsel"]):
        out["raetsel"] = [(w, sprechbar(t)) for w, t in vorlage["raetsel"] if t]
    if r and not any(str(r["antwort"])[:20].lower() in t.lower() for _, t in out["loesung"]):
        out["loesung"] = [(w, sprechbar(t)) for w, t in vorlage["loesung"] if t]
    if fakt and not any(str(fakt)[:30].lower() in t.lower() for _, t in out["fakt"]):
        out["fakt"] = [(w, sprechbar(t)) for w, t in vorlage["fakt"] if t]
    return out

# ---------- Sendeplan ----------
def text_von(zeilen):
    return " ".join(f"{w}: {t}" if w in ("Mia", "Jonas") else t for w, t in zeilen)


def wer_von(zeilen):
    n = []
    for w, _ in zeilen:
        if w in ("Mia", "Jonas") and w not in n:
            n.append(w)
    return " und ".join(n)


class Planer:
    def __init__(self, studio, musik, jetzt):
        self.st, self.musik = studio, musik
        self.meldungen = radio_nachrichten(nachrichten_liste())
        self.wissen = wissen_stuecke()
        self.raetsel = json_lesen(DATEN / "raetsel.json", {}).get("raetsel", [])
        self.fakten = json_lesen(DATEN / "fakten.json", {}).get("fakten", [])
        self.apps = apps_liste()
        self.wetter = wetter_text()
        self.wetter_kurz = wetter_text(True)
        self.verkehr = verkehr_lage(jetzt)
        self.items = []
        self.ende = None   # Ende der Hauptspur
        self.stunde_t = None  # zu welcher Stunde ein Teil gehört (damit beim Neuplanen nichts doppelt kommt)
        self.show = None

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

    def _ueberlapp_wort(self):
        vor = self.letzte()
        return 1.4 if vor and vor["art"] == "musik" else 0.3

    def auf_punkt(self, ziel):
        """Nachrichten pünktlich: läuft das letzte Lied zu lang, wird es (wie im echten Radio) früher ausgeblendet."""
        vor = self.letzte()
        if not vor or vor["art"] != "musik" or self.ende <= ziel + 1.5:
            return
        neu = round(ziel + 1.5 - vor["t"], 2)
        if neu < max(60, vor["l"] - 100):
            return
        vor["l"], vor["fo"] = neu, max(vor.get("fo", 0), 3.5)
        self.ende = vor["t"] + neu
        self.items = [o for o in self.items if not (o.get("o") and vor["t"] <= o["t"] < vor["t"] + 600 and o["t"] + o["l"] > self.ende - 3)]

    def block(self, h, voll=True, mit_verkehr=True, ziel=None):
        if ziel is not None:
            self.auf_punkt(ziel)
        if voll:
            alle = " ".join(self.meldungen) if self.meldungen else "Gerade gibt es keine neuen Meldungen."
            text = f"OMNIVIA Radio, die Nachrichten. Es ist {ZAHL[h]} Uhr. {alle} Alle Hintergründe und Quellen findest du im Nachrichten-Heft."
            wetter = self.wetter
            verkehr = self.verkehr and self.verkehr["text"]
        else:
            kurz = " ".join(self.meldungen[:3]) if self.meldungen else "Gerade gibt es keine neuen Meldungen."
            text = f"OMNIVIA Radio, die Nachrichten in Kürze. Es ist {ZAHL[h]} Uhr{' dreißig' if mit_verkehr != 'nacht' else ''}. {kurz}"
            wetter = self.wetter_kurz
            verkehr = self.verkehr and self.verkehr["kurz"]
        if not mit_verkehr:
            verkehr = None
        d, l = self.st.nachrichtenblock(text, wetter, verkehr)
        mitlesen = " ".join(x for x in (text, wetter, verkehr) if x)
        return self._setzen(d, l, "nachrichten", "Nachrichten" if voll else "Nachrichten in Kürze", ueberlapp=self._ueberlapp_wort(),
                            fi=0.1, fo=0.8, text=sprechbar(mitlesen), wer="Nachrichten · Wetter · Verkehr" if verkehr else "Nachrichten · Wetter")

    def wort(self, zeilen, art, titel, bett="show", vorne=None, gemini=False):
        if not zeilen:
            return None
        d, l, gem = self.st.beitrag(zeilen, bett, vorne, gemini)
        return self._setzen(d, l, art, titel, ueberlapp=self._ueberlapp_wort(), fi=0.15, fo=0.8, text=text_von(zeilen),
                            wer=wer_von(zeilen) or "OMNIVIA Radio", **({"natuerlich": 1} if gem else {}))

    def kennung(self, key):
        f = self.st.kennung.get(key)
        if not f:
            return None
        vor = self.letzte()
        return self._setzen(f"j/{f.name}", dauer(f), "jingle", "OMNIVIA Radio", ueberlapp=1.6 if vor and vor["art"] == "musik" else 0.2, fi=0.1, fo=0.4)

    def sound(self, name):
        f = self.st.snd_datei[name]
        vor = self.letzte()
        return self._setzen(f"j/{f.name}", dauer(f), "jingle", "OMNIVIA Radio", ueberlapp=1.4 if vor and vor["art"] == "musik" else 0.1, fi=0.05, fo=0.3)

    def lied(self, passend_bis=None):
        m = self.musik.naechstes(self.ende, passend_bis)
        if not m:
            return None
        vor = self.letzte()
        mm = vor and vor["art"] == "musik"
        return self._setzen(m["datei"], m["dauer"], "musik", m["titel"], ueberlapp=2.0 if mm else 0.5, fi=0.6 if mm else 0.15, fo=2.0,
                            kuenstler=m["kuenstler"], lizenz=m.get("lizenz", ""), lizenz_url=m.get("lizenz_url", ""), quelle=m.get("quelle_url", ""))

    def _drueber(self, lied, zeilen, wo, titel="Moderation"):
        if not lied or lied["art"] != "musik" or not zeilen:
            return False
        d, l = self.st.ueber(zeilen)
        if l > min(16, lied["l"] - 40):
            return False
        t = lied["t"] + 1.2 if wo == "anfang" else lied["t"] + lied["l"] - l - 2.5
        self.items.append({"t": round(t, 2), "l": l, "d": d, "art": "moderation", "titel": titel, "o": 1, "fi": 0, "fo": 0.2,
                           "h": lied.get("h"), "text": text_von(zeilen), "wer": wer_von(zeilen) or "OMNIVIA Radio"})
        return True

    def lied_mit_ansage(self, zeilen, passend_bis=None):
        """Lied, und die Moderation läuft über dem Intro. Ist sie zu lang, kommt sie vorher über dem Show-Bett."""
        if zeilen:
            _, l = self.st.ueber(zeilen)
            if l > 16:
                self.wort(zeilen, "moderation", "Moderation", bett="show")
                return self.lied(passend_bis)
        lied = self.lied(passend_bis)
        if zeilen and not self._drueber(lied, zeilen, "anfang"):
            pass
        return lied

    def musik_bis(self, ende, kennungen=("id1", "id3", "id5"), moderieren=True, trenner=True):
        rnd = random.Random(int(ende))
        while ende - self.ende > 45:
            rest = ende - self.ende
            vor = self.letzte()
            # Übergang zwischen zwei Liedern: mal Trenner, mal Kennung, mal Moderation, mal direkt überblenden
            wahl = rnd.random()
            ansage = None
            if vor and vor["art"] == "musik" and rest > 150:
                if wahl < 0.3 and trenner:
                    self.sound("trenner")
                elif wahl < 0.48 and kennungen:
                    self.kennung(rnd.choice(kennungen))
                elif wahl < 0.75 and moderieren and self.show:
                    ansage = self._ansage(vor, rnd)
            l = self.lied(rest if rest < 400 else None)
            if not l:
                return
            if ansage:
                self._drueber(l, ansage, "anfang")
        # kleine Lücke bis zum Punkt mit Kennung bzw. Trenner füllen
        if ende - self.ende > 8 and kennungen:
            self.kennung(rnd.choice(kennungen))
        if ende - self.ende > 6 and trenner:
            self.sound("trenner")

    def _ansage(self, vor, rnd):
        """Kurze Moderation über dem Intro: Absage des letzten Lieds (nur wenn der Titel sauber ist) oder Senderansage."""
        a = rnd.choice(self.show["leute"])
        u = uhrzeit(vor["t"] + vor["l"] + 2)
        if titel_ok(vor["titel"], vor.get("kuenstler")):
            satz = rnd.choice([f"Das war {vor.get('kuenstler')} mit {vor['titel']}. Es ist {u}.",
                               f"{vor['titel']} von {vor.get('kuenstler')}. Hier ist OMNIVIA Radio.",
                               f"Gerade lief {vor['titel']} von {vor.get('kuenstler')}. Und weiter geht's."])
        else:
            satz = rnd.choice([f"OMNIVIA Radio, {self.show['name']}. Es ist {u}.", f"Es ist {u}. Hier ist OMNIVIA Radio, mit mehr Musik.",
                               "OMNIVIA Radio. Und hier kommt der nächste Song.", f"Schön, dass du dabei bist. Es ist {u}."])
        return [(a, satz)]

    def stunde(self, h0):
        start, h = h0.timestamp(), h0.hour
        self.stunde_t = int(start)
        if self.ende is None or self.ende < start - 120:
            self.ende = start
        ende = start + 3600
        rnd = random.Random(int(start))
        self.show = sendung(h, self.st.sp.hat_mia)

        if not self.show:   # Nacht: Nachrichten wie am Tag, ein ruhiges Wissensstück, sonst Nachtmusik
            self.block(h, voll=True, ziel=start)
            self.kennung("nacht")
            self.lied()
            stunde_nr = int(start) // 3600
            if h % 2 == 0 and self.wissen:
                w = self.wissen[(stunde_nr // 2 + 3) % len(self.wissen)]
                self.wort([("Sprecher", f"Warum eigentlich? {w['titel']}. {w['text']}")], "wissen", "Warum eigentlich: " + w["titel"], bett="wissen", vorne="wissen")
            elif self.fakten:
                f = self.fakten[(stunde_nr + 11) % len(self.fakten)]
                self.wort([("Sprecher", f"Schon gewusst? {f}")], "fakt", "Schon gewusst?", bett="wissen", vorne="trenner")
            self.musik_bis(start + 1800, kennungen=("nacht",), moderieren=False, trenner=False)
            self.block(h, voll=False, ziel=start + 1800)
            self.kennung("nacht")
            return self.musik_bis(ende, kennungen=("nacht",), moderieren=False, trenner=False)

        duo = len(self.show["leute"]) > 1
        r = self.raetsel[(int(start) // 3600) % len(self.raetsel)] if self.raetsel else None
        f = self.fakten[(int(start) // 3600 + 7) % len(self.fakten)] if self.fakten else None
        w = self.wissen[(int(start) // 7200) % len(self.wissen)] if self.wissen and h % 2 == 0 else None
        hv = None
        if not w:
            alle = heute_vor(h0)
            if alle:
                hv = alle[(int(start) // 3600) % len(alle)]
        app = self.apps[(int(start) // 10800) % len(self.apps)] if self.apps and h % 3 == 1 else None
        gruss = "Guten Morgen! " if h < 10 else "Guten Abend! " if h >= 18 else ""
        mod = moderation(h0, self.show, r, f, w, hv, app, gruss)
        showid = f"show_{self.show['key']}" if self.show["key"] else rnd.choice(["id2", "id4"])

        # --- volle Stunde ---
        self.block(h, voll=True, ziel=start)
        self.kennung(showid)
        if h in (13, 17, 20):
            self.kennung("stueck")
            self.lied_mit_ansage([(self.show["leute"][0], gruss + "Eine halbe Stunde Musik am Stück. Ganz ohne Gequatsche. Viel Spaß!")])
            self.musik_bis(start + 1800, kennungen=("id5",), moderieren=False)
        else:
            l = self.lied_mit_ansage(mod["start"])
            if r:
                self.wort(mod["raetsel"], "raetsel", "Rätsel der Stunde", bett="show", vorne="raetsel", gemini=duo and h in GEMINI_STUNDEN)
                l = self.lied()
                self._drueber(l, mod["raetsel_teaser"], "ende")
                self.wort(mod["loesung"], "raetsel", "Rätsel: die Lösung", bett="show", vorne="trenner")
            self.lied()
            if w:
                self.wort(mod["wissen_an"] + [("Sprecher", f"{w['titel']}. {w['text']}")], "wissen", "Warum eigentlich: " + w["titel"], bett="wissen", vorne="wissen")
            elif hv:
                vor = h0.year - hv["jahr"]
                self.wort(mod["heute_an"] + [(self.show["leute"][-1], f"Heute vor {vor} Jahren, im Jahr {hv['jahr']}: {hv['text']} So steht's bei Wikipedia.")],
                          "heute", f"Heute vor {vor} Jahren", bett="wissen", vorne="logo")
            self.musik_bis(start + 1800)

        # --- halbe Stunde ---
        self.block(h, voll=False, ziel=start + 1800)
        self.kennung(rnd.choice(["id1", "id3"]))
        self.lied_mit_ansage(mod["halb"])
        if h not in (13, 17, 20):
            if f:
                self.wort(mod["fakt"], "fakt", "Schon gewusst?", bett="show", vorne="trenner")
                self.lied()
            if app:
                self.wort(mod["ecke"], "ecke", "OMNIVIA-Ecke: " + app["name"], bett="show", vorne="logo")
        self.musik_bis(ende)

    def dringend(self, jetzt, schon):
        """Dringende Verkehrsmeldung sofort: über das nächste Lied (in mind. 15 Minuten, damit alle Player den Plan haben)."""
        neu = [m for m in (self.verkehr or {}).get("dringend", []) if m["id"] not in schon]
        for m in neu:
            for x in sorted(self.items, key=lambda y: y["t"]):
                if x["art"] != "musik" or x["t"] < jetzt + 900 or x["l"] < 90:
                    continue
                if any(o.get("o") and x["t"] <= o["t"] < x["t"] + 25 for o in self.items):
                    continue
                zeilen = [("Sprecher", "Eine wichtige Verkehrsmeldung. " + m["text"])]
                d, l = self.st.ueber(zeilen)
                self.items.append({"t": round(x["t"] + 1.0, 2), "l": l, "d": d, "art": "moderation", "titel": "Verkehr aktuell", "o": 1,
                                   "fi": 0, "fo": 0.2, "h": x.get("h"), "text": text_von(zeilen), "wer": "Verkehr aktuell"})
                schon.append(m["id"])
                log(f"  Dringende Verkehrsmeldung um {dt.datetime.fromtimestamp(x['t'], BERLIN):%H:%M}: {m['text']}")
                break
        return schon


def main():
    jetzt = dt.datetime.now(BERLIN)
    TON.mkdir(exist_ok=True)
    alt = json_lesen(TON / "sendeplan.json", {})
    naechste = jetzt.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
    altplan = alt.get("plan", []) if alt.get("version") in (2, 3) else []
    # Behalten: alles, was zu einer Stunde VOR der nächsten vollen Stunde gehört (auch wenn es erst kurz danach endet)
    stunde_von = lambda x: x["h"] if x.get("h") else (int(x["t"] + 300) // 3600) * 3600   # ältere Pläne ohne „h“
    behalten = [x for x in altplan if stunde_von(x) < naechste.timestamp() and x["t"] + x["l"] > jetzt.timestamp() - 2 * 3600]
    zuletzt = {x["d"]: x["t"] for x in altplan if x.get("art") == "musik"}
    if not behalten:
        log("Kein passender alter Plan – fange mit der aktuellen Stunde an.")
        naechste = jetzt.replace(minute=0, second=0, microsecond=0)

    sp = Sprecher()
    musik = Musik(zuletzt)
    studio = Studio(sp)
    p = Planer(studio, musik, jetzt)
    # Lieder, die es nicht mehr gibt (Musik-Lauf hat sie entfernt), durch andere ersetzen – sonst gäbe es Stille
    da = {m["datei"]: m for m in musik.lieder}
    for x in behalten:
        if x.get("art") == "musik" and x["d"] not in da and musik.lieder:
            m = max(musik.lieder, key=lambda m: (m["dauer"] >= x["l"], -abs(m["dauer"] - x["l"])))
            x.update(d=m["datei"], titel=m["titel"], kuenstler=m["kuenstler"], lizenz=m.get("lizenz", ""), lizenz_url=m.get("lizenz_url", ""),
                     quelle=m.get("quelle_url", ""), l=min(x["l"], m["dauer"]), fo=max(x.get("fo", 0), 3.0))
            log(f"  Ersetzt (nicht mehr in der Bibliothek) durch: {x['titel']}")
    p.items = list(behalten)
    haupt = [x for x in behalten if not x.get("o")]
    p.ende = (haupt[-1]["t"] + haupt[-1]["l"]) if haupt else None
    for i in range(STUNDEN_VORAUS + (0 if behalten else 1)):
        h0 = naechste + dt.timedelta(hours=i)
        vorher = len(p.items)
        p.stunde(h0)
        log(f"  {h0:%H} Uhr geplant ({len(p.items) - vorher} Teile)")
    gemeldet = p.dringend(jetzt.timestamp(), list(alt.get("verkehr_gemeldet", []))[-30:])

    plan = sorted(p.items, key=lambda x: x["t"])
    (TON / "sendeplan.json").write_text(json.dumps({"version": 3, "stand": jetzt.isoformat(timespec="seconds"), "basis": BASIS,
        "hinweis": "Wird jede Stunde neu geplant. Computerstimmen (Piper; einige Gespräche und Senderkennungen mit Gemini). "
                   "Musik: freie Lizenzen (musik.json im Zweig radio-musik). Verkehr: Autobahn GmbH des Bundes.",
        "verkehr_gemeldet": gemeldet, "plan": plan}, ensure_ascii=False, separators=(",", ":")), "utf8")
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
