// Realistische 3D-Figuren des Nachrichten-Hefts (erfunden, aus freien MakeHuman-Teilen, CC0).
//
// figurLaden(THREE, "thorsten") lädt figuren/thorsten.glb und liefert ein Objekt mit
//   figur      – die Gruppe für die Szene
//   kopf       – der Kopf-Knochen (für Blick-Richtung und Kamera)
//   animiere({ zeit, dt, mund, zu, blick, gestik, spricht, haltung })
//
// Die Figuren sind KI-Figuren und ähneln keinem echten Menschen.
// three.js-Erweiterungen kommen über die Import-Map („three", „three/addons/") der Seite.

const ADDONS = "three/addons/loaders/GLTFLoader.js";
let loaderVersprechen = null;

// Haltungen: Drehungen (x, y, z in Bogenmaß, erst z, dann y, dann x) im Raum der Figur,
// jeweils zusätzlich zur Haltung der Eltern-Knochen. x < 0 = nach vorne, z: Arme senken.
export const HALTUNGEN = {
  // hinter dem Studiotisch stehend, Hände auf der Tischplatte
  tisch: {
    upperarm01L: [-.18, 0, -.8], upperarm01R: [-.18, 0, .8],
    lowerarm01L: [-.55, -.45, 0], lowerarm01R: [-.55, .45, 0],
    wristL: [.35, 0, 0], wristR: [.35, 0, 0]
  },
  // auf der Straße stehend, Arme locker
  stehen: {
    upperarm01L: [0, 0, -.8], upperarm01R: [0, 0, .8],
    lowerarm01L: [-.12, -.1, 0], lowerarm01R: [-.12, .1, 0]
  }
};

export async function figurLaden(THREE, name, basis = new URL("./figuren/", import.meta.url).href) {
  if (!loaderVersprechen) loaderVersprechen = import(ADDONS).then(m => new m.GLTFLoader());
  const loader = await loaderVersprechen;
  const g = await loader.loadAsync(basis + name + ".glb");
  const figur = g.scene;
  const knochen = {}, morphs = [];
  figur.traverse(o => {
    if (o.isBone) knochen[o.name] = o;
    if (o.isMesh) {
      o.frustumCulled = false;
      if (o.morphTargetDictionary) morphs.push(o);
      const m = o.material;
      if (m && m.map) { m.map.anisotropy = 4; }
      if (m && m.name && m.name.startsWith("haar")) { m.alphaTest = .4; m.depthWrite = true; }
    }
  });
  const ruhe = {};
  for (const [n, b] of Object.entries(knochen)) ruhe[n] = b.quaternion.clone();
  const tmpQ = new THREE.Quaternion(), tmpE = new THREE.Euler(), elternQ = new THREE.Quaternion(), figQ = new THREE.Quaternion();
  // Drehung im Raum der Figur (nicht im eigenen Knochen-Raum): lokal = E⁻¹ · R · E, E = Haltung der Eltern
  function drehe(n, x, y, z) {
    const b = knochen[n]; if (!b) return;
    tmpE.set(x, y, z); tmpQ.setFromEuler(tmpE);
    b.parent.getWorldQuaternion(elternQ);
    figur.getWorldQuaternion(figQ);
    elternQ.premultiply(figQ.invert());
    b.quaternion.copy(elternQ).invert().multiply(tmpQ).multiply(elternQ).multiply(ruhe[n]);
  }
  function zurueck() { for (const [n, b] of Object.entries(knochen)) b.quaternion.copy(ruhe[n]); }
  function morph(name, wert) {
    for (const m of morphs) {
      const i = m.morphTargetDictionary[name];
      if (i !== undefined) m.morphTargetInfluences[i] = wert;
    }
  }
  const kopf = knochen.head;
  const blickLokal = new THREE.Vector3(), kopfWelt = new THREE.Vector3(), invers = new THREE.Matrix4();
  let kopfY = 0, kopfX = 0, laecheln = .12;

  function animiere(z) {
    const H = HALTUNGEN[z.haltung || "tisch"] || {};
    const t = z.zeit || 0, dt = Math.min(.1, z.dt || .04);
    zurueck();
    // Grundhaltung + leichtes Atmen
    for (const [n, w] of Object.entries(H)) drehe(n, ...w);
    const atem = Math.sin(t * 1.6 + (z.phase || 0)) * .012;
    drehe("spine03", -atem * .6, 0, 0); drehe("spine05", atem * .4, 0, 0);
    // Geste mit dem rechten Unterarm beim Sprechen
    const gestik = z.gestik || 0;
    if (gestik > .01 && H.lowerarm01R) {
      const [x, y, zz] = H.lowerarm01R;
      drehe("lowerarm01R", x - gestik * .3 + Math.sin(t * 3) * gestik * .04, y + gestik * .15, zz);
      drehe("wristR", .35 - gestik * .2, 0, 0);
    }
    // Blick: Kopf und Hals drehen sich zum Ziel
    if (z.blick && kopf) {
      figur.updateMatrixWorld(true);
      kopf.getWorldPosition(kopfWelt);
      invers.copy(figur.matrixWorld).invert();
      blickLokal.copy(z.blick).applyMatrix4(invers).sub(kopfWelt.clone().applyMatrix4(invers));
      const zielY = THREE.MathUtils.clamp(Math.atan2(blickLokal.x, blickLokal.z), -.75, .75);
      const zielX = THREE.MathUtils.clamp(-Math.atan2(blickLokal.y, Math.hypot(blickLokal.x, blickLokal.z)), -.3, .3);
      const k = Math.min(1, dt * 3);
      kopfY += (zielY + (z.spricht ? Math.sin(t * 1.3) * .05 : 0) - kopfY) * k;
      kopfX += (zielX + (z.spricht ? Math.sin(t * 2.2) * .03 : 0) - kopfX) * k;
      drehe("neck01", kopfX * .3, kopfY * .35, 0);
      drehe("head", kopfX * .7, kopfY * .65, z.spricht ? Math.sin(t * .9) * .03 : 0);
    }
    // Gesicht
    const mund = z.mund || 0;
    morph("mouth-open", mund * .55);
    morph("mouth-retraction", mund * .18);
    morph("mouth-pursing", Math.max(0, Math.sin(t * 7.3)) * mund * .25);
    laecheln += ((z.spricht ? .18 : .1) - laecheln) * Math.min(1, dt * 2);
    morph("mouth-corner-puller", laecheln);
    const zu = z.zu || 0;
    morph("eye-left-closure", zu); morph("eye-right-closure", zu);
    const brauen = z.spricht ? Math.max(0, Math.sin(t * .9)) * .35 : 0;
    morph("eyebrows-left-up", brauen); morph("eyebrows-right-up", brauen);
  }

  return { figur, kopf, knochen, animiere, morph, drehe, zurueck };
}
