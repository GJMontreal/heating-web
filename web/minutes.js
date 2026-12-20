export const MIN_MINUTES = 5;
export const MAX_MINUTES = 240;

export function problemWith(text) {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  const value = Number(trimmed);
  if (!Number.isInteger(value) || value < MIN_MINUTES || value > MAX_MINUTES) {
    return `The boost length must be a whole number from ${MIN_MINUTES} to ${MAX_MINUTES} minutes, or empty.`;
  }
  return null;
}

export function payload(defaultText, entries) {
  const zones = {};
  for (const { sensorPath, text } of entries) {
    if (text.trim() !== "") zones[sensorPath] = { minutes: Number(text.trim()) };
  }
  if (defaultText.trim() === "") return { zones };
  return { default_minutes: Number(defaultText.trim()), zones };
}
