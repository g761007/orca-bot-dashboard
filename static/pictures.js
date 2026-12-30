"use strict";
// Pictures in comments: small ones below the text of a comment, and a large view of one of them.
// The page asks for a picture by item, comment and number and never learns where the file is.
// The server sends the first frame of an animation; the moving one only comes after Play.

const FIRST_PICTURES = 4; // shown before "+N"
const viewer = document.getElementById("picture");
const loadedPictures = new Map(); // what was asked for -> promise of what fetchPicture() gives
let picturesWanted = new AbortController(), picturesInSight = null;

function commentPicture(comment, n, play) {
  const query = new URLSearchParams({ item: shownItem.row.number, comment, n, ...(play ? { play: 1 } : {}) });
  const key = String(query);
  if (!loadedPictures.has(key)) {
    const loaded = fetchPicture(key, picturesWanted.signal);
    loadedPictures.set(key, loaded);
    loaded.then((url) => { if (url === undefined && loadedPictures.get(key) === loaded) loadedPictures.delete(key); }); // to be asked for again
  }
  return loadedPictures.get(key);
}

// An object URL; null when there is no such picture; undefined when that cannot be said right now, because
// the service or its database does not answer. Decoded first, so a broken file never leaves a hole.
async function fetchPicture(query, signal) {
  let url;
  try {
    const res = await fetch(`/api/picture?${query}`, { signal });
    if (!res.ok) return res.status === 404 ? null : undefined;
    url = URL.createObjectURL(await res.blob());
  } catch (e) { return undefined; }
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    return url;
  } catch (e) {
    URL.revokeObjectURL(url);
    return null;
  }
}

// When the item window closes or shows another item: stop loading, and give the memory back.
function forgetPictures() {
  if (viewer.open) viewer.close();
  picturesInSight?.disconnect();
  picturesInSight = null;
  picturesWanted.abort();
  picturesWanted = new AbortController();
  for (const loaded of loadedPictures.values()) loaded.then((url) => url && URL.revokeObjectURL(url));
  loadedPictures.clear();
}

function goneNode(image) {
  const box = node("div", "nopicture", t("picture.gone"));
  if (image.name) {
    const name = ownNode("small", null, image.name), [, start, end] = /^(.*?)(.{0,4}\.[^.]{1,5}|.{0,4})$/su.exec(name.textContent);
    name.title = name.textContent;
    name.replaceChildren(node("span", null, start), node("span", null, end)); // a long name is cut before its end
    box.append(name);
  }
  return box;
}

// Only what is nearly in sight is loaded: a single picture can have several MB.
function whenInSight(el, load) {
  picturesInSight ??= new IntersectionObserver((seen, observer) => {
    for (const { isIntersecting, target } of seen) {
      if (isIntersecting) { observer.unobserve(target); target.load(); }
    }
  }, { root: $("itemreading"), rootMargin: "150px 0px" });
  el.load = load;
  picturesInSight.observe(el);
}

function smallPicture(comment, n) {
  const image = comment.images[n], li = node("li");
  if (!image.type) { li.append(goneNode(image)); return li; }
  const button = node("button", "thumb"), open = () => showPicture(comment, n, button);
  const opens = () => { // what a click does, unless the picture could not be read
    button.setAttribute("aria-label", t(image.moving ? "picture.open_moving" : "picture.open", { n: n + 1, of: comment.images.length, name: ownText(image.name) }));
    button.onclick = open;
  };
  if (image.moving) button.append(node("span", "moves", { png: "APNG", webp: "WebP" }[image.type] ?? "GIF"));
  const load = async () => {
    const url = await commentPicture(comment.id, n);
    if (!button.isConnected) return; // drawn anew, or another item
    if (url) {
      const img = node("img");
      img.alt = ""; img.src = url; // the button has the name
      button.prepend(img);
    } else if (url === null) {
      const gone = goneNode(image), focused = document.activeElement === button;
      gone.tabIndex = -1;
      li.replaceChildren(gone);
      if (focused) gone.focus();
      if (viewed?.from === button) viewed.from = gone; // where the focus goes when the large view closes
    } else {
      const later = node("span", "later", t("picture.later"));
      button.prepend(later);
      button.setAttribute("aria-label", [later.textContent, ownText(image.name)].filter(Boolean).join(" · "));
      button.onclick = () => { later.remove(); opens(); load(); };
    }
  };
  opens();
  whenInSight(button, load);
  li.append(button);
  return li;
}

