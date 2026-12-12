/**
 * WEB-002: resolution of the BFF proxy authentication requirement.
 *
 * Kept free of Next.js imports so the policy can be unit-tested directly.
 *
 * Security contract:
 *  - Authentication is REQUIRED by default. A deployment that omits the
 *    configuration can never forward unauthenticated requests upstream.
 *  - The only opt-out is an explicit `PROXY_REQUIRE_AUTH=false` AND a
 *    non-production `NODE_ENV`. Production always requires auth regardless
 *    of configuration, so the relaxation cannot leak into a real deployment.
 */

export function shouldRequireAuth(
  configured: string | undefined,
  nodeEnv: string | undefined
): boolean {
  const isProduction = (nodeEnv ?? "development").trim().toLowerCase() === "production";
  if (isProduction) return true;

  // Unset, empty or any value other than an explicit "false" keeps auth on.
  return (configured ?? "true").trim().toLowerCase() !== "false";
}
