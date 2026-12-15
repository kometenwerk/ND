#!/usr/bin/env python3
"""Baut die erfundenen 3D-Figuren des Nachrichten-Hefts aus freien MakeHuman-Teilen (alle CC0).

Figuren: Thorsten und Lena (Sprecher im Studio) und drei Passanten für nachgestellte Straßenumfragen.
Alle Gesichter sind Mischungen aus MakeHuman-Zielformen und sollen keiner echten Person ähneln.

Aufruf:
  python3 bauen.py <makehuman/data> <targets.npz> <teile-Ordner> <ausgabe-Ordner> [name ...]

  makehuman/data  github.com/makehumancommunity/makehuman  (3dobjs/base.obj, rigs/, eyes/)
  targets.npz     PyPI-Paket „makehuman" 1.3.2
  teile-Ordner    makehuman_system_assets_cc0.zip (clothes/, hair/, eyebrows/, skins/)

Jede Figur wird eine .glb mit Skelett (163 Knochen), Hauttextur, Kleidung, Haaren, Augenbrauen
und Gesichts-Ausdrücken (Morph-Ziele für Mund, Blinzeln, Augenbrauen).
"""
import io, json, sys, hashlib
import numpy as np
from PIL import Image as PILImage
from pygltflib import (GLTF2, Scene, Node, Mesh, Primitive, Attributes, Buffer, BufferView, Accessor, Skin,
                       Material, PbrMetallicRoughness, Image, Texture, Sampler, TextureInfo)
from pygltflib import Sparse, AccessorSparseIndices as SparseIndices, AccessorSparseValues as SparseValues

DATA, NPZ, TEILE, AUS = sys.argv[1:5]
NUR = set(sys.argv[5:])
T = np.load(NPZ, allow_pickle=True)

# ------------------------------------------------------------------ Figuren
# geschlecht: 1 = Mann, 0 = Frau · alter in Jahren · muskel/gewicht 0..1 (0.5 = Durchschnitt)
FIGUREN = {
    "thorsten": dict(geschlecht=1, alter=32, muskel=.6, gewicht=.5, groesse=.55, herkunft={"caucasian": 1},
                     haut="young_caucasian_male", haare="short02", brauen="eyebrow001", augen="brown",
                     kleidung=["male_elegantsuit01", "shoes02"], saat=11,
                     gesicht=[("chin/chin-prominent-incr", .3), ("nose/nose-scale-horiz-decr", .2), ("cheek/l-cheek-bones-incr", .25),
                              ("cheek/r-cheek-bones-incr", .25), ("eyebrows/eyebrows-trans-down", .15)]),
    "lena": dict(geschlecht=0, alter=30, muskel=.5, gewicht=.45, groesse=.55, herkunft={"caucasian": 1},
                 haut="young_caucasian_female", haare="long01", brauen="eyebrow010", augen="brown",
                 kleidung=["female_elegantsuit01", "shoes03"], saat=23,
                 anpassen={"female_elegantsuit01": {"farbton": 175}},
                 gesicht=[("nose/nose-scale-horiz-decr", .3), ("mouth/mouth-lowerlip-volume-incr", .2), ("chin/chin-width-decr", .2),
                          ("cheek/l-cheek-bones-incr", .2), ("cheek/r-cheek-bones-incr", .2)]),
    # Passanten für nachgestellte Umfragen (erfunden)
    "passant1": dict(geschlecht=1, alter=66, muskel=.45, gewicht=.62, groesse=.45, herkunft={"caucasian": 1},
                     haut="old_caucasian_male", haare="short04", brauen="eyebrow002", augen="brown",
                     kleidung=["male_casualsuit01", "shoes03"], saat=37, gesicht=[],
                     anpassen={"short04": {"farbe": (.62, .6, .58)}, "eyebrow002": {"farbe": (.55, .53, .5)}}),
    "passantin2": dict(geschlecht=0, alter=22, muskel=.5, gewicht=.42, groesse=.5, herkunft={"african": .8, "caucasian": .2},
                       haut="young_african_female", haare="ponytail01", brauen="eyebrow011", augen="brown",
                       kleidung=["female_casualsuit01", "shoes06"], saat=41, gesicht=[],
                       # MakeHuman-Logo vom T-Shirt entfernen und das Shirt weinrot färben
                       anpassen={"female_casualsuit01": {"logo_weg": [(.79, .23, .1)], "farbton": 135,
                                                         "bereiche": [(0, 0, 1, .43), (.7, .55, 1, .9)]}}),
    "passant3": dict(geschlecht=1, alter=45, muskel=.5, gewicht=.55, groesse=.5, herkunft={"asian": .6, "caucasian": .4},
                     haut="middleage_asian_male", haare="short01", brauen="eyebrow006", augen="brown",
                     kleidung=["male_casualsuit03", "shoes05"], saat=53, gesicht=[]),
}

