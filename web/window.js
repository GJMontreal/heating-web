const MIN_SECONDS = 5 * 60;
const MAX_SECONDS = 168 * 3600;

export function problemWith(from, to) {
  const start = Date.parse(from) / 1000;
  const end = Date.parse(to) / 1000;
  if (Number.isNaN(start) || Number.isNaN(end)) return "Choose a start and an end.";
  if (end <= start) return "The end must be after the start.";
  if (end - start < MIN_SECONDS || end - start > MAX_SECONDS) return "The window must be 5 minutes to 7 days long.";
  return null;
}
