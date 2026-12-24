export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export function statusMessage(status: number) {
  switch (status) {
    case 401:
      return "Session expired. Open the editor from the launcher again.";
    case 413:
      return "The upload is too large. Choose a smaller file.";
    case 422:
      return "Check the file format and the values you entered.";
    case 507:
      return "Storage is full. Free up disk space and try again.";
    case 500:
    case 502:
    case 503:
    case 504:
      return "VMerger could not finish the request. Check Storage and API in Service details and retry.";
    default:
      return "VMerger sent an unreadable response. Reopen the editor and try again.";
  }
}

export async function readResponse<T>(response: Response): Promise<T> {
  if (response.status === 401)
    window.dispatchEvent(new Event("session-expired"));
  const text = await response.text().catch(() => "");
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new ApiError(response.status, statusMessage(response.status));
  }
  if (!response.ok) {
    const detail = data?.detail;
    const message =
      typeof detail === "string" && !/invalid json|json decode/i.test(detail)
        ? detail
        : statusMessage(response.status);
    throw new ApiError(response.status, message);
  }
  return data;
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let response;
  try {
    response = await fetch("/api" + path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        "X-VMerger-Request": "1",
        ...options.headers,
      },
    });
  } catch {
    throw new ApiError(
      0,
      "Connection lost. Check that the VMerger launcher is running.",
    );
  }
  return readResponse<T>(response);
}

export function durationLabel(seconds: number) {
  seconds = Math.round(seconds);
  return [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    Math.round(seconds) % 60,
  ]
    .slice(seconds >= 3600 ? 0 : 1)
    .map((x, i) => String(x).padStart(i ? 2 : 1, "0"))
    .join(":");
}
