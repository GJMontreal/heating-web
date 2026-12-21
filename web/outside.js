export const STALE = 3600;
export const OUTSIDE_NAME = "Outside";
export const OUTSIDE_COLOR = "var(--s3)";

export function outsideValues(times, observations, stale = STALE) {
  const values = [];
  let after = 0;
  for (const time of times) {
    while (after < observations.t.length && observations.t[after] < time) after += 1;
    const exact = after < observations.t.length && observations.t[after] === time;
    const early = exact ? after : after - 1;
    const first = early >= 0 ? [observations.t[early], observations.v[early]] : null;
    const last = after < observations.t.length ? [observations.t[after], observations.v[after]] : null;
    const near = [first, last].filter((point) => point !== null && Math.abs(point[0] - time) <= stale);
    if (near.length === 0) values.push(null);
    else if (near.length === 2 && first[0] !== last[0]) {
      values.push(first[1] + (last[1] - first[1]) * (time - first[0]) / (last[0] - first[0]));
    } else values.push(near[0][1]);
  }
  return values;
}

export function outsideSeries(times, observations, fmt) {
  const values = outsideValues(times, observations);
  if (values.every((value) => value === null)) return null;
  return { name: OUTSIDE_NAME, color: OUTSIDE_COLOR, values, fmt };
}
