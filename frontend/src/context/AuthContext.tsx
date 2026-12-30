import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { loginUser, logoutUser, refreshAuthSession, registerUser } from "../api/auth";
import { setAccessToken, setRefreshHandler } from "../api/client";
import type { UserResponse } from "../types/api";

interface AuthContextValue {
  user: UserResponse | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, fullName: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const attemptRefresh = useCallback(async (): Promise<string | null> => {
    try {
      const auth = await refreshAuthSession();
      setAccessToken(auth.access_token);
      setUser(auth.user);
      return auth.access_token;
    } catch {
      setAccessToken(null);
      setUser(null);
      return null;
    }
  }, []);

  useEffect(() => {
    setRefreshHandler(attemptRefresh);
    let mounted = true;
    void (async () => {
      await attemptRefresh();
      if (mounted) setLoading(false);
    })();
    return () => {
      mounted = false;
      setRefreshHandler(null);
    };
  }, [attemptRefresh]);

  const login = useCallback(async (email: string, password: string) => {
    const auth = await loginUser({ email, password });
    setAccessToken(auth.access_token);
    setUser(auth.user);
  }, []);

  const register = useCallback(async (email: string, fullName: string, password: string) => {
    const auth = await registerUser({ email, full_name: fullName, password });
    setAccessToken(auth.access_token);
    setUser(auth.user);
  }, []);

  const logout = useCallback(async () => {
    try {
      await logoutUser();
    } finally {
      setAccessToken(null);
      setUser(null);
    }
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
