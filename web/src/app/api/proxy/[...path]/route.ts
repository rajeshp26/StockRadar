// src/app/api/proxy/[...path]/route.ts
import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { validateRequestCsrf } from "@/lib/csrf";
import { shouldRequireAuth } from "@/lib/proxy-auth-config";
import {
  isAllowedProxyPreflightOrigin,
  parseAllowedProxyOrigins,
} from "@/lib/proxy-cors";
import { enforceProxyRateLimit } from "@/lib/proxy-rate-limit";

/**
 * SECURE BRIDGE (Proxy) — Cookie-only authentication
 *
 * Design:
 *  All authentication flows through a single httpOnly __session cookie.
 *  The proxy reads the cookie and injects an `Authorization: Bearer <session>`
 *  header for the backend — unifying auth across axios, fetch, and EventSource.
 *
 *  No `Authorization` headers from the client are accepted — only the cookie
 *  is trusted. This eliminates the dual-path (ID token + session cookie) and
 *  ensures EventSource (which cannot set custom headers) is treated identically.
 *
 * CSRF strategy:
 *  - HMAC double-submit cookie enforced server-side by validateRequestCsrf on
 *    every mutating request (WEB-003). The __csrf cookie is JS-readable by
 *    design and copied into the X-CSRF-Token header by every mutating client.
 *  - X-Requested-With: XMLHttpRequest also required on mutating requests
 *    (defense-in-depth). The axios instance sends both headers by default;
 *    EventSource (GET-only) is exempt.
 *
 * Config (env):
 *  - BACKEND_ORIGIN               (default: "http://127.0.0.1:8001")
 *  - PROXY_IDTOKEN_COOKIE         (default: "__session")
 *  - PROXY_REQUIRE_AUTH           (default: "true") → opt out with "false"
 *                                 only outside production (WEB-002)
 *  - PROXY_MAX_BODY_BYTES         (default: 1048576) body-size cap (WEB-008)
 *  - PROXY_DEBUG_LOGS             (default: "false", dev-only) debug logging
 */

// Runtime hints for stable streaming behavior in Next.js
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const BACKEND_ORIGIN = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:8001";
const PROXY_IDTOKEN_COOKIE = process.env.PROXY_IDTOKEN_COOKIE ?? "__session";

// WEB-002: secure by default. Opting out requires an explicit "false" and is
// ignored in production, so an omitted var can never expose the backend.
const REQUIRE_AUTH = shouldRequireAuth(
  process.env.PROXY_REQUIRE_AUTH,
  process.env.NODE_ENV
);

