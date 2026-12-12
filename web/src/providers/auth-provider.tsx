'use client';

import React, {
  useCallback,
  useEffect,
  useRef,
  useState,
  ReactNode,
} from 'react';
import { Session } from '@supabase/supabase-js';

import { createClient } from '@/lib/supabase';
import {
  registerUnauthorizedHandler,
} from '@/features/auth/services/token-manager';
import { exchangeTokenForUser } from '@/features/auth/services/auth.service';
import { User } from '@/features/auth/types/auth.types';
import { perf } from '@/lib/performance';
import { errorMessage } from '@/lib/errors';
import {
  clearSessionCookie,
  persistSessionCookie,
} from '@/lib/session-cookie';
import { QueryCacheIdentityGuard } from '@/providers/query-cache-identity-guard';
import {
  AuthContext,
  type AuthStatus,
} from '@/providers/auth-context';

export { useAuth, useOptionalAuth } from '@/providers/auth-context';

const supabase = createClient();

interface SessionReadyDeferred {
  token: string;
  promise: Promise<boolean>;
  resolve: (ok: boolean) => void;
}

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [authState, setAuthState] = useState<{
    status: AuthStatus;
    user: User | null;
    session: Session | null;
    error: string | null;
    pendingEmail: string | null;
  }>({
    status: 'initializing',
    user: null,
    session: null,
    error: null,
    pendingEmail: null,
  });

  // Dedupe the backend users/sync POST: fire once per session, not on every
  // TOKEN_REFRESHED / USER_UPDATED event. Keyed by session access token.
  const syncedSessionRef = useRef<string | null>(null);

  // WEB-005: a deferred that resolves when the current session's cookie has
  // been persisted (true) or failed (false). Lets the login UI await the BFF
  // cookie before it navigates.
  const sessionReadyRef = useRef<SessionReadyDeferred | null>(null);

  const waitForSessionReady = useCallback(
    async (accessToken: string, timeoutMs = 10_000): Promise<boolean> => {
      const deferred = sessionReadyRef.current;
      if (!deferred || deferred.token !== accessToken) return false;

      let timer: ReturnType<typeof setTimeout> | undefined;
      const timeout = new Promise<boolean>((resolve) => {
        timer = setTimeout(() => resolve(false), timeoutMs);
      });
      try {
        return await Promise.race([deferred.promise, timeout]);
      } finally {
        if (timer) clearTimeout(timer);
      }
    },
    []
  );

  // --- Actions ---

  const signUpWithEmail = async (email: string, password: string, firstName: string, lastName: string) => {
    try {
      const { data, error } = await supabase.auth.signUp({
        email,
        password,
        options: {
          data: { first_name: firstName, last_name: lastName },
        },
      });

      if (error) throw error;

      if (!data.session) {
        setAuthState((prev) => ({
          ...prev,
          status: 'pending_verification',
          session: null,
          user: null,
          pendingEmail: email,
          error: null,
        }));
        return;
      }

      const appUser = await exchangeTokenForUser({
        email: data.user?.email ?? email,
        firstName,
        lastName,
      });

      setAuthState((prev) => ({
        ...prev,
        status: 'authenticated',
        user: appUser,
        session: data.session,
        pendingEmail: null,
        error: null,
      }));
    } catch (error: unknown) {
      console.error('[AuthProvider] Sign-up error:', error);
      setAuthState((prev) => ({
        ...prev,
        status: 'error',
        error: errorMessage(error, 'Failed to sign up'),
      }));
      throw error;
    }
  };

  const signInWithOAuth = async (provider: 'google' | 'apple') => {
    const { error } = await supabase.auth.signInWithOAuth({
      provider,
      options: {
        redirectTo: `${window.location.origin}/auth/callback`,
      },
    });

    if (error) {
      console.error('[AuthProvider] OAuth sign-in error:', error);
      setAuthState((prev) => ({
        ...prev,
        status: 'error',
        error: error?.message || `Failed to sign in with ${provider}`,
      }));
      throw error;
    }
  };

  const signOut = async () => {
    try {
      await supabase.auth.signOut();
      await clearSessionCookie();

      setAuthState((prev) => ({
        ...prev,
        status: 'unauthenticated',
        user: null,
        session: null,
        error: null,
      }));
    } catch (error: unknown) {
      console.error('[AuthProvider] Sign-out error:', error);
      setAuthState((prev) => ({
        ...prev,
        status: 'error',
        error: errorMessage(error, 'Failed to sign out'),
      }));
      throw error;
    }
  };

  const syncWithBackend = async () => {
    try {
      if (authState.session) {
        const meta = authState.session.user.user_metadata;
        const appUser = await exchangeTokenForUser({
          email: authState.session.user.email ?? '',
          firstName: meta?.first_name ?? meta?.full_name ?? null,
          lastName: meta?.last_name ?? null,
          avatarUrl: meta?.avatar_url ?? meta?.picture ?? null,
        });
        setAuthState((prev) => ({ ...prev, user: appUser }));
      }
    } catch (error: unknown) {
      console.error('[AuthProvider] Sync error:', error);
      setAuthState((prev) => ({
        ...prev,
        error: 'Failed to sync with backend',
      }));
      throw error;
    }
  };

  // --- Lifecycles & global wiring ---

  useEffect(() => {
    const { data: { subscription } } = supabase.auth.onAuthStateChange(
      async (event, session) => {

        if (session) {
          // WEB-005: set up (or reuse) the deferred the login UI waits on
          // before navigating. Created synchronously before the first await.
          let ready = sessionReadyRef.current;
          if (!ready || ready.token !== session.access_token) {
            let resolveReady!: (ok: boolean) => void;
            const promise = new Promise<boolean>((resolve) => {
              resolveReady = resolve;
            });
            ready = { token: session.access_token, promise, resolve: resolveReady };
            sessionReadyRef.current = ready;
          }
          const sessionReady = ready;

          try {
            try { perf.mark?.('auth-token-received'); } catch { /* perf is optional */ }

            await persistSessionCookie(session.access_token);

            setAuthState((prev) => ({
              ...prev,
              status: 'authenticated',
              session,
              error: null,
            }));

            // Only signal readiness AFTER the cookie is actually in place.
            sessionReady.resolve(true);

            // Background-sync user profile once per session (INITIAL_SESSION /
            // SIGNED_IN only). TOKEN_REFRESHED / USER_UPDATED events reuse the
            // same session — skip them so users/sync is not per-navigation.
            const isNewSession =
              event === 'INITIAL_SESSION' || event === 'SIGNED_IN';
            const needsSync =
              isNewSession &&
              syncedSessionRef.current !== session.access_token;
            if (needsSync) {
              syncedSessionRef.current = session.access_token;

              // Failure must NOT revert login. The session cookie is already
              // set; the user is authenticated. Log and continue.
              const meta = session.user.user_metadata;
              exchangeTokenForUser({
                email: session.user.email ?? '',
                firstName: meta?.first_name ?? meta?.full_name ?? null,
                lastName: meta?.last_name ?? null,
                avatarUrl: meta?.avatar_url ?? meta?.picture ?? null,
              }).then((appUser) => {
                try {
                  perf.mark?.('auth-end');
                  perf.measure?.('User Authentication', 'login-start', 'auth-end');
                } catch { /* perf is optional */ }

                setAuthState((prev) => ({
                  ...prev,
                  status: 'authenticated',
                  user: appUser,
                  session,
                  error: null,
                }));
              }).catch((err) => {
                console.warn('[AuthProvider] Profile sync failed (non-fatal):', err);
              });
            }
          } catch (error) {
            console.error('[AuthProvider] Error during session handling:', error);
            // WEB-005: wake any waiting login UI with a failure so it does not
            // navigate with a missing session cookie.
            sessionReady.resolve(false);
            await clearSessionCookie();

            setAuthState((prev) => ({
              ...prev,
              status: 'error',
              user: null,
              session: null,
              error: 'Authentication failed.',
            }));
          }
        } else {
          syncedSessionRef.current = null;
          sessionReadyRef.current = null;
          await clearSessionCookie();

          setAuthState((prev) => ({
            ...prev,
            status: 'unauthenticated',
            user: null,
            session: null,
            error: null,
          }));
        }
      }
    );

    return () => {
      try { perf.clear?.(); } catch { /* perf is optional */ }
      subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    registerUnauthorizedHandler(() => {
      signOut().catch(() => { /* swallow */ });
    });
  }, []);

  useEffect(() => {
    let intervalId: ReturnType<typeof setInterval> | undefined;

    if (authState.status === 'authenticated') {
      intervalId = setInterval(async () => {
        const { data: { session } } = await supabase.auth.getSession();
        if (session) {
          try {
            await persistSessionCookie(session.access_token);
          } catch (err) {
            // Periodic refresh: keep the existing session; warn so a broken
            // cookie endpoint is visible (persistSessionCookie already logs).
            console.warn('[AuthProvider] Periodic session refresh failed:', err);
          }
        }
      }, 45 * 60 * 1000);
    }

    return () => {
      if (intervalId) clearInterval(intervalId);
    };
  }, [authState.status]);

  // WEB-012: a stable identity key available as soon as auth state resolves.
  // The Supabase user id changes on sign-in / account switch / sign-out, so the
  // query cache is fully cleared on every one of those transitions.
  const authIdentityKey =
    authState.session?.user?.id ?? authState.user?.auth_id ?? null;

  return (
    <AuthContext.Provider
      value={{
        ...authState,
        signUpWithEmail,
        signInWithOAuth,
        syncWithBackend,
        signOut,
        waitForSessionReady,
      }}
    >
      <QueryCacheIdentityGuard userId={authIdentityKey} />
      {children}
    </AuthContext.Provider>
  );
};


