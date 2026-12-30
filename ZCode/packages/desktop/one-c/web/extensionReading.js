// Reading the extension list of an infobase: one attempt at a time, the previous one is cancelled.
// The window owns the table; this module owns the request, its progress and its cancellation.
window.createExtensionReading = ({ button, box, post, begin, clear, render, changed }) => {
  // The connection key with a finished or running attempt, and the attempt itself.
  let known = "", current = null, started = false, painted = false, attempt = 0, reads = 0;
  let waiting = Promise.resolve();
  const idle = () => box.isConnected && $("wsDialog").open;
  const mine = (requestId) => idle() && current?.requestId === requestId;
  function close() {
    void stop();
  }
  function reset() {
    if (current) {
      clearInterval(current.timer);
      $("wsDialog").removeEventListener("close", close);
    }
    current = null;
    box.setAttribute("aria-busy", "false");
    button.textContent = tr("Обновить список");
    // A stopped attempt must not leave its progress text behind.
    if (painted) box.textContent = "";
    painted = false;
  }
  // Cancellation waits for the answer of the interrupted request: its 1C process is stopped by then.
  function stop() {
    // An earlier stop is still in flight: its platform process must be gone before a new request.
    if (!current) return waiting.then(() => false);
    const { requestId, answer } = current;
    reset();
    changed();
    waiting = Promise.all([
      post({ op: "cancelExtensionList", requestId }).catch((error) => {
        // An answer of a replaced attempt must not reach the window.
        if (!current && idle()) $("wsError").textContent = error.message;
      }),
      answer.catch(() => {}),
    ]).then(() => true);
    return waiting;
  }
  async function run(key, request) {
    const generation = ++attempt;
    known = key;
    await stop();
    // A newer attempt or a closed window: this one is not wanted any more.
    if (generation !== attempt || !idle()) return;
    started = true;
    // The progress replaces the table; the marks stay in the window until the new list arrives.
    begin();
    const requestId = crypto.randomUUID();
    const at = Date.now();
    const progress = () => {
      box.textContent = tr("Получение списка расширений… {value} с", { value: (Math.floor((Date.now() - at) / 1000)) + "" });
      painted = true;
    };
    const answer = post({ op: "listExtensions", requestId, ...request });
    current = { requestId, answer, timer: setInterval(progress, 1000) };
    // How many lists were asked for: a test waits for the next one instead of stopping a running attempt.
    button.dataset.reads = String(++reads);
    $("wsDialog").addEventListener("close", close);
    button.textContent = tr("Остановить");
    // The result is announced once: a screen reader must not read the progress every second.
    box.setAttribute("aria-busy", "true");
    progress();
    changed();
    try {
      const result = await answer;
      painted = false;
      if (mine(requestId)) render(result);
    } catch (error) {
      painted = false;
      if (mine(requestId)) {
        box.textContent = "";
        $("wsError").textContent = error.message;
      }
    } finally {
      if (mine(requestId)) {
        reset();
        changed();
      }
    }
  }
  return {
    get busy() {
      return !!current;
    },
    // Returns true when a running attempt was interrupted.
    stop,
    // The button by hand.
    start(prepare) {
      const ready = prepare();
      if (ready) void run(ready.key, ready.request);
    },
    // A new choice of the base reads the list again, even when the base did not change.
    forget() {
      known = "";
    },
    // The same request, but started by a finished choice of the base or of its connection.
    auto(prepare) {
      const ready = prepare();
      if (!ready || ready.key === known) return;
      if (!ready.ready) {
        // The connection changed but is not complete yet: the former list does not belong to it.
        known = ready.key;
        clear();
        return;
      }
      void run(ready.key, ready.request);
    },
    // Reading again what was already read: another engine or a checked connection.
    restart(prepare) {
      if (!started) return;
      const ready = prepare();
      if (ready) void run(ready.key, ready.request);
    },
  };
};
