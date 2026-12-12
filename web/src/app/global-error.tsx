"use client";

/**
 * WEB-013: last-resort boundary for failures in the root layout, where the
 * normal authenticated shell (and its styles) may not be available. Inline
 * styles keep the fallback readable without depending on the stylesheet.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body style={{ margin: 0, background: "#060912", color: "#fff", fontFamily: "sans-serif" }}>
        <main style={{ maxWidth: 480, margin: "15vh auto", padding: 24, textAlign: "center" }}>
          <h1 style={{ fontSize: 20 }}>StockerPro hit an unexpected error</h1>
          <p style={{ color: "#b9bfd0", fontSize: 14 }}>
            Reloading usually clears a transient failure.
          </p>
          {error.digest ? (
            <p style={{ color: "#6b7186", fontSize: 12, fontFamily: "monospace" }}>
              Ref: {error.digest}
            </p>
          ) : null}
          <button
            type="button"
            onClick={reset}
            style={{
              marginTop: 24,
              padding: "10px 18px",
              border: 0,
              borderRadius: 8,
              background: "#6366f1",
              color: "#fff",
              fontWeight: 700,
              cursor: "pointer",
            }}
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
