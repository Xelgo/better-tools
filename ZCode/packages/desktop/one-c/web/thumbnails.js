// Thumbnails of common pictures in the navigator and picture chooser: visible rows only, cached by the file stamp.
window.thumbnails = (() => {
  const box = document.getElementById("tree");
  const parallel = 4;
  const cache = new Map(), loading = new Map(), shown = new Map(), visible = new Set();
  const observer = new IntersectionObserver((entries) => {
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting && shown.has(target)) visible.add(target);
      else visible.delete(target);
    }
    pump();
  });

  function show(row, entry) {
    const current = row.querySelector("svg.CommonPicture, img.CommonPicture");
    if (!current || !entry) return;
    if (!entry.src) {
      if (current.localName === "img") current.outerHTML = nodeIcon("CommonPicture");
    } else if (current.getAttribute("src") !== entry.src) {
      // Only an <img> may show the file: scripts inside an SVG never run there.
      const image = new Image(16, 16);
      image.className = "CommonPicture";
      image.alt = "";
      image.draggable = false;
      image.decoding = "sync";
      image.src = entry.src;
      current.replaceWith(image);
    }
  }

  const dataUrl = (blob) => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error);
    reader.onload = () => resolve(reader.result);
    reader.readAsDataURL(blob);
  });

  function load(path) {
    const entry = { src: null, stamp: undefined, stale: false };
    loading.set(path, entry);
    entry.ready = read(path, entry);
    return entry.ready;
  }

  async function read(path, entry) {
    try {
      const response = await apiFetch("thumbnail?path=" + encodeURIComponent(path));
      entry.stamp = response.headers.get("ETag")?.slice(1, -1);
      if (response.status === 200) {
        const src = await dataUrl(await response.blob());
        const probe = new Image();
        probe.src = src;
        await probe.decode();
        entry.src = src;
      }
    } catch {
      // The generic icon stays.
    }
    loading.delete(path);
    cache.set(path, entry);
    for (const [row, other] of shown) if (other === path) show(row, entry);
    pump();
  }

  /** The picture as a data URL, or null when it has no thumbnail. */
  async function source(path) {
    const known = cache.get(path);
    if (loading.has(path)) await loading.get(path).ready;
    else if (!known?.src || known.stale) await load(path);
    return cache.get(path).src;
  }

  function pump() {
    for (const row of visible) {
      if (loading.size >= parallel) break;
      const path = shown.get(row), entry = cache.get(path);
      if (!loading.has(path) && (!entry || entry.stale)) void load(path);
    }
  }

  function stale(path) {
    for (const map of [cache, loading])
      for (const [key, entry] of map) if (!path || key === path) entry.stale = true;
  }

  // Without a native file watcher the stamps of the visible pictures are compared.
  async function compare() {
    const paths = [...new Set([...visible].map((row) => shown.get(row)))]
      .filter((path) => cache.get(path)?.stamp)
      .slice(0, 128);
    if (!paths.length) return;
    const response = await apiFetch("metadata-stamps", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify({ paths }),
    });
    if (!response.ok) return;
    const stamps = await response.json();
    for (const path of paths) if (stamps[path] !== cache.get(path).stamp) stale(path);
  }

  function observe(row, path) {
    shown.set(row, path);
    show(row, cache.get(path));
    observer.observe(row);
  }

  function prune() {
    for (const row of shown.keys()) {
      if (row.isConnected) continue;
      observer.unobserve(row);
      visible.delete(row);
      shown.delete(row);
    }
  }

  return {
    observe, prune, source,
    paint(rows) {
      prune();
      for (const row of box.querySelectorAll(".row[data-i]")) {
        const n = rows[row.dataset.i].n;
        if (n.kind !== "CommonPicture" || !n.path) continue;
        observe(row, n.path);
      }
    },
    async refresh(changes, manual) {
      if (manual || changes.reset || changes.roots.length) stale();
      for (const path of changes.paths) {
        const owner = path.match(/^(?:@\w+\/)?CommonPictures\/[^/.]+/);
        if (owner) stale(owner[0] + ".xml");
      }
      if (changes.polling) await compare();
      pump();
    },
  };
})();