function commentPictures(comment) {
  const list = node("ul", "pictures"), all = comment.images.map((_, n) => n);
  const draw = (some) => list.append(...some.map((n) => smallPicture(comment, n)));
  if (all.length <= FIRST_PICTURES) { draw(all); return list; }
  draw(all.slice(0, FIRST_PICTURES));
  const rest = all.slice(FIRST_PICTURES), li = node("li"), more = node("button", "thumb rest", `+${number(rest.length)}`);
  more.setAttribute("aria-label", t("picture.more", { n: rest.length }));
  more.onclick = () => {
    li.remove();
    draw(rest);
    const next = list.children[FIRST_PICTURES].firstChild; // the first new one, also when it is gone
    if (next.matches(".nopicture")) next.tabIndex = -1;
    next.focus();
  };
  li.append(more);
  list.append(li);
  return list;
}

// ---------------------------------------------------------------- the large view
let viewed = null; // { comment, n, play, from: the small picture it was opened with }

function showPicture(comment, n, from) {
  viewed = { comment, n, play: false, from };
  viewer.showModal();
  $("pictureclose").focus();
  drawPicture(true);
}

async function drawPicture(another) {
  const { comment, n, play } = viewed, image = comment.images[n], many = comment.images.length > 1;
  const stage = $("picturestage"), playing = $("pictureplay"), name = ownNode("b", null, image.name);
  $("picturecaption").replaceChildren(name, node("span", null, t("picture.count", { n: n + 1, of: comment.images.length })));
  $("pictureback").hidden = $("picturenext").hidden = !many;
  if (!image.moving && document.activeElement === playing) $("picturenext").focus(); // it goes away
  playing.hidden = !image.moving;
  playing.textContent = t(play ? "picture.stop" : "picture.play");
  if (another) stage.replaceChildren(image.type ? missing("item.loading") : goneNode(image));
  if (!image.type) return;
  const url = await commentPicture(comment.id, n, play);
  if (!viewer.open || viewed.comment !== comment || viewed.n !== n || viewed.play !== play) return; // something else is wanted by now
  if (url) {
    const img = node("img");
    img.alt = ownText(image.name); img.src = url;
    stage.replaceChildren(img);
  } else if (play) {
    viewed.play = false; // the first frame stays
    playing.textContent = t("picture.play");
  } else if (url === null) {
    playing.hidden = true;
    stage.replaceChildren(goneNode(image));
  } else {
    playing.hidden = true;
    const again = node("button", "btn", t("picture.later"));
    again.onclick = () => { $("pictureclose").focus(); drawPicture(true); };
    stage.replaceChildren(again);
  }
}

function stepPicture(by) {
  const count = viewed.comment.images.length;
  if (count < 2) return;
  Object.assign(viewed, { n: (viewed.n + by + count) % count, play: false });
  drawPicture(true);
}

function setUpPictures() {
  $("pictureclose").onclick = () => viewer.close();
  $("pictureback").onclick = () => stepPicture(-1);
  $("picturenext").onclick = () => stepPicture(1);
  $("pictureplay").onclick = () => { viewed.play = !viewed.play; drawPicture(false); };
  viewer.addEventListener("click", (e) => { if (e.target === viewer) viewer.close(); }); // backdrop
  document.addEventListener("keydown", (e) => { // Tab can lead to no element at all, so not only inside
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!viewer.open || !by || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    stepPicture(by);
  });
  viewer.addEventListener("close", () => { // Escape gets here, too; the item window stays open
    $("picturestage").replaceChildren(); // so that nothing goes on moving
    if (viewed.from.isConnected) viewed.from.focus({ preventScroll: true });
  });
}
