// web/src/middleware.ts
/**
 * Next.js Edge Middleware — Security Headers
 *
 * Runs on every request before it reaches a route handler or page.
 *
 * Responsibilities:
 *  1. Content-Security-Policy (CSP) — per-request nonce for Next.js inline scripts
 *  2. Security headers — clickjacking, MIME sniffing, referrer, permissions
 *  3. HSTS — forces HTTPS in production
 *
 * WEB-011: in production a fresh nonce is generated for every document request,
 * published in the response CSP, and forwarded to the renderer through both
 * `x-nonce` and the request `Content-Security-Policy` header so Next.js can tag
 * its framework scripts. Pages must be dynamically rendered for the nonce to
 * be fresh (see the root layout's `await headers()`).
 *
 * ROLLOUT STRATEGY:
 *  Set NEXT_PUBLIC_CSP_REPORT_ONLY=true in .env.local first.
 *  Monitor browser console and fix all CSP violations.
 *  Then set NEXT_PUBLIC_CSP_REPORT_ONLY=false to enforce.
 */

import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// ── Nonce generation ──────────────────────────────────────────────────────────

/** Web Crypto works in both the Edge middleware runtime and Node.js tests. */
function createNonce(): string {
  const bytes = new Uint8Array(18);
  crypto.getRandomValues(bytes);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

// ── CSP builder ───────────────────────────────────────────────────────────────

function buildCsp(isDev: boolean, nonce: string | null): string {
  if (isDev) {
    // Permissive in development — Next.js HMR and React DevTools need unsafe-inline/eval.
    return [
      "default-src 'self'",
      "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data: blob: https://images.unsplash.com",
      "font-src 'self' data:",
      "connect-src 'self'" +
      " http://localhost:*" +
      " ws://localhost:*" +
      " wss://localhost:*" +
      " http://localhost:54321" +
      " https://viqdqgxcumcdhqxooplw.supabase.co" +
      " https://*.googleapis.com",
      "worker-src 'self' blob:",
      "frame-ancestors 'none'",
    ].join("; ");
  }

  // Production — strict script execution. `strict-dynamic` lets nonce-bearing
  // framework scripts load their own bundles without allowlisting every host.
  const scriptSrc = nonce
    ? `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'`
    : "script-src 'self'";

  return [
    "default-src 'self'",
    scriptSrc,
    // nonce is deliberately NOT added to style-src: CSP3 ignores 'unsafe-inline'
    // when a nonce is present, which would break runtime-injected UI styles.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https://images.unsplash.com",
    "font-src 'self' data:",
    "connect-src 'self'" +
    " http://localhost:54321" +
    " https://viqdqgxcumcdhqxooplw.supabase.co" +
    " https://*.googleapis.com",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "upgrade-insecure-requests",
  ].join("; ");
}

// ── Middleware ────────────────────────────────────────────────────────────────

export function middleware(request: NextRequest) {
  const isDev = process.env.NODE_ENV !== "production";
  const nonce = isDev ? null : createNonce();
  const csp = buildCsp(isDev, nonce);

  // Next.js reads these request headers while rendering and attaches the nonce
  // to framework scripts and inline bootstrap code.
  const requestHeaders = new Headers(request.headers);
  if (nonce) {
    requestHeaders.set("x-nonce", nonce);
    requestHeaders.set("Content-Security-Policy", csp);
  }

  const response = NextResponse.next({ request: { headers: requestHeaders } });

  // Start with report-only mode to catch violations before enforcing.
  // Switch to "Content-Security-Policy" when all violations are resolved.
  const cspHeaderName =
    process.env.NEXT_PUBLIC_CSP_REPORT_ONLY === "true"
      ? "Content-Security-Policy-Report-Only"
      : "Content-Security-Policy";

  response.headers.set(cspHeaderName, csp);

  // A cached nonce would block every later render. Documents that carry a
  // nonce must never be stored by an intermediate cache.
  if (nonce && request.headers.get("accept")?.includes("text/html")) {
    response.headers.set("Cache-Control", "private, no-store");
  }

  // Prevent clickjacking (belt + suspenders alongside CSP frame-ancestors)
  response.headers.set("X-Frame-Options", "DENY");

  // Prevent MIME type sniffing
  response.headers.set("X-Content-Type-Options", "nosniff");

  // Don't leak full URL to third parties in the Referer header
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");

  // Deny browser APIs StockerPro has no reason to use
  response.headers.set(
    "Permissions-Policy",
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), bluetooth=()"
  );

  // HSTS: only set in production — setting this in dev permanently redirects localhost to HTTPS
  if (!isDev) {
    response.headers.set(
      "Strict-Transport-Security",
      "max-age=63072000; includeSubDomains; preload"
    );
  }

  // NOTE: X-XSS-Protection is intentionally absent.
  //       It is deprecated, ignored by modern browsers, and can introduce
  //       vulnerabilities in older IE. CSP handles XSS protection instead.

  return response;
}

export const config = {
  matcher: [
    // Apply to all routes except Next.js internals and static files
    "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|woff|woff2)$).*)",
  ],
};
