#!/usr/bin/env python3
"""OMNIVIA Radio – eigenes Sound-Paket (Sound-Logo, Nachrichten-Opener, Betten, Sounder).

Alles in D-Dur, 124 BPM, mit demselben Sound-Logo (A–Fis–G–A–D). Wird EINMAL gebaut und liegt dann
fertig in radio/sound/. Neu bauen (nur nötig, wenn man den Klang ändern will):

    apt install fluidsynth fluid-soundfont-gm
    pip install midiutil pedalboard numpy
    python3 radio/sound_bauen.py
"""
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from midiutil import MIDIFile
from pedalboard import Pedalboard, Reverb, Compressor, Limiter, HighpassFilter, LowShelfFilter, HighShelfFilter, Gain

SF2 = "/usr/share/sounds/sf2/FluidR3_GM.sf2"
SR = 44100
BPM = 124
BEAT = 60 / BPM
TAKT = 4 * BEAT
ZIEL = Path(__file__).resolve().parent / "sound"
TMP = Path(tempfile.mkdtemp(prefix="sound_"))

# GM-Programme (0-basiert)
KLAVIER, EPIANO, GLOCKE, VIBRA, STREICHER, SYNTHSTR, BRASS, SYNBRASS, SAEGE, PAD, WARMPAD, SYNBASS, EBASS, HIT, PLUCK = \
    0, 4, 9, 11, 48, 50, 61, 62, 81, 88, 89, 38, 33, 55, 45
# Schlagzeug (Kanal 10)
KICK, SNARE, CLAP, HAT, OHAT, CRASH, RIDE, SHAKER, HOLZ_H, HOLZ_T, TAMB = 36, 38, 39, 42, 46, 49, 51, 70, 76, 77, 54

D = {"D2": 38, "A1": 33, "B1": 35, "G1": 31, "Fis2": 42, "E2": 40, "D3": 50, "A2": 45, "B2": 47, "G2": 43,
     "A3": 57, "D4": 62, "Fis4": 66, "G4": 67, "A4": 69, "B4": 71, "Cis5": 73, "D5": 74, "E5": 76, "Fis5": 78, "G5": 79, "A5": 81, "B5": 83, "D6": 86}
# Akkorde der Grundfolge D – h – G – A
AKK = [("D2", ["D4", "Fis4", "A4"]), ("B1", ["D4", "Fis4", "B4"]), ("G1", ["D4", "G4", "B4"]), ("A1", ["Cis5", "E5", "A4"])]
LOGO = [(0, .5, "A5"), (.5, .5, "Fis5"), (1, .5, "G5"), (1.5, .5, "A5"), (2, 2.5, "D6")]   # das Sound-Logo


class Stueck:
    def __init__(self):
        self.spuren = []   # (programm, kanal, [(beat, dauer, note, lautst)])

    def spur(self, prog, noten, kanal=None):
        self.spuren.append((prog, kanal, noten))

    def rendern(self, laenge_s):
        mid = MIDIFile(len(self.spuren), deinterleave=False)
        k = 0
        for i, (prog, kanal, noten) in enumerate(self.spuren):
            ch = 9 if kanal == "drums" else k
            if kanal != "drums":
                k = k + 1 if k + 1 != 9 else 10
            mid.addTempo(i, 0, BPM)
            if ch != 9:
                mid.addProgramChange(i, ch, 0, prog)
            for b, d, n, v in noten:
                mid.addNote(i, ch, D[n] if isinstance(n, str) else n, b, d, int(max(1, min(127, v))))
        mf, wf = TMP / "x.mid", TMP / "x.wav"
        with open(mf, "wb") as f:
            mid.writeFile(f)
        subprocess.run(["fluidsynth", "-ni", "-q", "-g", "0.6", "-r", str(SR), "-F", str(wf), SF2, str(mf)], check=True, capture_output=True)
        a = lesen(wf)
        n = int(laenge_s * SR)
        return np.pad(a, ((0, 0), (0, max(0, n - a.shape[1]))))[:, :n]


