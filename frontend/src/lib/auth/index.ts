import { apiRequest, ApiError } from "../api/client";
import type { User } from "../../types";
import { clearAccessToken, saveAccessToken } from "./token";

export { getAccessToken, saveAccessToken, clearAccessToken } from "./token";

export interface RegisterPayload {
  name: string;
  email: string;
  password: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

/** true when an ApiError represents a 401 (invalid/expired/missing token). No redirects here — callers decide. */
export function isAuthError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

export async function register(payload: RegisterPayload): Promise<void> {
  const { access_token } = await apiRequest<{ access_token: string }>(
    "/api/v1/auth/register",
    { method: "POST", body: payload },
  );
  saveAccessToken(access_token);
}

export async function login(payload: LoginPayload): Promise<void> {
  const { access_token } = await apiRequest<{ access_token: string }>(
    "/api/v1/auth/login",
    { method: "POST", body: payload },
  );
  saveAccessToken(access_token);
}

export async function getCurrentUser(): Promise<User> {
  const { user } = await apiRequest<{ user: User }>("/api/v1/auth/me", { method: "GET" });
  return user;
}

export async function logout(): Promise<void> {
  // Stateless JWT backend: clearing the token is the only invalidation the client can do.
  clearAccessToken();
}
