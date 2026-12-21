const PAD = 2;

export function ageText(seconds) {
  if (seconds === null || seconds === undefined) return "no reading";
  const whole = Math.round(seconds);
  if (whole < 90) return `${whole} s ago`;
  if (whole < 5400) return `${Math.round(whole / 60)} min ago`;
  if (whole < 172800) return `${Math.round(whole / 3600)} h ago`;
  return `${Math.round(whole / 86400)} days ago`;
}

export function clock(date) {
  return [date.getHours(), date.getMinutes(), date.getSeconds()]
    .map((part) => String(part).padStart(PAD, "0"))
    .join(":");
}

export function temperature(value) {
  return value === null || value === undefined ? "–" : value.toFixed(1);
}

export const LEVELS = ["error", "warning", "info", "debug"];

export function levelOf(priority) {
  if (priority === null || priority === undefined) return null;
  if (priority <= 3) return "error";
  if (priority === 4) return "warning";
  if (priority <= 6) return "info";
  return "debug";
}

export function atLeast(level, minimum) {
  if (minimum === "all") return true;
  if (level === null) return false;
  return LEVELS.indexOf(level) <= LEVELS.indexOf(minimum);
}

const UNITS = ["B", "KB", "MB", "GB", "TB"];
const STEP = 1024;

export function byteSize(bytes) {
  let value = bytes;
  let unit = 0;
  while (value >= STEP && unit < UNITS.length - 1) {
    value /= STEP;
    unit += 1;
  }
  return unit === 0 ? `${value} B` : `${value.toFixed(1)} ${UNITS[unit]}`;
}

export function share(part, whole) {
  if (!(whole > 0) || part === null || part === undefined) return 0;
  return Math.max(0, Math.min(1, part / whole));
}

export function storageText(storage) {
  if (!storage.mounted) return "History card not mounted";
  return `History ${byteSize(storage.history_bytes)} of ${byteSize(storage.total_bytes)} used, ${byteSize(storage.free_bytes)} free`;
}
