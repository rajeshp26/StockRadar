'use client';

import { createContext, useContext } from 'react';
import type { Session } from '@supabase/supabase-js';
import type { User } from '@/features/auth/types/auth.types';

/**
 * Lightweight auth context split out of auth-provider so display-only hooks
 * (e.g. the dividend currency formatter) can read preferences without
 * initialising a Supabase browser client at module load.
 */

export type AuthStatus =
  | 'initializing'
  | 'authenticated'
  | 'unauthenticated'
  | 'pending_verification'
  | 'error';

export interface AuthStateShape {
  status: AuthStatus;
  user: User | null;
  session: Session | null;
  error: string | null;
  pendingEmail: string | null;
  signUpWithEmail: (
    email: string,
    password: string,
    firstName: string,
    lastName: string,
  ) => Promise<void>;
  signInWithOAuth: (provider: 'google' | 'apple') => Promise<void>;
  syncWithBackend: () => Promise<void>;
  signOut: () => Promise<void>;
  /**
   * WEB-005: resolves to true once the __session cookie for `accessToken` has
   * been persisted and auth state set to authenticated; false on failure or
   * timeout. Login flows await this before navigating.
   */
  waitForSessionReady: (accessToken: string, timeoutMs?: number) => Promise<boolean>;
}

export const AuthContext = createContext<AuthStateShape | undefined>(undefined);

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

/** For optional display preferences in components rendered without a provider. */
export const useOptionalAuth = () => useContext(AuthContext);
