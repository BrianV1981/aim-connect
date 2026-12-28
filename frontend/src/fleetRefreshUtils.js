// In-flight deduplication and timer cancellation for /api/sessions fleet refreshes (#429).

export const DEFAULT_FAST_REFRESH_DELAYS_MS = [220, 950];

export function createFleetRefreshController({
  fetchFn,
  fastDelaysMs = DEFAULT_FAST_REFRESH_DELAYS_MS,
  scheduleTimer = setTimeout,
  clearTimer = clearTimeout,
} = {}) {
  let inFlight = false;
  let pendingFollowUp = false;
  let pendingFresh = false;
  let disposed = false;
  const timers = new Set();

  function clearFastTimers() {
    for (const id of timers) {
      clearTimer(id);
    }
    timers.clear();
  }

  async function run(forceFresh = false) {
    if (disposed || typeof fetchFn !== 'function') return;
    const wantFresh = forceFresh === true;
    if (inFlight) {
      pendingFollowUp = true;
      if (wantFresh) pendingFresh = true;
      return;
    }

    inFlight = true;
    try {
      await fetchFn(wantFresh);
    } finally {
      inFlight = false;
      if (!disposed && pendingFollowUp) {
        const nextFresh = pendingFresh;
        pendingFollowUp = false;
        pendingFresh = false;
        void run(nextFresh);
      }
    }
  }

  function scheduleFast() {
    if (disposed) return;
    clearFastTimers();
    for (const ms of fastDelaysMs) {
      const id = scheduleTimer(() => {
        timers.delete(id);
        void run(true);
      }, ms);
      timers.add(id);
    }
  }

  function dispose() {
    disposed = true;
    pendingFollowUp = false;
    pendingFresh = false;
    clearFastTimers();
  }

  return {
    run,
    scheduleFast,
    clearFastTimers,
    dispose,
    get pendingTimerCount() {
      return timers.size;
    },
    get isInFlight() {
      return inFlight;
    },
  };
}
