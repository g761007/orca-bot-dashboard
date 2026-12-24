"use strict";
// Bot faces. Each bot gets a colour and features from its name, and no two bots share
// them as long as there are enough. Names never get into the SVG or the HTML from here.

const FACE_COLORS = 12;   // --face-0 to --face-11 in tokens.css
const FACE_FEATURES = 16; // 4 kinds of ears x 4 kinds of eyes
const NO_BOT = null; // Orca did not say which bot
const faceTraits = new Map(); // name in NFC -> { hash, color, feature }
const facePictures = new Map(); // bot name -> object URL of the owner's picture, once decoded
const askedPictures = new Set();

function assignFace(name) {
  let hash = 2166136261;
  for (const ch of name) hash = Math.imul(hash ^ ch.codePointAt(0), 16777619) >>> 0;
  const given = [...faceTraits.values()];
  const free = (trait, total, start) => {
    // When all are given away, a new round begins and traits are used again.
    const taken = new Set(given.slice(given.length - (given.length % total)).map((t) => t[trait]));
    let v = start % total;
    while (taken.has(v)) v = (v + 1) % total;
    return v;
  };
  const traits = {
    hash,
    color: free("color", FACE_COLORS, hash >>> 5),
    feature: free("feature", FACE_FEATURES, 4 * ((hash >>> 12) & 3) + ((hash >>> 9) & 3)),
  };
  faceTraits.set(name, traits);
  return traits;
}

// Call it with the whole team before drawing. The order of the names does not matter, and
// bots that join later get what is left, so nobody's face changes while the page is open.
function assignFaces(names) {
  const added = new Set(names.map((n) => n.normalize("NFC")).filter((n) => !faceTraits.has(n)));
  [...added].sort().forEach(assignFace);
}

const FACE_EARS = [
  "M14 13L11 3L24 10L37 3L34 13", "M24 13V4M20 4H28",
  "M16 12Q9 1 20 5L24 12L29 5Q39 1 32 13", "M11 16Q0 7 13 10M37 16Q48 7 35 10",
];
const FACE_EYES = [
  (x) => `<path d="M${x - 3} 24q3-6 6 0" fill="none"/>`,
  (x) => `<circle cx="${x}" cy="23" r="3.2"/><circle class="shine" cx="${x + 1}" cy="22" r="1"/>`,
  (x) => `<rect x="${x - 1.5}" y="20" width="3" height="6" rx="1.5"/>`,
  (x) => `<rect x="${x - 1.5}" y="22" width="3" height="3" rx="1.5"/>`,
];

function drawFace({ hash, color, feature }, size) {
  const r = [7, 12, 18, 22][(hash >>> 4) & 3], eye = FACE_EYES[feature & 3];
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 48 48"><g class="head"><path d="${FACE_EARS[feature >> 2]}"/>` +
    `<rect x="4" y="9" width="40" height="35" rx="${r}"/><rect class="screen" x="8" y="15" width="32" height="22" rx="${r}"/>` +
    `<g class="marks">${eye(17)}${eye(31)}<path d="M21 28q3 ${hash & 128 ? 5 : 3} 6 0" fill="none"/></g><path class="cheeks" d="M12 28h2m20 0h2"/></g></svg>`;
}

const faceBox = (inner, size, color, cls = "") =>
  `<span class="face${cls}" style="--size:${size}px;--tile:var(--face-${color})">${inner}</span>`;

function face(name, size = 28) {
  if (name === NO_BOT) return `<span class="face nobody" style="--size:${size}px" aria-hidden="true">?</span>`;
  const key = name.normalize("NFC"), traits = faceTraits.get(key) || assignFace(key);
  const picture = facePictures.get(name); // an object URL made by this page, never a name
  return picture ? faceBox(`<img alt="" src="${picture}">`, size, traits.color, " photo")
    : faceBox(drawFace(traits, size), size, traits.color);
}

// For messages of the page itself. Not a bot, so it takes no face from the team.
const helperFace = (n, size = 32) => faceBox(drawFace({ hash: n << 4, color: (n * 5) % FACE_COLORS, feature: (n * 7) % FACE_FEATURES }, size), size, (n * 5) % FACE_COLORS);

// The owner's own pictures. A bot keeps its drawn face until its picture is really
// decoded, so a broken file never leaves a hole. Returns whether there is anything new.
async function loadPictures(names) {
  const wanted = names.filter((n) => !askedPictures.has(n));
  wanted.forEach((n) => askedPictures.add(n));
  const loaded = await Promise.all(wanted.map(async (name) => {
    try {
      const res = await fetch(`/api/avatar?${new URLSearchParams({ name })}`);
      if (!res.ok) return false;
      const img = new Image();
      img.src = URL.createObjectURL(await res.blob());
      await img.decode();
      facePictures.set(name, img.src);
      return true;
    } catch (e) {
      return false;
    }
  }));
  return loaded.includes(true);
}
