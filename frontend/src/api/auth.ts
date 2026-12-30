import { apiGet, apiRequest } from "./client";
import type { AuthResponse, UserResponse } from "../types/api";

export async function registerUser(payload: {
  email: string;
  full_name: string;
  password: string;
}): Promise<AuthResponse> {
  const res = await apiRequest<AuthResponse>("/api/v1/auth/register", {
    method: "POST",
    body: payload,
    auth: false,
  });
  return res.data;
}

export async function loginUser(payload: {
  email: string;
  password: string;
}): Promise<AuthResponse> {
  const res = await apiRequest<AuthResponse>("/api/v1/auth/login", {
    method: "POST",
    body: payload,
    auth: false,
  });
  return res.data;
}

export async function refreshAuthSession(): Promise<AuthResponse> {
  const res = await apiRequest<AuthResponse>("/api/v1/auth/refresh", {
    method: "POST",
    auth: false,
    retryOn401: false,
  });
  return res.data;
}

export async function logoutUser(): Promise<void> {
  await apiRequest<void>("/api/v1/auth/logout", {
    method: "POST",
    auth: false,
    retryOn401: false,
  });
}

export async function fetchCurrentUser(): Promise<UserResponse> {
  const res = await apiGet<UserResponse>("/api/v1/auth/me");
  return res.data;
}