AUSDRUECKE = ["eye-left-closure", "eye-right-closure", "eyebrows-left-up", "eyebrows-right-up", "eyebrows-left-down",
              "eyebrows-right-down", "eyebrows-left-inner-up", "eyebrows-right-inner-up", "mouth-open", "mouth-corner-puller",
              "mouth-depression", "mouth-pursing", "mouth-compression", "mouth-elevation", "mouth-upward-retraction",
              "mouth-retraction"]

# ------------------------------------------------------------------ Grundmesh
V0, VT, gruppen, akt = [], [], {}, None
for z in open(DATA + "/3dobjs/base.obj"):
    if z.startswith("v "): V0.append([float(x) for x in z.split()[1:4]])
    elif z.startswith("vt "): VT.append([float(x) for x in z.split()[1:3]])
    elif z.startswith("g "): akt = z.split()[1]; gruppen.setdefault(akt, [])
    elif z.startswith("f "):
        q = [p.split("/") for p in z.split()[1:]]
        gruppen[akt].append([(int(a[0]) - 1, int(a[1]) - 1 if len(a) > 1 and a[1] else 0) for a in q])
V0 = np.array(V0); VT = np.array(VT, np.float32); N0 = len(V0)
SCHLUESSEL = set(k.rsplit(".", 1)[0][8:] for k in T.keys())


def ziel(name):
    i = T["targets/" + name + ".index"].astype(np.int64); v = T["targets/" + name + ".vector"].astype(np.float64) / 1000.0
    d = np.zeros((N0, 3)); d[i] = v; return d


skel = json.load(open(DATA + "/rigs/default.mhskel"))
gew = json.load(open(DATA + "/rigs/default_weights.mhw"))["weights"]
knochen = skel["bones"]
def tiefe(b): return 0 if knochen[b]["parent"] is None else 1 + tiefe(knochen[b]["parent"])
NAMEN = sorted(knochen, key=lambda b: (tiefe(b), b)); IDX = {b: i for i, b in enumerate(NAMEN)}
WB = np.zeros((N0, len(NAMEN)), np.float32)
for b, l in gew.items():
    for i, w in l: WB[i, IDX[b]] = w
WB[WB.sum(1) == 0, IDX["head"]] = 1
MORPH0 = [ziel("expression/units/caucasian/" + n) for n in AUSDRUECKE]


def mehrteilig(gewichte):
    """Liefert Liste (Name, Gewicht) für Werte, die zwischen benannten Stufen liegen."""
    return [(k, w) for k, w in gewichte if w > 1e-4]


def makro(f):
    g = f["geschlecht"]
    alt = float(np.clip((f["alter"] - 25) / (90 - 25), 0, 1))
    gs = mehrteilig([("male", g), ("female", 1 - g)])
    al = mehrteilig([("young", 1 - alt), ("old", alt)])
    def stufen(x): return mehrteilig([("min", max(0, 1 - 2 * x)), ("average", 1 - abs(2 * x - 1)), ("max", max(0, 2 * x - 1))])
    mu, ge = stufen(f["muskel"]), stufen(f["gewicht"])
    d = np.zeros((N0, 3))
    for gn, gw in gs:
        for an, aw in al:
            for r, rw in f["herkunft"].items():
                d += ziel(f"macrodetails/{r}-{gn}-{an}") * gw * aw * rw
            for mn, mw in mu:
                for wn, ww in ge:
                    d += ziel(f"macrodetails/universal-{gn}-{an}-{mn}muscle-{wn}weight") * gw * aw * mw * ww
                    p = f"macrodetails/proportions/{gn}-{an}-{mn}muscle-{wn}weight-idealproportions"
                    if p in SCHLUESSEL: d += ziel(p) * gw * aw * mw * ww * .8
                    h = f"macrodetails/height/{gn}-{an}-{mn}muscle-{wn}weight-{'max' if f['groesse'] > .5 else 'min'}height"
                    if h in SCHLUESSEL: d += ziel(h) * gw * aw * mw * ww * abs(f["groesse"] - .5) * 2
    return d


