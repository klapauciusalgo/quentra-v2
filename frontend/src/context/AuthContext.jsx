import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { walletMe, walletLogout, walletLogoutAll, signInWithWallet } from '../utils/walletApi';
import { getProvider, onWalletsChanged, providerFor, setPreferredWallet, shortAddress, startWalletDiscovery } from '../utils/wallet';

startWalletDiscovery();

const AuthContext = createContext(null);
// LOCAL_ADMIN: local development mode (build-time flag VITE_LOCAL_ADMIN=true).
// Skips the wallet sign-in and acts as an active Pro admin; the backend mirrors
// this with QUENTRA_LOCAL_ADMIN=1. Never enable it on a public deployment.
const LOCAL_ADMIN = import.meta.env.VITE_LOCAL_ADMIN === 'true';

const localAdmin = () => ({
  id: 'local-admin',
  address: null,
  email: 'admin@localhost',
  full_name: 'Local admin',
  avatar_url: null,
  provider: 'demo',
  plan: 'pro',
  subscription_status: 'active',
  role: 'admin',
});

/**
 * The signed-in wallet as the app's user. `plan` is 'regular' (default for
 * every wallet) or 'pro'. Display only: the server decides what each plan gets.
 */
export const walletUser = (address, plan = 'regular') => ({
  id: address,
  address,
  email: address,
  full_name: shortAddress(address),
  avatar_url: null,
  provider: 'wallet',
  plan: plan === 'pro' ? 'pro' : 'regular',
  subscription_status: 'active',
});

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => (LOCAL_ADMIN ? localAdmin() : null));
  const [isLoading, setIsLoading] = useState(!LOCAL_ADMIN);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authRedirectTarget, setAuthRedirectTarget] = useState(null);
  const addressRef = useRef(null);
  const watchRef = useRef(null);

  const applyAddress = useCallback((address, plan) => {
    addressRef.current = address || null;
    setUser(address ? walletUser(address, plan) : null);
  }, []);

  /** Re-read the server session (the httpOnly cookie is the source of truth). */
  const refreshSession = useCallback(async () => {
    if (LOCAL_ADMIN) return user;
    try {
      const me = await walletMe(false);
      applyAddress(me?.address, me?.plan);
      return me?.address ? { address: me.address, plan: me.plan || 'regular' } : null;
    } catch {
      applyAddress(null);
      return null;
    } finally {
      setIsLoading(false);
    }
  }, [applyAddress]); // eslint-disable-line react-hooks/exhaustive-deps

  const goToLanding = () => {
    if (typeof window !== 'undefined' && window.location.pathname.startsWith('/app')) {
      window.history.pushState({ viewMode: 'landing' }, '', '/');
      window.dispatchEvent(new PopStateEvent('popstate'));
    }
  };

  const logout = useCallback(async () => {
    if (LOCAL_ADMIN) return;
    try { await walletLogout(); } catch { /* the session is dropped locally either way */ }
    applyAddress(null);
    goToLanding();
  }, [applyAddress]);

  /** Sign this wallet out on every device and browser. */
  const logoutEverywhere = useCallback(async () => {
    if (LOCAL_ADMIN) return;
    try { await walletLogoutAll(); } catch { /* fall back to this browser only */ await walletLogout().catch(() => {}); }
    applyAddress(null);
    goToLanding();
  }, [applyAddress]);

  useEffect(() => {
    if (LOCAL_ADMIN) return undefined;
    refreshSession();

    // Security: if the wallet switches to another account, the terminal
    // session no longer matches the wallet in use, so sign out. Watch the
    // wallet the user picked (it may announce itself a moment after load).
    let watched = null;
    const onAccounts = (accounts) => {
      const signedIn = addressRef.current;
      if (!signedIn) return;
      const current = (accounts?.[0] || '').toLowerCase();
      // An empty list only means the wallet was locked; that is not a switch.
      if (current && current !== signedIn) logout();
    };
    const watch = () => {
      const provider = getProvider();
      if (provider === watched) return;
      watched?.removeListener?.('accountsChanged', onAccounts);
      watched = provider;
      provider?.on?.('accountsChanged', onAccounts);
    };
    watch();
    const stopDiscovery = onWalletsChanged(watch);
    watchRef.current = watch;
    // Another tab may have signed in or out.
    const onFocus = () => { refreshSession(); };
    window.addEventListener('focus', onFocus);
    return () => {
      watched?.removeListener?.('accountsChanged', onAccounts);
      stopDiscovery();
      watchRef.current = null;
      window.removeEventListener('focus', onFocus);
    };
  }, [refreshSession, logout]);

  /**
   * Connect the chosen wallet (an EIP-6963 rdns, or 'injected') and sign the
   * EIP-4361 sign-in message. The choice is remembered for later signatures.
   */
  const signIn = useCallback(async (walletId) => {
    const provider = walletId ? providerFor(walletId) : getProvider();
    if (!provider) throw new Error('This wallet is not available in this browser');
    const address = await signInWithWallet(provider);
    if (walletId) setPreferredWallet(walletId);
    watchRef.current?.();
    applyAddress(address);
    refreshSession(); // picks up the wallet's plan
    setIsAuthModalOpen(false);
    return address;
  }, [applyAddress, refreshSession]);

  const openAuthModal = useCallback((target = '/app') => {
    setAuthRedirectTarget(target);
    setIsAuthModalOpen(true);
  }, []);

  const closeAuthModal = useCallback(() => setIsAuthModalOpen(false), []);

  const [isUpgradeOpen, setIsUpgradeOpen] = useState(false);
  const openUpgrade = useCallback(() => setIsUpgradeOpen(true), []);
  const closeUpgrade = useCallback(() => setIsUpgradeOpen(false), []);

  const value = {
    user,
    // No bearer token: API calls carry the httpOnly wallet session cookie.
    session: null,
    isAuthenticated: Boolean(user),
    isLoading,
    isLocalAdmin: LOCAL_ADMIN,
    plan: user?.plan || null,
    isPro: user?.plan === 'pro',
    isUpgradeOpen,
    openUpgrade,
    closeUpgrade,
    isAuthModalOpen,
    authRedirectTarget,
    openAuthModal,
    closeAuthModal,
    signIn,
    refreshSession,
    logout,
    logoutEverywhere,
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