// WEB-008: bound buffered request bodies and keep debug logging opt-in.
const PROXY_MAX_BODY_BYTES = (() => {
  const parsed = Number.parseInt(process.env.PROXY_MAX_BODY_BYTES ?? "", 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1_048_576;
})();
const PROXY_DEBUG_LOGS =
  (process.env.PROXY_DEBUG_LOGS ?? "false").trim().toLowerCase() === "true" &&
  (process.env.NODE_ENV ?? "development").trim().toLowerCase() !== "production";

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function isSSERequest(req: NextRequest): boolean {
  return (req.headers.get("accept") ?? "").includes("text/event-stream");
}

function isMutating(method: string): boolean {
  return MUTATING_METHODS.has(method.toUpperCase());
}

function normalizeBearer(tokenOrHeader: string | null | undefined): string | null {
  if (!tokenOrHeader) return null;
  const raw = tokenOrHeader.trim();
  if (!raw) return null;
  if (/^bearer\s+/i.test(raw)) return raw;
  return `Bearer ${raw}`;
}

async function extractToken(): Promise<string | null> {
  try {
    const jar = await cookies();
    // Primary cookie
    const c = jar.get(PROXY_IDTOKEN_COOKIE)?.value;
    if (c) return normalizeBearer(c);

    // Optional fallbacks for other ecosystems
    const fallbacks = ["sb-access-token"];
    for (const name of fallbacks) {
      const v = jar.get(name)?.value;
      if (v) return normalizeBearer(v);
    }
  } catch {
    // no-op
  }
  return null;
}

/**
 * Build upstream URL. Strip any accidental `token` query param on ALL routes
 * so secrets never hit backend logs/storage even if a client misuses the API.
 */
function resolveTargetUrl(req: NextRequest, pathParts: string[]) {
  const url = new URL(req.url);

  // Hard strip any token param for safety on ALL routes
  if (url.searchParams.has("token")) {
    url.searchParams.delete("token");
  }

  const upstream = new URL(BACKEND_ORIGIN);
  upstream.pathname = `/${pathParts.join("/")}`;
  upstream.search = url.search;
  return upstream.toString();
}

/** Build a stable set of headers for the upstream request. */
function buildUpstreamHeaders(
  req: NextRequest,
  bearer: string | null,
  isSSE: boolean,
  hasBody: boolean
): Headers {
  const headers = new Headers();

  // Accept
  const accept = req.headers.get("accept");
  headers.set("Accept", accept ?? (isSSE ? "text/event-stream" : "application/json, text/plain, */*"));

  // Content-Type only when body exists
  const contentType = req.headers.get("content-type");
  if (hasBody && contentType) {
    headers.set("Content-Type", contentType);
  }

  // Identity Injection (authoritative)
  if (bearer) headers.set("Authorization", bearer);

  // Useful proxy headers
  const ip = req.headers.get("x-forwarded-for") ?? "";
  if (ip) headers.set("X-Forwarded-For", ip);
  headers.set("X-Forwarded-Proto", req.nextUrl.protocol.replace(":", ""));
  headers.set("X-Forwarded-Host", req.headers.get("host") ?? "localhost");

  return headers;
}

/** Attach standard security headers to every proxy response. */
function attachSecurityHeaders(headers: Headers): void {
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("X-Frame-Options", "DENY");
  headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
}

async function proxy(request: NextRequest, method: string, pathParts: string[]) {
  const path = pathParts.join("/");
  const sse = isSSERequest(request);

  // CSRF (WEB-003): enforce the documented HMAC double-submit validator on
  // every mutating request. Existing X-Requested-With check stays as
  // defence-in-depth; EventSource and fetch GETs are unaffected.
  if (isMutating(method)) {
    if (!request.headers.get("X-Requested-With")) {
      console.warn(`[PROXY] Missing X-Requested-With header on ${method} /${path}`);
      return NextResponse.json(
        { detail: "CSRF protection: missing X-Requested-With header" },
        { status: 403 }
      );
    }

    let csrfOk = false;
    try {
      csrfOk = validateRequestCsrf(request);
    } catch (e) {
      // Fail closed: a secret/config error must never bypass CSRF.
      console.error("[PROXY] CSRF validation error", e);
    }
    if (!csrfOk) {
      console.warn(`[PROXY] CSRF validation failed on ${method} /${path}`);
      return NextResponse.json(
        { detail: "CSRF protection: invalid or missing token" },
        { status: 403 }
      );
    }
  }

  // Token resolution — cookie only (no client-supplied Authorization header)
  const bearer = await extractToken();

  const targetUrl = resolveTargetUrl(request, pathParts);

  // Minimal, privacy-safe logs (DO NOT log tokens or full URLs with query)
  const authPresent = !!bearer;
  console.log(`[PROXY] ${method} /${path} | auth=${authPresent ? "present" : "absent"} sse=${sse}`);

  // WEB-008: debug logging is opt-in and never enabled in production.
  if (PROXY_DEBUG_LOGS) {
    console.log(`[PROXY-DEBUG] ${method} /${path} | headers:`, {
      authorization: request.headers.get("authorization") ? "present" : "absent",
      cookie: request.headers.get("cookie") ? "present" : "absent",
      xRequestedWith: request.headers.get("x-requested-with") ? "present" : "absent",
    });
  }

  // In secure deployments, block unauthenticated requests universally (SSE included).
  if (REQUIRE_AUTH && !bearer) {
    return NextResponse.json(
      { detail: "Unauthorized: missing session cookie at proxy." },
      { status: 401 }
    );
  }

  // WEB-021: apply the already-implemented limiter before any body read or
  // upstream call. A limiter failure is fail-closed: returning 503 is honest
  // and prevents turning a security control into a silent bypass.
  let rateDecision;
  try {
    rateDecision = await enforceProxyRateLimit(request, method, path, bearer);
  } catch (error) {
    console.error("[PROXY] rate limiter unavailable", error instanceof Error ? error.name : "unknown");
    return NextResponse.json(
      { detail: "Rate limiter temporarily unavailable" },
      { status: 503 }
    );
  }
  if (!rateDecision.allowed) {
    const limited = NextResponse.json(
      { detail: "Too many requests" },
      { status: 429 }
    );
    limited.headers.set("Retry-After", String(rateDecision.retryAfterSeconds));
    attachSecurityHeaders(limited.headers);
    return limited;
  }

  const hasBody = !["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase());
  const upstreamHeaders = buildUpstreamHeaders(request, bearer, sse, hasBody);

  // Buffer the body to avoid Node.js ReadableStream / duplex issues with fetch,
  // but cap it both by declared length and by actual bytes read (WEB-008).
  let bodyBuffer: ArrayBuffer | undefined;
  if (hasBody) {
    const declaredLength = Number(request.headers.get("content-length"));
    if (Number.isFinite(declaredLength) && declaredLength > PROXY_MAX_BODY_BYTES) {
      console.warn(`[PROXY] Rejected oversized body (declared ${declaredLength} bytes) on ${method} /${path}`);
      return NextResponse.json(
        { detail: `Request body too large (max ${PROXY_MAX_BODY_BYTES} bytes)` },
        { status: 413 }
      );
    }
    try {
      bodyBuffer = await request.arrayBuffer();
      if (bodyBuffer.byteLength > PROXY_MAX_BODY_BYTES) {
        console.warn(`[PROXY] Rejected oversized body (${bodyBuffer.byteLength} bytes) on ${method} /${path}`);
        return NextResponse.json(
          { detail: `Request body too large (max ${PROXY_MAX_BODY_BYTES} bytes)` },
          { status: 413 }
        );
      }
    } catch (e) {
      console.error("[PROXY] Failed to read request body", e);
      return NextResponse.json(
        { detail: "Could not read request body" },
        { status: 400 }
      );
    }
  }

  const upstreamInit: RequestInit = {
    method,
    headers: upstreamHeaders,
    body: hasBody ? bodyBuffer : undefined,
    cache: "no-store",
  };

  let upstream: Response;
  try {
    upstream = await fetch(targetUrl, upstreamInit);
  } catch (e: any) {
    // WEB-008: log the detail server-side; never echo upstream/transport error
    // strings back to the client (may reveal internal hosts or paths).
    console.error("[PROXY] Upstream fetch failed:", e?.message ?? e);
    return NextResponse.json(
      { detail: "Bridge encountered an upstream error" },
      { status: 502 }
    );
  }

  const contentType = upstream.headers.get("content-type") ?? "";
  if (contentType.includes("text/event-stream")) {
    const sseHeaders = new Headers();
    sseHeaders.set("Content-Type", "text/event-stream");
    sseHeaders.set("Cache-Control", "no-cache");
    sseHeaders.set("Connection", "keep-alive");
    sseHeaders.set("X-Accel-Buffering", "no");
    attachSecurityHeaders(sseHeaders);

    return new NextResponse(upstream.body, {
      status: upstream.status,
      headers: sseHeaders,
    });
  }

  const passthroughHeaders = new Headers();
  if (contentType) passthroughHeaders.set("Content-Type", contentType);

  // Forward the upstream cache policy on reads only — the server-side fetch
  // above stays no-store; this only lets the declared policy reach the client.
  if (!isMutating(method)) {
    const upstreamCacheControl = upstream.headers.get("cache-control");
    if (upstreamCacheControl) passthroughHeaders.set("Cache-Control", upstreamCacheControl);
  }

  attachSecurityHeaders(passthroughHeaders);

  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: passthroughHeaders,
  });
}