def lesen(datei):
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(datei), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32).reshape(-1, 2).T.copy()


def rauschen(dauer, von=400, bis=9000, auf=True, laut=0.25):
    """Whoosh / Riser: gefiltertes Rauschen, das an- oder abschwillt."""
    n = int(dauer * SR)
    x = np.random.default_rng(7).standard_normal((2, n)).astype(np.float32)
    # gleitender Tiefpass: zwei Bänder überblenden
    t = np.linspace(0, 1, n, dtype=np.float32)
    kurve = t ** 2 if auf else (1 - t) ** 1.5
    hell = Pedalboard([HighpassFilter(bis * 0.4)])(x, SR)
    dunkel = Pedalboard([HighpassFilter(von)])(x, SR) * 0.4
    return (dunkel * (1 - kurve) + hell * kurve) * kurve * laut


def fertig(a, hall=0.18, raum=0.35, ziel=None, lufs=-15, loop=False):
    kette = Pedalboard([HighpassFilter(35), LowShelfFilter(110, 2.0), HighShelfFilter(9000, 2.5),
                        Reverb(room_size=raum, wet_level=hall, dry_level=1.0, width=0.9),
                        Compressor(threshold_db=-16, ratio=3, attack_ms=8, release_ms=150), Gain(3), Limiter(-1.0, 80)])
    if loop:   # nahtlos: dreimal hintereinander bearbeiten und die Mitte nehmen
        n = a.shape[1]
        a = kette(np.concatenate([a, a, a], axis=1), SR)[:, n:2 * n]
    else:
        a = kette(a, SR)
    wav = TMP / "f.wav"
    import wave
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes((np.clip(a.T, -1, 1) * 32767).astype("<i2").tobytes())
    ziel = ZIEL / ziel
    af = f"loudnorm=I={lufs}:TP=-1.2:LRA=9" if not loop else f"loudnorm=I={lufs}:TP=-1.2:LRA=9:linear=true"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-af", af, "-ar", str(SR), "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k", str(ziel)], check=True)
    print("✓", ziel.name, f"{a.shape[1] / SR:.1f} s")


def mix(*teile):
    n = max(t.shape[1] for t in teile)
    return sum(np.pad(t, ((0, 0), (0, n - t.shape[1]))) for t in teile)


def versetzt(a, sek):
    return np.pad(a, ((0, 0), (int(sek * SR), 0)))


# ---------- Bausteine ----------
def logo_noten(start, lautst=100, oktave=0, schnell=1.0):
    return [(start + b * schnell, d * schnell, D[n] + 12 * oktave, lautst) for b, d, n in LOGO]


def logo():
    """Sound-Logo: Riser, dann die fünf Töne mit Glocke, Synth-Brass und Streichern, D-Dur-Akkord drunter."""
    s = Stueck()
    vor = 2.0   # Beats Anlauf
    s.spur(GLOCKE, logo_noten(vor, 105))
    s.spur(SYNBRASS, logo_noten(vor, 92, -1))
    s.spur(VIBRA, logo_noten(vor, 85))
    s.spur(STREICHER, [(vor + 2, 3, n, 80) for n in ["D4", "Fis4", "A4", "D5"]])
    s.spur(WARMPAD, [(vor, 5, n, 70) for n in ["D4", "A4"]])
    s.spur(SYNBASS, [(vor + 2, 2.5, "D2", 105)])
    s.spur(0, [(vor + 2, 1, KICK, 120), (vor + 2, 2, CRASH, 95), (vor - .5, .25, SNARE, 70), (vor - .25, .25, SNARE, 90)], "drums")
    a = s.rendern((vor + 6) * BEAT)
    return mix(a, rauschen(vor * BEAT + 0.05, auf=True, laut=0.18))


