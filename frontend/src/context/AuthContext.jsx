import React, { createContext, useContext, useState } from 'react';

const AuthContext = createContext(null);
// LOCAL_ADMIN: local mode (build-time flag VITE_LOCAL_ADMIN=true). Signs in
// automatically as an active Pro admin; the backend mirrors this with
// QUENTRA_LOCAL_ADMIN=1. There is no other sign-in method yet, so without the
// flag every visitor is anonymous and the terminal stays locked.
const LOCAL_ADMIN = import.meta.env.VITE_LOCAL_ADMIN === 'true';
const DEV_AUTH_BYPASS = LOCAL_ADMIN || (import.meta.env.DEV && import.meta.env.VITE_DEV_AUTH_BYPASS === 'true');

const createLocalUser = () => ({
  id: 'demo-trader-01',
  email: 'trader@quentra.io',
  full_name: 'Quant Trader',
  avatar_url: null,
  provider: 'demo',
  createdAt: new Date().toISOString(),
  ...(LOCAL_ADMIN ? { plan: 'pro', subscription_status: 'active', pro_expires_at: null, role: 'admin' } : {}),
});

export function AuthProvider({ children }) {
  const [user] = useState(() => (DEV_AUTH_BYPASS ? createLocalUser() : null));
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authRedirectTarget, setAuthRedirectTarget] = useState(null);

  const openAuthModal = (target = '/app') => {
    setAuthRedirectTarget(target);
    setIsAuthModalOpen(true);
  };

  const closeAuthModal = () => setIsAuthModalOpen(false);

  // Local mode has a single fixed user, so there is nothing to sign out of.
  const logout = async () => {};

  const value = {
    user,
    // No bearer-token session: API calls are authorised by the backend's local
    // admin mode (and wallet calls by the wallet cookie).
    session: null,
    isAuthenticated: Boolean(user),
    isLoading: false,
    isAuthModalOpen,
    authRedirectTarget,
    openAuthModal,
    closeAuthModal,
    logout,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