def gesicht(f):
    """Eigenes, erfundenes Gesicht: feste Wünsche + zufällige kleine Abweichungen (gleiche Saat → gleiches Gesicht)."""
    rng = np.random.default_rng(f["saat"])
    d = np.zeros((N0, 3))
    for n, w in f["gesicht"]:
        if n in SCHLUESSEL: d += ziel(n) * w
    kandidaten = sorted(k for k in SCHLUESSEL if k.split("/")[0] in ("nose", "mouth", "chin", "cheek", "eyes", "forehead", "head")
                        and (k.endswith("-incr") or k.endswith("-decr") or k.endswith("-up") or k.endswith("-down")))
    for n in rng.choice(kandidaten, 14, replace=False):
        d += ziel(n) * float(rng.uniform(.1, .35))
    return d


def normalen(P, F):
    n = np.zeros_like(P); a, b, c = P[F[:, 0]], P[F[:, 1]], P[F[:, 2]]; fn = np.cross(b - a, c - a)
    for k in range(3): np.add.at(n, F[:, k], fn)
    l = np.linalg.norm(n, axis=1, keepdims=True); l[l == 0] = 1; return n / l


def mhclo(pfad):
    """Liest eine MakeHuman-Proxy-Datei: Bezugs-Ecken, Gewichte, Versatz, Skalierung, gelöschte Ecken."""
    sc, refs, loesch, modus, info = {}, [], set(), None, {}
    for z in open(pfad, encoding="utf8", errors="ignore"):
        p = z.split()
        if not p or p[0].startswith("#"): continue
        if p[0] in ("x_scale", "y_scale", "z_scale"): sc[p[0][0]] = (int(p[1]), int(p[2]), float(p[3])); modus = None; continue
        if p[0] in ("obj_file", "material", "z_depth"): info[p[0]] = p[1]; continue
        if p[0] == "verts": modus = "v"; continue
        if p[0] == "delete_verts": modus = "d"; continue
        if not (p[0].lstrip("-").replace(".", "").isdigit()):
            if p[0] not in ("vertexboneweights_file", "uuid", "tag", "name", "basemesh"): modus = None
            continue
        if modus == "v":
            if len(p) >= 9: refs.append(([int(x) for x in p[:3]], [float(x) for x in p[3:6]], [float(x) for x in p[6:9]]))
            else: refs.append(([int(p[0])] * 3, [1, 0, 0], [0, 0, 0]))
        elif modus == "d":
            k = 0
            while k < len(p):
                if k + 2 < len(p) and p[k + 1] == "-": loesch.update(range(int(p[k]), int(p[k + 2]) + 1)); k += 3
                else: loesch.add(int(p[k])); k += 1
    return sc, refs, loesch, info


def obj_lesen(pfad):
    pv, pt, pf = [], [], []
    for z in open(pfad, encoding="utf8", errors="ignore"):
        if z.startswith("v "): pv.append(1)
        elif z.startswith("vt "): pt.append([float(x) for x in z.split()[1:3]])
        elif z.startswith("f "):
            q = [p.split("/") for p in z.split()[1:]]
            pf.append([(int(a[0]) - 1, int(a[1]) - 1 if len(a) > 1 and a[1] else 0) for a in q])
    return np.array(pt or [[0, 0]], np.float32), pf


def mhmat(pfad):
    m = {}
    for z in open(pfad, encoding="utf8", errors="ignore"):
        p = z.split(None, 1)
        if len(p) == 2 and not p[0].startswith("#"): m[p[0]] = p[1].strip()
    return m


