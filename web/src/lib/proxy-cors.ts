/**
 * WEB-007: exact-origin allowlist for the proxy's CORS preflight.
 *
 * The proxy forwards an Authorization header, so a wildcard preflight would
 * invite cross-origin callers to attempt credentialed requests. Same-origin
 * deployments configure nothing and receive no CORS headers at all.
 */
export function parseAllowedProxyOrigins(raw: string | undefined): string[] {
  return (raw ?? "")
    .split(",")
    .map((origin) => origin.trim())
    // A wildcard would defeat the purpose of the allowlist; fail closed if one
    // is configured instead of reflecting it back to any caller.
    .filter((origin) => origin.length > 0 && origin !== "*");
}

export function isAllowedProxyPreflightOrigin(
  origin: string | null,
  allowed: readonly string[],
): origin is string {
  if (!origin || origin === "*") return false;
  return allowed.includes(origin);
}