def opener():
    """Nachrichten-Opener: Ticken, Puls, Streicher schwellen an, dann das Logo im Blech – mit Schlag am Ende."""
    s = Stueck()
    takte = 2
    ende = takte * 4
    s.spur(0, [(b * .25, .2, HOLZ_H if b % 4 == 0 else HOLZ_T, 95 if b % 4 == 0 else 60) for b in range(ende * 4)]
           + [(ende, 1, KICK, 127), (ende, 3, CRASH, 110), (ende - 1, .25, SNARE, 80), (ende - .5, .25, SNARE, 95), (ende - .25, .25, SNARE, 110)], "drums")
    s.spur(SYNBASS, [(b * .5, .45, "D2", 90 + (b % 2) * 10) for b in range(ende * 2)] + [(ende, 3, "D2", 120)])
    s.spur(STREICHER, [(0, ende, n, 70) for n in ["D4", "A4"]] + [(ende, 3, n, 110) for n in ["D4", "Fis4", "A4", "D5"]])
    s.spur(BRASS, logo_noten(4, 105, -1))
    s.spur(GLOCKE, logo_noten(4, 100))
    s.spur(HIT, [(ende, 2, n, 115) for n in ["D4", "A4", "D5"]])
    return s.rendern((ende + 4) * BEAT)


