/**
 * Typed error boundaries for API and auth paths.
 *
 * Callers should narrow `unknown` errors through these helpers instead of
 * casting to `any`; the cast is the point where type safety was being lost.
 */

export interface ApiErrorLike {
  message?: unknown;
  code?: unknown;
  status?: unknown;
  response?: {
    status?: unknown;
    data?: {
      detail?: unknown;
      message?: unknown;
    } | null;
  } | null;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null
    ? (value as Record<string, unknown>)
    : null;
}

export function asApiError(value: unknown): ApiErrorLike | null {
  return asRecord(value) as ApiErrorLike | null;
}

function asText(value: unknown): string | null {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return null;
}

/** Read a human-readable message from an unknown thrown value. */
export function errorMessage(value: unknown, fallback = "Request failed"): string {
  const error = asApiError(value);
  const data = error?.response?.data;
  return (
    asText(data?.detail) ??
    asText(data?.message) ??
    asText(error?.message) ??
    fallback
  );
}

/** Read an HTTP status from an axios-style or plain error object. */
export function errorStatus(value: unknown): number | undefined {
  const error = asApiError(value);
  const responseStatus = asText(error?.response?.status);
  if (responseStatus !== null) {
    const parsed = Number(responseStatus);
    if (Number.isFinite(parsed)) return parsed;
  }
  const directStatus = asText(error?.status);
  if (directStatus !== null) {
    const parsed = Number(directStatus);
    if (Number.isFinite(parsed)) return parsed;
  }
  return undefined;
}

/** Read an error code without assuming the thrown value is an object. */
export function errorCode(value: unknown): string | undefined {
  const code = asApiError(value)?.code;
  return typeof code === "string" ? code : undefined;
}
