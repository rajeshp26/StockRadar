// web/src/lib/api.ts
//
// SECURITY CHANGE FROM ORIGINAL:
//  - Added CSRF token injection for POST/PUT/PATCH/DELETE requests.
//    Reads __csrf cookie (set by server on login) and sends it as X-CSRF-Token header.
//    The proxy validates this header before forwarding mutating requests.
//
import axios, {
  AxiosError,
  AxiosRequestConfig,
  AxiosResponse,
  InternalAxiosRequestConfig,
} from "axios";
import { getUnauthorizedHandler } from "@/features/auth/services/token-manager";
import { errorCode, errorMessage } from "@/lib/errors";

type TaggedRequestConfig = InternalAxiosRequestConfig & {
  __requestStarted?: number;
};

// ── Base URL ──────────────────────────────────────────────────────────────────

const isProd = process.env.NODE_ENV === "production";

// The Next.js proxy is the default in every environment: it is the bridge that
// forwards the session cookie and applies the server-side auth checks. An
// explicit NEXT_PUBLIC_API_URL remains supported for deployments that route
// directly to the backend, but omitting it must never produce an invalid base
// URL in production.
const baseURL = process.env.NEXT_PUBLIC_API_URL || "/api/proxy";

// ── Axios instance ────────────────────────────────────────────────────────────

export const api = axios.create({
  baseURL,
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json",
    "X-Requested-With": "XMLHttpRequest",
  },
  timeout: 30_000,
  validateStatus: (status) => status >= 200 && status < 300,
  withCredentials: true,
});

// ── Utilities ─────────────────────────────────────────────────────────────────

const redactUrl = (url: string | undefined) =>
  (url || "").replace(/(token=)[^&]+/i, "$1<redacted>");

const method = (cfg?: AxiosRequestConfig) =>
  (cfg?.method || "get").toUpperCase();

function logRequest(cfg: InternalAxiosRequestConfig) {
  if (isProd) return cfg;
  const safeUrl = `${cfg.baseURL || ""}${redactUrl(cfg.url)}`;
  (cfg as TaggedRequestConfig).__requestStarted = performance.now();
  console.debug(`[API] → ${method(cfg)} ${safeUrl}`);
  return cfg;
}

function logResponse(resp: AxiosResponse) {
  if (isProd) return resp;
  const config = resp.config as TaggedRequestConfig;
  const safeUrl = `${config?.baseURL || ""}${redactUrl(config?.url)}`;
  const ms = config?.__requestStarted
    ? (performance.now() - config.__requestStarted).toFixed(1)
    : "?";
  console.debug(`[API] ← ${method(config)} ${safeUrl} ${resp.status} ${ms}ms`);
  return resp;
}

// ── CSRF helper ───────────────────────────────────────────────────────────────

/**
 * Read the CSRF token from the __csrf cookie.
 * This cookie is set by the server on login and is intentionally JS-readable
 * (httpOnly: false) so we can copy it into request headers.
 */
export function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null; // SSR guard
  const match = document.cookie
    .split("; ")
    .find((row) => row.startsWith("__csrf="));
  return match ? decodeURIComponent(match.split("=")[1]) : null;
}

// ── Request interceptors ──────────────────────────────────────────────────────

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

api.interceptors.request.use(
  (cfg) => {
    // Always enforce credentials (cookie inclusion)
    cfg.withCredentials = true;

    // Normalize accidental double-proxy paths
    if (typeof cfg.url === "string" && cfg.url.startsWith("/api/proxy/")) {
      cfg.url = cfg.url.replace(/^\/api\/proxy/, "");
    } else if (cfg.url === "/api/proxy") {
      cfg.url = "/";
    }

    // Inject CSRF token for state-changing requests
    if (MUTATING_METHODS.has(method(cfg))) {
      const csrfToken = getCsrfToken();
      if (csrfToken) {
        cfg.headers = cfg.headers ?? {};
        (cfg.headers as Record<string, string>)["X-CSRF-Token"] = csrfToken;
      } else if (isProd) {
        // In production, missing CSRF token on a mutating request is a problem.
        // Log it — the proxy will reject the request with 403 anyway.
        console.warn("[API] CSRF token missing for mutating request:", method(cfg), cfg.url);
      }
    }

    return logRequest(cfg);
  },
  (error) => Promise.reject(error)
);

// ── Response interceptors ─────────────────────────────────────────────────────

api.interceptors.response.use(
  (resp) => logResponse(resp),
  (error: AxiosError) => {
    const status = error.response?.status;
    const cfg = error.config as TaggedRequestConfig | undefined;
    const safeUrl = `${cfg?.baseURL || ""}${redactUrl(cfg?.url)}`;
    const ms = cfg?.__requestStarted
      ? (performance.now() - cfg.__requestStarted).toFixed(1)
      : "?";
    if (!isProd) {
      console.debug(`[API] ✗ ${method(cfg)} ${safeUrl} ${status ?? "ERR"} ${ms}ms`);
    }

    const normalized = new Error(errorMessage(error)) as Error & {
      status?: number;
      code?: string;
      raw?: AxiosError;
    };
    normalized.status = status;
    normalized.code = errorCode(error);
    normalized.raw = error;

    // WEB-004: ONLY a 401 means the session is gone. A 403 is a local
    // authorization/CSRF rejection — signing out here would log users out on
    // ordinary denials and can drive a redirect/retry loop.
    if (status === 401) {
      console.warn("[API] Unauthorized – triggering sign-out");
      try {
        getUnauthorizedHandler()?.();
      } catch {
        /* no-op */
      }
    } else if (status === 403) {
      console.warn("[API] Forbidden – preserving session", safeUrl);
    }

    return Promise.reject(normalized);
  }
);

export default api;