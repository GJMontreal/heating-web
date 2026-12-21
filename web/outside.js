import { temperatureModel } from "./chart.js";

export const STALE = 3600;
export const OUTSIDE_NAME = "Outside";
export const OUTSIDE_COLOR = "var(--s3)";

export function outsideValues(times, observations, stale = STALE) {
  const values = [];
  let last = -1;
  for (const time of times) {
    while (last + 1 < observations.t.length && observations.t[last + 1] <= time) last += 1;
    values.push(last >= 0 && time - observations.t[last] <= stale ? observations.v[last] : null);
  }
  return values;
}

function stationAt(observations, time) {
  const name = (observations.s || [])[observations.t.indexOf(time)];
  return typeof name === "string" && name !== "" ? name : null;
}

export function outsideSeries({ times, observations, bucket, end, fmt, fmtKnot }) {
  const values = outsideValues(times, observations);
  if (values.every((value) => value === null)) return null;
  const model = temperatureModel({ times, values, bucket, readings: observations, end });
  const named = (value, time) => {
    const station = stationAt(observations, time);
    return station === null ? fmtKnot(value, time) : `${fmtKnot(value, time)}, ${station}`;
  };
  return { name: OUTSIDE_NAME, color: OUTSIDE_COLOR, values, fmt, fmtKnot: named, smooth: true, markers: false, model };
}