# ------------------------------------------------------------------ glTF-Helfer
class Glb:
    def __init__(self):
        self.blob = bytearray(); self.bviews = []; self.accs = []; self.mats = []; self.images = []; self.textures = []

    def _roh(self, b):
        while len(self.blob) % 4: self.blob.append(0)
        o = len(self.blob); self.blob.extend(b); return o

    def daten(self, arr, ziel_=None, typ="VEC3", comp=5126, minmax=False):
        a = np.ascontiguousarray(arr); o = self._roh(a.tobytes())
        self.bviews.append(BufferView(buffer=0, byteOffset=o, byteLength=a.nbytes, target=ziel_))
        acc = Accessor(bufferView=len(self.bviews) - 1, componentType=comp, count=len(a), type=typ)
        if minmax: acc.min = a.min(0).tolist(); acc.max = a.max(0).tolist()
        self.accs.append(acc); return len(self.accs) - 1

    def morph(self, x):
        n = len(x); nz = np.where(np.abs(x).sum(1) > 1e-6)[0].astype(np.uint32)
        if len(nz) == 0: nz = np.array([0], np.uint32)
        val = np.ascontiguousarray(x[nz].astype(np.float32))
        o1 = self._roh(nz.tobytes()); self.bviews.append(BufferView(buffer=0, byteOffset=o1, byteLength=nz.nbytes)); bi = len(self.bviews) - 1
        o2 = self._roh(val.tobytes()); self.bviews.append(BufferView(buffer=0, byteOffset=o2, byteLength=val.nbytes)); bv = len(self.bviews) - 1
        self.accs.append(Accessor(componentType=5126, count=n, type="VEC3", min=val.min(0).tolist(), max=val.max(0).tolist(),
                                  sparse=Sparse(count=len(nz), indices=SparseIndices(bufferView=bi, componentType=5125), values=SparseValues(bufferView=bv))))
        return len(self.accs) - 1

    def bild(self, pfad, alpha=False, max_px=1024, anpassen=None):
        import cv2
        im = PILImage.open(pfad); im.load()
        im = im.convert("RGBA" if alpha else "RGB")
        if max(im.size) > max_px: im.thumbnail((max_px, max_px))
        a = np.asarray(im).copy()
        A = anpassen or {}
        h, w = a.shape[:2]
        for cx, cy, r in A.get("logo_weg", []):   # Logo ausmalen und wieder leichte Stoff-Struktur hineinlegen
            maske = np.zeros((h, w), np.uint8); cv2.circle(maske, (int(cx * w), int(cy * h)), int(r * w), 255, -1)
            rgb = cv2.inpaint(np.ascontiguousarray(a[..., :3]), maske, 15, cv2.INPAINT_TELEA)
            ring = cv2.dilate(maske, np.ones((25, 25), np.uint8)) & ~maske
            farbe = np.median(rgb[ring > 0], axis=0)
            rausch = np.random.default_rng(1).normal(0, 5, (h, w, 1))
            glatt_ = np.clip(farbe + rausch, 0, 255)
            m_ = cv2.GaussianBlur((maske > 0).astype(np.float32), (0, 0), 3)[..., None]
            a[..., :3] = (rgb * (1 - m_) + glatt_ * m_).astype(np.uint8)
        if "farbton" in A:   # Farbton drehen (nur in den Bereichen, falls angegeben)
            hsv = cv2.cvtColor(np.ascontiguousarray(a[..., :3]), cv2.COLOR_RGB2HSV)
            gedreht = hsv.copy(); gedreht[..., 0] = (hsv[..., 0].astype(int) + A["farbton"] // 2) % 180
            neu_rgb = cv2.cvtColor(gedreht, cv2.COLOR_HSV2RGB)
            maske = np.zeros((h, w), bool)
            for x0, y0, x1, y1 in A.get("bereiche", [(0, 0, 1, 1)]): maske[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = True
            a[..., :3][maske] = neu_rgb[maske]
        if "farbe" in A:   # Helligkeit behalten, Farbe tauschen (z. B. graue Haare)
            f = a[..., :3].astype(np.float32) / 255; hell = f.mean(2, keepdims=True)
            ref = max(.05, float(np.median(hell[a[..., 3] > 128] if alpha else hell)))
            a[..., :3] = (np.clip(hell / ref * .5 * np.array(A["farbe"], np.float32) * 1.6, 0, 1) * 255).astype(np.uint8)
        im = PILImage.fromarray(a, "RGBA" if alpha else "RGB")
        b = io.BytesIO()
        if alpha: im.save(b, "PNG"); mime = "image/png"
        else: im.save(b, "JPEG", quality=84); mime = "image/jpeg"
        o = self._roh(b.getvalue())
        self.bviews.append(BufferView(buffer=0, byteOffset=o, byteLength=len(b.getvalue())))
        self.images.append(Image(bufferView=len(self.bviews) - 1, mimeType=mime))
        self.textures.append(Texture(source=len(self.images) - 1, sampler=0)); return len(self.textures) - 1

    def material(self, name, rough, tex=None, farbe=(1, 1, 1, 1), maske=False, beidseitig=False):
        pbr = PbrMetallicRoughness(baseColorFactor=list(farbe), metallicFactor=0.0, roughnessFactor=rough)
        if tex is not None: pbr.baseColorTexture = TextureInfo(index=tex)
        m = Material(name=name, pbrMetallicRoughness=pbr, doubleSided=beidseitig)
        if maske: m.alphaMode = "MASK"; m.alphaCutoff = .42
        self.mats.append(m); return len(self.mats) - 1


def figur_bauen(name, f):
    print("==", name)
    V = V0 + makro(f) + gesicht(f)
    if f["geschlecht"] >= .5:   # kleiner Bartschatten-Platz: nichts – Haut-Textur übernimmt das
        pass

    # ---- Kleidung lesen: gelöschte Körper-Ecken sammeln
    teile = []
    geloescht = set()
    for k in f["kleidung"]:
        d = f"{TEILE}/clothes/{k}"; sc, refs, loe, info = mhclo(f"{d}/{k}.mhclo")
        geloescht |= loe; teile.append(("kleid", d, k, sc, refs, info))
    for art, k in (("haar", f["haare"]), ("braue", f["brauen"])):
        d = f"{TEILE}/{'hair' if art == 'haar' else 'eyebrows'}/{k}"; sc, refs, loe, info = mhclo(f"{d}/{k}.mhclo")
        teile.append((art, d, k, sc, refs, info))
    sc_a, refs_a, _, info_a = mhclo(f"{DATA}/eyes/high-poly/high-poly.mhclo")
    teile.append(("augen", f"{DATA}/eyes/high-poly", "high-poly", sc_a, refs_a, info_a))

    # ---- Körper (Haut + Helfer) mit UV
    def flaechen(gs, ohne=None):
        out = []
        for g in gs:
            for fl in gruppen[g]:
                if ohne and any(v in ohne for v, _ in fl): continue
                out.append(fl)
        return out
    teile_koerper = {
        "haut": flaechen(["body"], geloescht),
        "zaehne": flaechen(["helper-upper-teeth", "helper-lower-teeth"]),
        "zunge": flaechen(["helper-tongue"]),
        "wimpern": [],   # Helfer-Wimpern wirken wie dicker Lidstrich – weglassen
    }
    schl, ecken = {}, []
    tri = {}
    for tn, fl in teile_koerper.items():
        out = []
        for face in fl:
            ids = []
            for v, t in face:
                if (v, t) not in schl: schl[(v, t)] = len(ecken); ecken.append((v, t))
                ids.append(schl[(v, t)])
            for k in range(1, len(ids) - 1): out.append([ids[0], ids[k], ids[k + 1]])
        tri[tn] = np.array(out, np.uint32).reshape(-1, 3)
    ev = np.array([e[0] for e in ecken]); et = np.array([e[1] for e in ecken])
    alle_basis = np.concatenate(list(tri.values()))
    # Normalen auf dem Grundmesh (glatt über UV-Nähte)
    basis_f = alle_basis.copy(); basis_f = ev[basis_f]
    NB = normalen(V, basis_f)

    # ---- Proxies einpassen
    def einpassen(sc, refs):
        s = np.array([abs(V[sc[a][0]][k] - V[sc[a][1]][k]) / sc[a][2] for k, a in enumerate("xyz")])
        r_idx = np.array([r[0] for r in refs]); r_w = np.array([r[1] for r in refs]); r_o = np.array([r[2] for r in refs])
        P = (V[r_idx] * r_w[:, :, None]).sum(1) + r_o * s
        return P, r_idx, r_w

    g = Glb()
    prims = []

    def knochen_gewichte(r_idx, r_w):
        w = (WB[r_idx] * r_w[:, :, None]).sum(1)
        return w

    def beste4(w):
        w = w.copy(); w[w.sum(1) == 0, IDX["head"]] = 1
        top = np.argsort(-w, axis=1)[:, :4]
        J = top.astype(np.uint16); W = np.take_along_axis(w, top, 1).astype(np.float32); W /= W.sum(1, keepdims=True)
        return J, W

    boden = V[:, 1].min()
    def m(p): return ((p - [0, boden, 0]) / 10.0).astype(np.float32)

    # Körper-Primitive
    Pk = m(V[ev]); Nk = NB[ev].astype(np.float32); UVk = np.stack([VT[et, 0], 1 - VT[et, 1]], 1).astype(np.float32)
    Jk, Wk = beste4(WB[ev])
    A = dict(POSITION=g.daten(Pk, 34962, minmax=True), NORMAL=g.daten(Nk, 34962), TEXCOORD_0=g.daten(UVk, 34962, "VEC2"),
             JOINTS_0=g.daten(Jk, 34962, "VEC4", 5123), WEIGHTS_0=g.daten(Wk, 34962, "VEC4"))
    morphs = [g.morph((x[ev] / 10.0)) for x in MORPH0]
    haut_pfad = next(iter(sorted(__import__("glob").glob(f"{TEILE}/skins/{f['haut']}/*.png"))))
    t_haut = g.bild(haut_pfad, max_px=1024)
    for tn, rough, mat in [("haut", .55, g.material("haut", .55, t_haut)),
                           ("zaehne", .35, g.material("zaehne", .35, farbe=(.86, .84, .78, 1))),
                           ("zunge", .5, g.material("zunge", .5, farbe=(.55, .2, .22, 1))),
                           ("wimpern", .8, g.material("wimpern", .8, farbe=(.02, .015, .01, 1), beidseitig=True))]:
        if len(tri[tn]) == 0: continue
        prims.append(Primitive(attributes=Attributes(**A), indices=g.daten(tri[tn].reshape(-1), 34963, "SCALAR", 5125),
                               material=mat, targets=[{"POSITION": a} for a in morphs]))
    koerper_mesh = Mesh(name="koerper", primitives=prims, extras={"targetNames": AUSDRUECKE})

    extra_meshes = []
    for art, d, k, sc, refs, info in teile:
        P, r_idx, r_w = einpassen(sc, refs)
        uv, pf = obj_lesen(f"{d}/{info['obj_file']}")
        schl2, pos_i, uv_i, fl = {}, [], [], []
        for face in pf:
            ids = []
            for v, t in face:
                if (v, t) not in schl2: schl2[(v, t)] = len(pos_i); pos_i.append(v); uv_i.append(t)
                ids.append(schl2[(v, t)])
            for q in range(1, len(ids) - 1): fl.append([ids[0], ids[q], ids[q + 1]])
        pos_i = np.array(pos_i); uv_i = np.array(uv_i); F_ = np.array(fl, np.uint32)
        Pp = P[pos_i]
        Np = normalen(P, np.array(pos_i)[F_])[pos_i] if False else None
        # Normalen auf den Proxy-Ecken berechnen
        nv = normalen(P, np.array([[pos_i[a], pos_i[b], pos_i[c]] for a, b, c in F_]))
        Np = nv[pos_i].astype(np.float32)
        UVp = np.stack([uv[uv_i, 0], 1 - uv[uv_i, 1]], 1).astype(np.float32)
        if art == "augen":
            J = np.zeros((len(Pp), 4), np.uint16); W = np.zeros((len(Pp), 4), np.float32)
            J[:, 0] = np.where(Pp[:, 0] > 0, IDX["eye.L"], IDX["eye.R"]); W[:, 0] = 1
        else:
            J, W = beste4(knochen_gewichte(r_idx[pos_i], r_w[pos_i]))
        if art in ("kleid", "haar"):   # minimal nach außen, damit keine Haut durchsticht
            Pp = Pp + Np * (0.012 if art == "kleid" else 0.02)
        Ap = dict(POSITION=g.daten(m(Pp), 34962, minmax=True), NORMAL=g.daten(Np, 34962), TEXCOORD_0=g.daten(UVp, 34962, "VEC2"),
                  JOINTS_0=g.daten(J, 34962, "VEC4", 5123), WEIGHTS_0=g.daten(W, 34962, "VEC4"))
        ziele = None
        if art == "braue":   # Augenbrauen bewegen sich mit den Ausdrücken
            ziele = [{"POSITION": g.morph(((x[r_idx[pos_i]] * r_w[pos_i][:, :, None]).sum(1) / 10.0))} for x in MORPH0]
        mm = mhmat(f"{d}/{info.get('material', k + '.mhmat')}") if art != "augen" else {"diffuseTexture": "../materials/" + f["augen"] + "_eye.png"}
        tex_name = mm.get("diffuseTexture", "")
        alpha = art in ("haar", "braue")
        tex = g.bild(f"{d}/{tex_name}", alpha=alpha, anpassen=f.get("anpassen", {}).get(k)) if tex_name else None
        if art == "augen":
            uvm = UVp[F_].mean(1); horn = (uvm[:, 0] > .8) & ((uvm[:, 1] > .8) | (uvm[:, 1] < .2))
            pr = [Primitive(attributes=Attributes(**Ap), indices=g.daten(F_[~horn].reshape(-1), 34963, "SCALAR", 5125), material=g.material("augen", .15, tex))]
            mesh = Mesh(name="augen", primitives=pr)
        else:
            rough = {"haar": .7, "braue": .8}.get(art, .85)
            mat = g.material(f"{art}-{k}", rough, tex, maske=alpha, beidseitig=alpha or art == "kleid")
            pr = Primitive(attributes=Attributes(**Ap), indices=g.daten(F_.reshape(-1), 34963, "SCALAR", 5125), material=mat)
            if ziele: pr.targets = ziele
            mesh = Mesh(name=f"{art}-{k}", primitives=[pr], extras={"targetNames": AUSDRUECKE} if ziele else None)
        extra_meshes.append(mesh)
        print(f"  {art:6} {k:22} {len(Pp):6} Ecken")

    # ---- Skelett
    GEL = {kk: V[np.array(v)].mean(axis=0) for kk, v in skel["joints"].items()}
    kopfpos = {b: m(GEL[knochen[b]["head"]]) for b in NAMEN}
    nodes = []
    for b in NAMEN:
        p = knochen[b]["parent"]; t = kopfpos[b] - (kopfpos[p] if p else 0)
        nodes.append(Node(name=b, translation=[float(x) for x in t], children=[]))
    for b in NAMEN:
        p = knochen[b]["parent"]
        if p: nodes[IDX[p]].children.append(IDX[b])
    ibm = np.stack([np.linalg.inv(np.array([[1, 0, 0, kopfpos[b][0]], [0, 1, 0, kopfpos[b][1]], [0, 0, 1, kopfpos[b][2]], [0, 0, 0, 1]])).T.reshape(-1)
                    for b in NAMEN]).astype(np.float32)
    A_IBM = g.daten(ibm, None, "MAT4")
    meshes = [koerper_mesh] + extra_meshes
    mesh_nodes = []
    for i, ms in enumerate(meshes):
        nodes.append(Node(name=ms.name, mesh=i, skin=0)); mesh_nodes.append(len(nodes) - 1)
    wurzel = Node(name=name, children=[IDX[b] for b in NAMEN if knochen[b]["parent"] is None] + mesh_nodes,
                  extras={"herkunft": "MakeHuman CC0, erfundene Figur von OMNIVIA", "groesse": float(m(V)[:, 1].max())})
    nodes.append(wurzel)
    gl = GLTF2(asset={"version": "2.0", "generator": "OMNIVIA figuren/bauen.py (MakeHuman CC0)"}, scene=0, scenes=[Scene(nodes=[len(nodes) - 1])],
               nodes=nodes, meshes=meshes, skins=[Skin(joints=list(range(len(NAMEN))), inverseBindMatrices=A_IBM)],
               materials=g.mats, images=g.images, textures=g.textures, samplers=[Sampler(magFilter=9729, minFilter=9987)],
               accessors=g.accs, bufferViews=g.bviews, buffers=[Buffer(byteLength=len(g.blob))])
    gl.set_binary_blob(bytes(g.blob)); gl.save_binary(f"{AUS}/{name}.glb")
    print(f"  → {name}.glb {len(g.blob) / 1e6:.2f} MB, Größe {float(m(V)[:, 1].max()):.2f} m")


for n, f in FIGUREN.items():
    if NUR and n not in NUR: continue
    figur_bauen(n, f)
