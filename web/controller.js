const PID_LABELS = [["kp", "Kp"], ["ki", "Ki"], ["kd", "Kd"], ["integral_cap", "cap"]];

export function pidText(pid) {
  if (pid === null || pid === undefined) return "not published";
  return PID_LABELS.map(([key, text]) => `${text} ${pid[key]}`).join(", ");
}

export function samePid(a, b) {
  return PID_LABELS.every(([key]) => a[key] === b[key]);
}

export function livePid(active) {
  return active && active.pid ? active.pid : null;
}

export function markerLabel(marker) {
  return marker === "v2" ? "Live" : "unknown controller";
}

function recorded(zone) {
  return zone.live.filter((change) => change.controller !== null);
}

export function liveChanged(zone) {
  const seen = new Set(recorded(zone).map((change) => JSON.stringify([change.controller, change.pid])));
  return seen.size > 1;
}

export function mixedControllers(zones) {
  return new Set(zones.flatMap((zone) => recorded(zone).map((change) => change.controller))).size > 1;
}
