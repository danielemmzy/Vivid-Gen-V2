const DEFAULT_INTERVAL_MS = 4000;
const MAX_INTERVAL_MS = 30000;

export function shouldSchedulePoll(input: {
  visible: boolean;
  terminal: boolean;
  inFlight: boolean;
}) {
  return input.visible && !input.terminal && !input.inFlight;
}

export function getPollingDelay(errorCount: number, intervalMs = DEFAULT_INTERVAL_MS) {
  return Math.min(intervalMs * 2 ** Math.max(0, errorCount), MAX_INTERVAL_MS);
}
