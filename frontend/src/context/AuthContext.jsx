import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from 'react';
import {
  clearCsrfToken,
  fetchCurrentSession,
  loginAccount,
  logoutAccount,
  registerAccount,
  setUnauthorizedHandler,
} from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [sessionNotice, setSessionNotice] = useState('');

  const handleUnauthorized = useCallback(() => {
    clearCsrfToken();
    setUser((prev) => {
      if (prev) {
        setSessionNotice('Your session expired or was signed out. Please sign in again.');
      }
      return null;
    });
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleUnauthorized);
    return () => setUnauthorizedHandler(null);
  }, [handleUnauthorized]);

  const refreshSession = useCallback(async () => {
    try {
      const res = await fetchCurrentSession();
      setUser(res?.user || null);
      return res?.user || null;
    } catch {
      clearCsrfToken();
      setUser(null);
      return null;
    }
  }, []);

  useEffect(() => {
    let active = true;
    refreshSession().finally(() => {
      if (active) setAuthLoading(false);
    });
    return () => {
      active = false;
    };
  }, [refreshSession]);

  const login = useCallback(async ({ email, password }) => {
    setSessionNotice('');
    const res = await loginAccount({ email, password });
    setUser(res.user);
    return res.user;
  }, []);

  const register = useCallback(async ({ name, email, password }) => {
    setSessionNotice('');
    const res = await registerAccount({ name, email, password });
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      await logoutAccount();
    } catch {
      clearCsrfToken();
    } finally {
      setUser(null);
    }
  }, []);

  const value = {
    user,
    authLoading,
    isAuthenticated: Boolean(user),
    isAdmin: user?.role === 'admin',
    isFaculty: user?.role === 'faculty',
    sessionNotice,
    clearSessionNotice: () => setSessionNotice(''),
    login,
    register,
    logout,
    refreshSession,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside an AuthProvider.');
  }
  return ctx;
}
