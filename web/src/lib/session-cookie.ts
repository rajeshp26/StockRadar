/**
 * Server-session cookie helpers (WEB-005).
 *
 * Extracted from the auth provider so the failure semantics are explicit and
 * testable: persisting the cookie MUST fail loudly, because a caller must never
 * treat a user as authenticated until the BFF proxy actually holds the cookie.
 */

export const SESSION_PERSIST_ERROR =
  "Failed to establish a secure session. Please try again.";

const SESSION_ENDPOINT = "/api/auth/session";

export async function persistSessionCookie(accessToken: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(SESSION_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ accessToken }),
    });
  } catch (err) {
    console.warn("[session-cookie] Failed to persist session cookie:", err);
    throw new Error(SESSION_PERSIST_ERROR);
  }

  // WEB-005: a non-2xx response (e.g. token verification failure) must not be
  // silently treated as success.
  if (!response.ok) {
    console.warn("[session-cookie] Session cookie rejected by server:", response.status);
    throw new Error(SESSION_PERSIST_ERROR);
  }
}

export async function clearSessionCookie(): Promise<void> {
  try {
    await fetch(SESSION_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ action: "clear" }),
    });
  } catch (err) {
    console.warn("[session-cookie] Failed to clear session cookie:", err);
  }
}
