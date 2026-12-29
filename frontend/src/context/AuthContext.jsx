import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  walletMe, walletLogout, walletLogoutAll, signInWithWallet, redeemLink as redeemLinkCode, fetchPush, savePushDevice,
  verifyEmailCode, removeEmail as removeEmailLink,
} from '../utils/walletApi';
import { marketPrefs } from '../components/markets/marketPrefsStore';
import { drawingsStore } from '../components/markets/drawingsStore';
import { codeFromHash, disablePush, syncPush } from '../utils/pwa';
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
export const walletUser = (address, plan = 'regular', scope = 'full') => ({
  id: address,
  address,
  email: address,
  full_name: shortAddress(address),
  avatar_url: null,
  provider: 'wallet',
  scope: scope === 'linked' ? 'linked' : 'full',
  plan: plan === 'pro' ? 'pro' : 'regular',
  subscription_status: 'active',
});

/**
 * The app's user from GET /me. Someone signed in by email has the wallet connected to that
 * email as `address`, or none yet; either way the session is view-only.
 */
export const sessionUser = (me) => {
  if (!me?.address && !me?.account_id) return null;
  const wallet = me.address ? walletUser(me.address, me.plan, me.scope) : null;
  if (me.scope !== 'email') return { ...wallet, linked_email: me.email || null };
  return {
    ...walletUser(me.address || me.account_id, me.plan),
    address: me.address || null,
    email: me.email,
    full_name: me.email,
    provider: 'email',
    scope: 'email',
  };
};

/** "/app#link=CODE" (scanned from the computer): read once and removed from the address bar. */
const takeLinkCode = () => {
  if (typeof window === 'undefined') return null;
  const code = codeFromHash(window.location.hash);
  if (code) window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search);
  return code;
};

/** A signed-out browser must stop showing this wallet's notifications. */
const stopPush = () => Promise.race([
  disablePush().catch(() => null), // the server drops the device together with the session
  new Promise((resolve) => setTimeout(resolve, 3000)),
]);

export function AuthProvider({ children }) {
  const [linkCode] = useState(takeLinkCode);
  const [user, setUser] = useState(() => (LOCAL_ADMIN ? localAdmin() : null));
  const [isLoading, setIsLoading] = useState(!LOCAL_ADMIN);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authRedirectTarget, setAuthRedirectTarget] = useState(null);
  const addressRef = useRef(null);
  const watchRef = useRef(null);

  const [emailSignIn, setEmailSignIn] = useState(false); // the server can send sign-in codes
  const applyUser = useCallback((next) => {
    // Watched for account switches in the wallet; an email session does not depend on one.
    addressRef.current = next?.provider === 'wallet' ? next.address : null;
    setUser(next);
  }, []);
  const applyAddress = useCallback((address, plan, scope) => applyUser(address ? walletUser(address, plan, scope) : null), [applyUser]);

  /** Re-read the server session (the httpOnly cookie is the source of truth). */
  const refreshSession = useCallback(async () => {
    if (LOCAL_ADMIN) return user;
    try {
      const me = await walletMe(false);
      const next = sessionUser(me);
      setEmailSignIn(Boolean(me?.email_sign_in));
      applyUser(next);
      return next ? { address: next.address, plan: next.plan } : null;
    } catch {
      applyAddress(null);
      return null;
    } finally {
      setIsLoading(false);
    }
  }, [applyAddress, applyUser]); // eslint-disable-line react-hooks/exhaustive-deps

  const goToLanding = () => {
    if (typeof window !== 'undefined' && window.location.pathname.startsWith('/app')) {
      window.history.pushState({ viewMode: 'landing' }, '', '/');
      window.dispatchEvent(new PopStateEvent('popstate'));
    }
  };

  const logout = useCallback(async () => {
    if (LOCAL_ADMIN) return;
    await stopPush();
    try { await walletLogout(); } catch { /* the session is dropped locally either way */ }
    applyAddress(null);
    goToLanding();
  }, [applyAddress]);

  /** Sign this wallet out on every device and browser. */
  const logoutEverywhere = useCallback(async () => {
    if (LOCAL_ADMIN) return;
    await stopPush();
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
   * `linkEmail`: also connect the email this browser is signed in with.
   */
  const signIn = useCallback(async (walletId, linkEmail = null) => {
    const provider = walletId ? providerFor(walletId) : getProvider();
    if (!provider) throw new Error('This wallet is not available in this browser');
    const address = await signInWithWallet(provider, linkEmail);
    if (walletId) setPreferredWallet(walletId);
    watchRef.current?.();
    applyAddress(address);
    refreshSession(); // picks up the wallet's plan
    setIsAuthModalOpen(false);
    return address;
  }, [applyAddress, refreshSession]);

  /** Second step of the email sign-in; `connect` adds the email to the signed-in wallet. */
  const verifyEmail = useCallback(async (challenge, code, connect = false) => {
    await verifyEmailCode(challenge, code, connect);
    await refreshSession();
    setIsAuthModalOpen(false);
  }, [refreshSession]);

  const removeEmail = useCallback(async () => {
    await removeEmailLink();
    await refreshSession();
  }, [refreshSession]);

  /** Phone sign-in with the code shown on a signed-in computer (view-only session). */
  const redeemLink = useCallback(async (code) => {
    const { address } = await redeemLinkCode(code);
    applyAddress(address, 'regular', 'linked');
    refreshSession();
    setIsAuthModalOpen(false);
    return address;
  }, [applyAddress, refreshSession]);

  // Keep the server's copy of this browser's subscription tied to the current sign-in.
  const signedInAs = LOCAL_ADMIN ? null : user?.id || null;
  useEffect(() => {
    if (signedInAs) syncPush(async () => (await fetchPush()).public_key, savePushDevice).catch(() => {});
  }, [signedInAs]);

  // Favorites, saved Screener filters and chart drawings follow the account; without one they stay in this browser.
  useEffect(() => {
    if (isLoading) return;
    marketPrefs.setOwner(signedInAs);
    drawingsStore.setOwner(signedInAs);
  }, [isLoading, signedInAs]);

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
    isLinked: user?.scope === 'linked',
    isEmail: user?.provider === 'email',
    // The server refuses every change from these sessions, except notifications.
    isViewOnly: user?.scope === 'linked' || user?.scope === 'email',
    emailSignIn,
    verifyEmail,
    removeEmail,
    linkCode,
    redeemLink,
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
