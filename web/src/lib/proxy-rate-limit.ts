import type { NextRequest } from "next/server";

import {
  checkRateLimit,
  getTierForRequest,
  RATE_LIMIT_TIERS,
  type RateLimitTier,
} from "./rate-limit";

/**
 * WEB-021: bucketing helper for the proxy's existing rate limiter.
 *
 * Authenticated requests are bucketed by a non-reversible fingerprint of the
 * session token, so callers cannot reset their window by rotating a spoofed
 * forwarded-for header. Unauthenticated requests (only possible where auth is
 * explicitly disabled) fall back to the first forwarded-for hop; deployments
 * must strip/overwrite that header at the edge for this fallback to be sound.
 */
function fingerprint(value: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

export function rateLimitIdentifier(request: NextRequest, bearer: string | null): string {
  if (bearer) return `user:${fingerprint(bearer)}`;
  const forwarded = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  return `ip:${forwarded || "unknown"}`;
}

export interface RateLimitDecision {
  allowed: boolean;
  tier: RateLimitTier;
  retryAfterSeconds: number;
}

export async function enforceProxyRateLimit(
  request: NextRequest,
  method: string,
  path: string,
  bearer: string | null,
): Promise<RateLimitDecision> {
  const tier = getTierForRequest(method, path);
  const allowed = await checkRateLimit(rateLimitIdentifier(request, bearer), tier);
  return {
    allowed,
    tier,
    retryAfterSeconds: Math.ceil(RATE_LIMIT_TIERS[tier].windowMs / 1000),
  };
}
