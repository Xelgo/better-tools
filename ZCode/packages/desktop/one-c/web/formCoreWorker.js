// The same renderer runs in both realms. Only layout and picture decoding run here.
self.window = self;
// Сборка самодостаточна. Встроенный анализатор BSL при запуске в воркере
// пытается догрузить необязательные модули, которых нет в предпросмотре.
const loadCore = self.importScripts;
try {
  self.importScripts = undefined;
  loadCore.call(self, "formCore/core.min.js");
} finally {
  self.importScripts = loadCore;
}

let previous = {}, currentOwner, lastLayout;
// Keep one immutable measurement. postMessage clones it before the scene can mutate it.
function layoutKey(model, width, height) {
  try {
    const key = JSON.stringify([width, height, model]);
    return key.length <= 4 * 1024 * 1024 ? key : null;
  } catch {
    return null;
  }
}
self.onmessage = async ({ data: { owner, forget, model, width, height, edits, opening } }) => {
  if (forget !== undefined) {
    if (forget === currentOwner) previous = {};
    return;
  }
  if (owner !== currentOwner) previous = {};
  currentOwner = owner;
  try {
    const start = performance.now();
    for (const { item, value } of edits || []) item.properties.Width = item.authoredProperties.Width = value;
    const key = opening && layoutKey(model, width, height);
    if (key && lastLayout?.key === key) {
      self.postMessage({ result: lastLayout.result, layoutMs: 0, picturesMs: 0, reused: true });
      return;
    }
    const parser = self.FormPreview, layout = self.LayoutModel;
    const profile = parser.isInterface85Mode(model.interfaceMode) ? "clean-8.5.1" :
      parser.isPlatform85Model(model) ? "taxi-8.5.1" : "taxi-8.3.27";
    const pictures = model.commonPictures || {};
    // Reuse only decoded variants from the same bytes, never across documents.
    for (const [key, resource] of Object.entries(pictures)) {
      const old = previous[key];
      if (resource && old?.data === resource.data && old?.mime === resource.mime)
        resource._layoutVariants = old?._layoutVariants;
    }
    previous = pictures;
    // The model measures PictureDecoration by its natural dimensions. Resolve
    // referenced archives first so it doesn't have to lay the form out twice.
    const pending = new Set();
    function prepare(items) {
      for (const item of items || []) {
        if (item.tag === "PictureDecoration") {
          const picture = item.properties?.Picture;
          const match = /^CommonPicture\.(.+)$/i.exec(picture?.ref || picture);
          const resource = match && layout.pictureResource(pictures, match[1]);
          if (resource?.data && resource._layoutVariants === undefined && /zip/i.test(resource.mime))
            pending.add(layout.pictureVariantsLater(resource));
        }
        prepare(item.childItems);
      }
    }
    prepare(model.childItemsRoot);
    await Promise.all(pending);
    const measured = performance.now();
    const context = {
      profile, window: { width, height }, estimate: true,
      typeOf: item => parser.layoutType(item, model),
      titleOf: item => parser.layoutType(item, model, true),
      requiredOf: item => parser.layoutRequired(item, model),
      pictureVariants(name) {
        const resource = layout.pictureResource(pictures, name);
        if (!resource?.data) return null;
        return layout.pictureVariantsNow(resource);
      },
    };
    const result = layout.layout(model, context);
    // The procedure contains closures used only during measurement.
    delete result.procedure;
    if (opening) lastLayout = key ? { key, result } : null;
    self.postMessage({ result, layoutMs: performance.now() - measured, picturesMs: measured - start });
  } catch (error) {
    self.postMessage({ error: String(error) });
  }
};