def bett(art, takte=32):
    """Nahtlos schleifbares Bett (Grundfolge D–h–G–A)."""
    s = Stueck()
    vor = 2
    tk = range(takte + vor)
    bass, pad, hat, uhr, pluck, kick, klavier = [], [], [], [], [], [], []
    for t in tk:
        i = (t - vor) % takte
        root, akk = AKK[i % 4]
        b0 = t * 4
        if art == "nachrichten":
            bass += [(b0 + k * .5, .42, root, 78 + (k % 2) * 8) for k in range(8)]
            pad += [(b0, 4, n, 52) for n in akk]
            hat += [(b0 + k * .25, .2, HAT, 34 + (k % 2) * 6) for k in range(16)] if (i // 8) % 2 else [(b0 + k * .5, .2, HAT, 38) for k in range(8)]
            uhr += [(b0 + k, .2, HOLZ_T, 40) for k in range(4)]
            pluck += [(b0 + k * .75, .3, n, 40) for k, n in enumerate([akk[0], akk[1], akk[2], akk[1], akk[0]][: 5])]
        elif art == "show":
            bass += [(b0 + k * .5, .4, root, 92 if k % 2 == 0 else 70) for k in range(8)]
            pad += [(b0, 4, n, 55) for n in akk]
            kick += [(b0 + k, .5, KICK, 85) for k in range(4)] + [(b0 + 1, .3, CLAP, 70), (b0 + 3, .3, CLAP, 70)]
            hat += [(b0 + k + .5, .2, OHAT if i % 8 == 7 and k == 3 else HAT, 55) for k in range(4)] + [(b0 + k * .25, .15, SHAKER, 30) for k in range(16)]
            pluck += [(b0 + k * .5, .4, akk[k % 3] + (12 if k % 4 == 3 else 0) if isinstance(akk[k % 3], int) else D[akk[k % 3]] + (12 if k % 4 == 3 else 0), 52) for k in range(8)]
        elif art == "wissen":
            bass += [(b0, 3.8, root, 70)]
            pad += [(b0, 4, n, 50) for n in akk]
            klavier += [(b0 + k * .5, .9, D[akk[k % 3]] + (12 if k >= 4 else 0), 55 - k * 2) for k in range(8)]
            hat += [(b0 + k + .5, .2, SHAKER, 28) for k in range(4)]
        elif art == "kennung":
            bass += [(b0 + k * .5, .4, root, 90) for k in range(8)]
            pad += [(b0, 4, n, 60) for n in akk]
            kick += [(b0 + k, .5, KICK, 95) for k in range(4)] + [(b0 + 1, .3, CLAP, 80), (b0 + 3, .3, CLAP, 80)]
            hat += [(b0 + k * .5, .2, HAT, 60) for k in range(8)]
            pluck += [(b0 + k * .25, .2, D[akk[k % 3]] + 12, 50) for k in range(16)]
    s.spur(SYNBASS if art != "wissen" else EBASS, bass)
    s.spur(WARMPAD, pad)
    if pluck:
        s.spur(PLUCK if art != "nachrichten" else EPIANO, pluck)
    if klavier:
        s.spur(KLAVIER, klavier)
    s.spur(0, hat + uhr + kick, "drums")
    a = s.rendern((takte + vor) * TAKT)
    return a[:, int(vor * TAKT * SR): int((vor + takte) * TAKT * SR)]


def sounder(art):
    s = Stueck()
    if art == "wetter":       # Glitzer + Logo-Ende
        s.spur(GLOCKE, [(k * .25, .5, D[n], 95) for k, n in enumerate(["D5", "Fis5", "A5", "D6"])] + [(1, 2, "D6", 90)])
        s.spur(VIBRA, [(1, 2, n, 80) for n in ["Fis5", "A5"]])
        s.spur(WARMPAD, [(0, 3, n, 60) for n in ["D4", "A4"]])
        s.spur(0, [(1, 1, RIDE, 70)], "drums")
        return mix(s.rendern(4 * BEAT), rauschen(1 * BEAT, auf=True, laut=0.1))
    if art == "verkehr":      # schnelles Ticken + Logo eine Quarte höher im Blech
        s.spur(0, [(k * .25, .2, HOLZ_H, 70 + k * 4) for k in range(8)] + [(2, 1, KICK, 115), (2, 2, CRASH, 80)], "drums")
        s.spur(SYNBRASS, [(b + .5, d * .6, D[n] + 5 - 12, 100) for b, d, n in LOGO])
        s.spur(GLOCKE, [(b + .5, d * .6, D[n] + 5, 90) for b, d, n in LOGO])
        s.spur(SYNBASS, [(2, 1.5, D["G2"] - 12, 110)])
        return s.rendern(6 * BEAT)
    if art == "ende":         # Nachrichten-Ende: letzte Logo-Töne, Schlag, ausklingen
        s.spur(BRASS, [(0, .5, D["G4"], 100), (.5, 3, D["A4"], 105)])
        s.spur(GLOCKE, [(0, .5, "G5", 100), (.5, 3, "A5", 100), (.5, 3, "D6", 80)])
        s.spur(STREICHER, [(.5, 3, n, 95) for n in ["D4", "Fis4", "A4"]])
        s.spur(SYNBASS, [(.5, 2, "D2", 110)])
        s.spur(0, [(.5, 1, KICK, 120), (.5, 2, CRASH, 100)], "drums")
        return s.rendern(5 * BEAT)
    if art == "trenner":      # kurzer Übergang zwischen zwei Liedern
        s.spur(GLOCKE, logo_noten(1, 95, 0, 0.5))
        s.spur(SYNBRASS, logo_noten(1, 85, -1, 0.5))
        s.spur(0, [(2, 1, KICK, 115), (2, 1.5, CRASH, 70)], "drums")
        return mix(s.rendern(4.5 * BEAT), rauschen(1 * BEAT, auf=True, laut=0.16))
    if art == "rausch":       # nur Whoosh
        return mix(rauschen(0.5, auf=True, laut=0.2), versetzt(rauschen(0.5, auf=False, laut=0.2), 0.5))
    raise ValueError(art)


def main():
    ZIEL.mkdir(exist_ok=True)
    fertig(logo(), ziel="logo.mp3", lufs=-14)
    fertig(opener(), ziel="nachrichten_opener.mp3", lufs=-14)
    fertig(sounder("ende"), ziel="nachrichten_ende.mp3", lufs=-14)
    fertig(sounder("wetter"), ziel="wetter.mp3", lufs=-15)
    fertig(sounder("verkehr"), ziel="verkehr.mp3", lufs=-14)
    fertig(sounder("trenner"), ziel="trenner.mp3", lufs=-14)
    fertig(sounder("rausch"), ziel="whoosh.mp3", lufs=-18)
    for art in ("nachrichten", "show", "wissen", "kennung"):
        fertig(bett(art, 16 if art == "kennung" else 32), hall=0.12, ziel=f"bett_{art}.mp3", lufs=-17, loop=True)


if __name__ == "__main__":
    main()
