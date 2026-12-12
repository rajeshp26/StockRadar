"use client";

import Link from "next/link";
import { useEffect } from "react";

interface AuthenticatedErrorProps {
  error: Error & { digest?: string };
  reset: () => void;
}

/**
 * WEB-013: route-group boundary for authenticated pages. The raw error message
 * is deliberately not rendered — it can contain upstream/SQL text — only the
 * opaque Next digest is shown for support correlation.
 */
export default function AuthenticatedError({ error, reset }: AuthenticatedErrorProps) {
  useEffect(() => {
    console.error("[authenticated-route-error]", error.digest ?? "no-digest");
  }, [error.digest]);

  return (
    <div className="flex min-h-[50vh] items-center justify-center px-4">
      <div className="glass-panel w-full max-w-lg p-8 text-center">
        <h2 className="text-xl font-bold text-white">This section could not be loaded</h2>
        <p className="mt-2 text-sm text-white/60">
          The page hit an unexpected error. Retry, or return to your portfolio.
        </p>
        {error.digest ? (
          <p className="mt-3 text-xs font-mono text-white/30">Ref: {error.digest}</p>
        ) : null}
        <div className="mt-6 flex items-center justify-center gap-3">
          <button
            type="button"
            onClick={reset}
            className="rounded-lg bg-indigo-500 px-4 py-2 text-sm font-bold text-white hover:bg-indigo-400"
          >
            Try again
          </button>
          <Link
            href="/portfolio"
            className="rounded-lg border border-white/10 px-4 py-2 text-sm font-bold text-white/70 hover:bg-white/5"
          >
            Back to portfolio
          </Link>
        </div>
      </div>
    </div>
  );
}