/* ----------------------------- Route handlers ----------------------------- */

export async function GET(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
) {
  const params = await ctx.params;
  return proxy(request, "GET", params.path);
}

export async function POST(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
) {
  const params = await ctx.params;
  return proxy(request, "POST", params.path);
}

export async function PUT(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
) {
  const params = await ctx.params;
  return proxy(request, "PUT", params.path);
}

export async function PATCH(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
) {
  const params = await ctx.params;
  return proxy(request, "PATCH", params.path);
}

export async function DELETE(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
) {
  const params = await ctx.params;
  return proxy(request, "DELETE", params.path);
}

/**
 * Optional: handle CORS preflight if you ever call this cross-origin.
 * For same-origin (recommended), this never triggers and no CORS headers are
 * needed. WEB-007: never emit `Access-Control-Allow-Origin: *` — the proxy
 * accepts an Authorization header, so a wildcard preflight would invite
 * cross-origin callers to attempt credentialed requests. Only exact origins
 * listed in PROXY_ALLOWED_ORIGINS are reflected.
 */
export async function OPTIONS(request: Request) {
  const h = new Headers();
  const allowed = parseAllowedProxyOrigins(process.env.PROXY_ALLOWED_ORIGINS);
  const origin = request.headers.get("origin");
  if (isAllowedProxyPreflightOrigin(origin, allowed)) {
    h.set("Access-Control-Allow-Origin", origin);
    h.set("Vary", "Origin");
    h.set("Access-Control-Allow-Methods", "GET,POST,PUT,PATCH,DELETE,OPTIONS");
    h.set("Access-Control-Allow-Headers", "Authorization,Content-Type,Accept,X-Requested-With");
    h.set("Access-Control-Max-Age", "86400");
  }
  return new NextResponse(null, { status: 204, headers: h });
}
