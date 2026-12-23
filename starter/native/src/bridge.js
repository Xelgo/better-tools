(() => {
  const replies = new Map();
  let sequence = 0, manage, progress;
  window.starter = {
    command(action, data = {}) {
      return new Promise(resolve => {
        const id = ++sequence;
        replies.set(id, resolve);
        window.ipc.postMessage(JSON.stringify({ id, action, data }));
      });
    },
    onManage(callback) { manage = callback; },
    onProgress(callback) { progress = callback; },
    receive(id, result) {
      if (!id) {
        if (result.manage) manage?.(result);
        if (result.progress) progress?.(result.progress);
        if (result.error) document.querySelector("#error").textContent = result.error;
        return;
      }
      replies.get(id)?.(result);
      replies.delete(id);
    },
  };
})();
