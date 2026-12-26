// 弹出组只存放当前预览的展开状态，不写入表单 XML 或编辑历史。
window.formPopupGroups = function formPopupGroups({
  pane, make, title, paintTitle, group, alignFields, fitPages,
}) {
  const openGroups = [];
  function dismissGroups(keep) {
    while (openGroups.length && !openGroups.at(-1).contains(keep)) {
      openGroups.pop().hideGroup();
    }
  }
  function popupGroup(x, kids) {
    // 弹出组只在原布局中保留标题。展开时再渲染内容，避免隐藏表格参与尺寸计算。
    const anchor = make("popupGroup");
    const trigger = document.createElement("button");
    trigger.className = "popupTrigger form-link";
    trigger.textContent = title(x);
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.setAttribute("aria-expanded", "false");
    paintTitle(trigger, x);
    anchor.append(trigger);
    let panel;
    anchor.hideGroup = () => {
      panel.remove();
      panel = null;
      trigger.setAttribute("aria-expanded", "false");
    };
    anchor.showGroup = () => {
      if (panel) return;
      dismissGroups(anchor);
      panel = make("groupOverlay");
      panel.setAttribute("role", "dialog");
      panel.setAttribute("aria-label", trigger.textContent);
      const close = document.createElement("button");
      close.className = "closeGroup";
      close.setAttribute("aria-label", tr("Закрыть"));
      close.textContent = "×";
      close.onclick = (event) => {
        event.stopPropagation();
        dismissGroups(anchor.parentElement);
        trigger.focus({preventScroll:true});
      };
      const content = group({...x, Behavior:"Usual", ShowTitle:"false", Width:0}, kids);
      panel.append(close);
      if (content) panel.append(content);
      anchor.append(panel);
      openGroups.push(anchor);
      trigger.setAttribute("aria-expanded", "true");
      alignFields(panel);
      anchor.fitGroup();
    };
    anchor.fitGroup = () => {
      const bounds = pane.getBoundingClientRect();
      const rect = trigger.getBoundingClientRect();
      const origin = anchor.getBoundingClientRect();
      // 设计纸张可能比可滚动预览区大。限制浮层尺寸，并在展开后让标题栏和关闭按钮进入视口。
      const viewport = pane.parentElement;
      panel.style.maxWidth = Math.max(0, Math.min(bounds.width, viewport.clientWidth) - 32) + "px";
      panel.style.maxHeight = panel.style.bottom = panel.style.top = "";
      fitPages();
      const left = Math.max(bounds.left + 16, Math.min(rect.left, bounds.right - 16 - panel.offsetWidth));
      panel.style.left = left - origin.left + "px";
      const above = rect.top - bounds.top;
      const below = bounds.bottom - rect.bottom;
      const up = above > below && panel.offsetHeight + 8 > below;
      panel.style[up ? "bottom" : "top"] = "calc(100% + 4px)";
      const available = Math.min(viewport.clientHeight - rect.height - 16, (up ? above : below) - 12);
      panel.style.maxHeight = Math.max(80, available) + "px";
      panel.scrollIntoView({block:"nearest", inline:"nearest"});
    };
    trigger.onclick = () => panel ? dismissGroups(anchor.parentElement) : anchor.showGroup();
    return anchor;
  }
  pane.fitGroups = () => {
    for (const group of openGroups) group.fitGroup();
  };
  pane.closeGroup = () => {
    const current = openGroups.at(-1);
    if (!current) return false;
    dismissGroups(current.parentElement);
    current.firstElementChild.focus({preventScroll:true});
    return true;
  };
  pane.addEventListener("pointerdown", (event) => dismissGroups(event.target));
  return { popupGroup, dismissGroups };
};
