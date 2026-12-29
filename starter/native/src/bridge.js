(() => {
  const replies = new Map();
  let sequence = 0, manage, offer, progress, python, error;
  window.starter = {
    command(action, data = {}) {
      return new Promise(resolve => {
        const id = ++sequence;
        replies.set(id, resolve);
        window.ipc.postMessage(JSON.stringify({ id, action, data }));
      });
    },
    cancel() { return this.command("cancel"); },
    onManage(callback) { manage = callback; },
    onOffer(callback) { offer = callback; },
    onProgress(callback) { progress = callback; },
    onError(callback) { error = callback; },
    onPython(callback) { python = callback; },
    receive(id, result) {
      if (!id) {
        if (result.manage) manage?.(result);
        if (result.offer) offer?.(result);
        if (result.progress) progress?.(result.progress);
        if (result.python) python?.(result.python);
        if (result.error || result.unconfirmed) error?.(result);
        return;
      }
      replies.get(id)?.(result);
      replies.delete(id);
    },
  };
})();
