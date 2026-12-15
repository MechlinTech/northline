"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { User } from "../../types";
import {
  getCurrentUser,
  getAccessToken,
  isAuthError,
  login as loginApi,
  logout as logoutApi,
  register as registerApi,
} from "./index";

export interface AuthContextValue {
  user: User | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  // Guards against duplicate initial auth checks (e.g. React StrictMode double-invoking effects).
  const restoredRef = useRef(false);

  useEffect(() => {
    if (restoredRef.current) return;
    restoredRef.current = true;

    async function restore() {
      try {
        if (!getAccessToken()) return;
        setUser(await getCurrentUser());
      } catch (error) {
        if (isAuthError(error)) {
          // Token is invalid/expired: clear it and end the session.
          logoutApi().catch(() => undefined);
          setUser(null);
        }
        // Other errors (network, 5xx): keep the token, stay signed out of context but stop loading.
      } finally {
        setIsLoading(false);
      }
    }

    void restore();
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    await loginApi({ email, password });
    setUser(await getCurrentUser());
  }, []);

  const register = useCallback(async (name: string, email: string, password: string) => {
    await registerApi({ name, email, password });
    setUser(await getCurrentUser());
  }, []);

  const logout = useCallback(async () => {
    await logoutApi();
    setUser(null);
  }, []);

  return (
    <AuthContext
      value={{
        user,
        isLoading,
        isAuthenticated: user !== null,
        login,
        register,
        logout,
      }}
    >
      {children}
    </AuthContext>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
