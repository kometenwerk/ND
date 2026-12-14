#!/usr/bin/env python3
"""OMNIVIA Radio – Stimmen-Test: alle freien Frauenstimmen nacheinander + Chatterbox (Stimme nachbauen).

Läuft von Hand: Actions → „OMNIVIA Radio – Stimmen-Test“. Ergebnis: stimmen-test.mp3 als Download (Artifact).
Mit einer Referenz-Aufnahme in radio/stimmen/mia_referenz.wav nimmt Chatterbox diese Stimme (nur mit Einverständnis!).
"""
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
STIMMEN = ROOT / ".stimmen"
AUS = ROOT / "stimmen-test"
SR = 44100
SATZ = "Hier ist OMNIVIA Radio, der Abend mit Mia. Gleich gibt's das Rätsel der Stunde, und danach richtig gute Musik. Bleib dran!"
PIPER = [("de_DE-kerstin-low", None), ("de_DE-ramona-low", None), ("de_DE-eva_k-x_low", None)]


def zu_samples(pcm, rate, f32=False):
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "f32le" if f32 else "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                        "-af", "loudnorm=I=-16", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"], input=pcm, capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32)


def main():
    AUS.mkdir(exist_ok=True)
    teile, bericht = [], []
    pause = np.zeros(SR, np.float32)
    from piper import PiperVoice
    from piper.config import SynthesisConfig
    from piper.download_voices import download_voice
    STIMMEN.mkdir(exist_ok=True)
    nr = 0
    for modell, sid in PIPER:
        try:
            d = STIMMEN / f"{modell}.onnx"
            if not d.exists():
                download_voice(modell, STIMMEN)
            v = PiperVoice.load(d)
            nr += 1
            text = f"Stimme {nr}. " + SATZ
            pcm = b"".join(c.audio_int16_bytes for c in v.synthesize(text.replace("OMNIVIA", "Omnivia"), SynthesisConfig(normalize_audio=True)))
            teile += [zu_samples(pcm, v.config.sample_rate), pause]
            bericht.append(f"Stimme {nr}: Piper {modell}")
        except Exception as e:
            bericht.append(f"{modell}: geht nicht ({e})")
    # Chatterbox (Stimme nachbauen) – nur Prozessor, darum Zeit messen
    try:
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        t0 = time.time()
        model = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
        laden = time.time() - t0
        ref = ROOT / "radio/stimmen/mia_referenz.wav"
        kw = {"audio_prompt_path": str(ref)} if ref.exists() else {}
        for i, (name, extra) in enumerate([("ruhig", {"exaggeration": 0.5, "cfg_weight": 0.5}), ("lebendig", {"exaggeration": 0.7, "cfg_weight": 0.4})]):
            nr += 1
            text = f"Stimme {nr}. " + SATZ
            t0 = time.time()
            wav = model.generate(text.replace("OMNIVIA", "Omnivia"), language_id="de", **kw, **extra)
            dauer = time.time() - t0
            a = wav.squeeze().cpu().numpy().astype(np.float32)
            teile += [zu_samples(a.tobytes(), model.sr, f32=True), pause]
            bericht.append(f"Stimme {nr}: Chatterbox {name}{' (mit Referenz)' if kw else ' (Standardstimme)'} – {len(a) / model.sr:.1f} s Ton in {dauer:.0f} s gerechnet (Modell laden {laden:.0f} s)")
    except Exception as e:
        bericht.append(f"Chatterbox geht nicht: {str(e)[:300]}")
    alles = np.concatenate(teile) if teile else np.zeros(SR, np.float32)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "128k",
                    str(AUS / "stimmen-test.mp3")], input=alles.tobytes(), check=True)
    (AUS / "bericht.txt").write_text("\n".join(bericht) + "\n", "utf8")
    print("\n".join(bericht))
    if not teile:
        sys.exit(1)


if __name__ == "__main__":
    main()
