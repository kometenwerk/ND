# Figuren des Nachrichten-Hefts – Herkunft und Lizenz

Alle Figuren sind **erfunden** und **KI-Figuren**. Ihre Gesichter sind Mischungen aus MakeHuman-Zielformen
und sollen keinem echten Menschen ähneln.

| Datei | Wer | Wofür |
|---|---|---|
| `thorsten.glb` | Thorsten | Sprecher im Studio |
| `lena.glb` | Lena | Sprecherin im Studio |
| `passant1.glb`, `passantin2.glb`, `passant3.glb` | drei erfundene Passanten | nachgestellte Straßenumfragen (immer gekennzeichnet) |

| Teil | Quelle | Lizenz |
|---|---|---|
| Grundmodell `base.obj`, Skelett, Gewichte, Augen | github.com/makehumancommunity/makehuman (`makehuman/data/…`) | **CC0** |
| Zielformen `targets.npz` (Körper, Gesicht, Ausdrücke) | PyPI-Paket `makehuman` 1.3.2 | **CC0** |
| Kleidung, Haare, Augenbrauen, Haut-Bilder | `makehuman_system_assets_cc0.zip` (files.makehumancommunity.org) | **CC0** (seit September 2020, siehe Kopf jeder Datei) |
| Auswahl, Gesichter, Umfärbungen, Animation | eigene Arbeit OMNIVIA (`bauen.py`, `../figur3d.js`) | – |

Auf dem T-Shirt von `passantin2` ist das MakeHuman-Logo herausgemalt (kein fremdes Zeichen auf unseren Figuren).

Neu bauen:
`python3 bauen.py <makehuman/data> <targets.npz> <teile-Ordner> .` (braucht `numpy`, `pygltflib`, `pillow`, `opencv-python`).
