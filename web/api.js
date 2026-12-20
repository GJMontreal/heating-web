const TIMEOUT_MS = 8000;

export class ApiError extends Error {
  constructor(message, status = null) {
    super(message);
    this.status = status;
  }
}

export function get(path, params = {}) {
  return request("GET", path, params);
}

export function put(path, body) {
  return request("PUT", path, {}, body);
}

async function request(method, path, params, body) {
  const url = new URL(path, location.origin);
  for (const [name, value] of Object.entries(params)) url.searchParams.set(name, value);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let response;
  try {
    const options = { method, cache: "no-store", signal: controller.signal };
    if (body !== undefined) Object.assign(options, { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    response = await fetch(url, options);
  } catch (error) {
    throw new ApiError(error.name === "AbortError" ? `${path} timed out` : `${path} did not answer`);
  } finally {
    clearTimeout(timer);
  }
  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.json()).detail || "";
    } catch (error) {
      detail = "";
    }
    throw new ApiError(detail || `${path} answered ${response.status}`, response.status);
  }
  return response.json();
}
