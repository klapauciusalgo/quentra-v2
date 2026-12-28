import React, { useCallback, useEffect, useRef, useState } from 'react';
import { getProvider, shortAddress, walletErrorMessage, walletStage } from '../../utils/wallet';
import { walletConfig, walletMe, walletLogout, revokeAgent, signInWithWallet, approveAgent } from '../../utils/walletApi';
import { useAuth } from '../../context/AuthContext';
import { Card, Pill, tint } from './ui';
import { DISPLAY_TZ } from '../../utils/chartTime';

const CAN = ['Open and close perp positions for your enabled algos', 'Place and move stop-loss / take-profit orders'];
const CANNOT = ['Withdraw or transfer your funds', 'Access your wallet or its private key'];

const STEPS = [
  { key: 'connect', label: 'Connect wallet' },
  { key: 'approve', label: 'Approve agent' },
  { key: 'active', label: 'Ready' },
];

function Stepper({ stage }) {
  const idx = stage === 'active' ? 2 : stage === 'approve' ? 1 : 0;
  return (
    <ol className="flex items-center gap-2 text-[11px]" aria-label="Connection steps">
      {STEPS.map((s, i) => {
        const done = i < idx || stage === 'active';
        const current = i === idx && stage !== 'active';
        const v = done ? '--apple-green' : current ? '--apple-blue' : '--apple-dim';
        return (
          <li key={s.key} className="flex items-center gap-2 min-w-0" aria-current={current ? 'step' : undefined}>
            <span className="w-5 h-5 rounded-full grid place-items-center text-[10px] font-bold shrink-0"
              style={{ color: done || current ? '#fff' : `var(${v})`, background: done || current ? `var(${v})` : tint(v, 18) }}>
              {done ? '✓' : i + 1}
            </span>
            <span className={`whitespace-nowrap ${current ? 'text-apple-text font-semibold' : 'text-apple-muted'}`}>{s.label}</span>
            {i < STEPS.length - 1 && <span className="w-4 sm:w-8 h-px bg-apple-dim/40 shrink-0" style={{ background: tint('--apple-dim', 40) }} aria-hidden="true" />}
          </li>
        );
      })}
    </ol>
  );
}

function Permissions() {
  return (
    <div className="grid sm:grid-cols-2 gap-2 text-[12px]">
      <ul className="rounded-2xl p-3 space-y-1.5" style={{ background: tint('--apple-green', 8) }}>
        <li className="text-[11px] font-semibold text-apple-green">Quentra's agent can</li>
        {CAN.map((t) => <li key={t} className="flex gap-2 text-apple-text"><span className="text-apple-green" aria-hidden="true">✓</span>{t}</li>)}
      </ul>
      <ul className="rounded-2xl p-3 space-y-1.5" style={{ background: tint('--apple-red', 7) }}>
        <li className="text-[11px] font-semibold text-apple-red">It can never</li>
        {CANNOT.map((t) => <li key={t} className="flex gap-2 text-apple-text"><span className="text-apple-red" aria-hidden="true">✕</span>{t}</li>)}
      </ul>
    </div>
  );
}

function Btn({ children, onClick, busy, tone = 'primary', disabled }) {
  const primary = tone === 'primary';
  return (
    <button type="button" onClick={onClick} disabled={busy || disabled}
      className={`inline-flex items-center justify-center gap-2 rounded-full px-4 min-h-[38px] text-[13px] font-semibold transition-all cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${
        primary ? 'text-white hover:brightness-110' : 'text-apple-text hover:bg-black/[0.06] dark:hover:bg-white/[0.08]'
      }`}
      style={primary ? { background: 'var(--apple-blue)' } : { background: tint('--apple-muted', 12) }}>
      {busy && <span className="w-3.5 h-3.5 rounded-full border-2 border-current border-t-transparent animate-spin" aria-hidden="true" />}
      {children}
    </button>
  );
}

/**
 * Stage 1 of the Hyperliquid integration: sign in with a browser wallet and
 * approve Quentra's trade-only agent wallet. Reports the session upwards via
 * `onSession({ address, agent })` so the dashboard can label the account.
 */
export default function WalletConnectCard({ onSession, network }) {
  const [config, setConfig] = useState(null);
  const [me, setMe] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const provider = getProvider();
  const auth = useAuth();
  // Disconnecting the wallet signs out of the terminal (outside local admin mode).
  const disconnect = async () => {
    if (auth.isLocalAdmin) { await walletLogout(); await refresh(); return; }
    await auth.logout();
  };

  const refresh = useCallback(async (verify = false) => {
    const data = await walletMe(verify);
    setMe(data);
    onSession?.(data);
    return data;
  }, [onSession]);

  useEffect(() => {
    walletConfig().then(setConfig).catch(() => setConfig({ signing_available: false, network: 'testnet' }));
    // Local session first (instant), then confirm the agent with Hyperliquid in the background.
    refresh(false)
      .then((data) => { if (data?.agent?.status === 'active') refresh(true).catch(() => {}); })
      .catch(() => setMe({ address: null }));
  }, [refresh]);

  // Signed in or connected elsewhere on the page (sign-in dialog, account menu).
  const identity = `${auth.user?.id || ''}:${auth.user?.scope || ''}`;
  const shownIdentity = useRef(identity);
  useEffect(() => {
    if (shownIdentity.current === identity) return;
    shownIdentity.current = identity;
    refresh(true).catch(() => {});
  }, [identity, refresh]);
  // Signed in by email without a wallet: connecting one here ties it to that email.
  const emailToLink = auth.isEmail && !auth.user.address ? auth.user.email : null;

  // The dashboard switched networks: reload this wallet's agent for the new network.
  useEffect(() => {
    if (network && me?.address && me.network !== network) refresh(true).catch(() => {});
  }, [network, me, refresh]);

  const run = async (name, fn) => {
    setBusy(name); setError(null);
    try { await fn(); } catch (err) {
      const msg = walletErrorMessage(err);
      if (msg) setError(msg);
    } finally { setBusy(null); }
  };

  const stage = walletStage({ hasProvider: Boolean(provider), me });
  const net = me?.network || config?.network || 'testnet';
  const unavailable = config && !config.signing_available;
  const agent = me?.agent;

  if (me === null) {
    return <Card><div className="h-16 rounded-2xl animate-pulse" style={{ background: tint('--apple-muted', 10) }} aria-label="Loading wallet status" /></Card>;
  }

  if (stage === 'active') {
    return (
      <Card as="section" aria-label="Hyperliquid connection" className="!py-3.5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
          <span className="w-9 h-9 rounded-full grid place-items-center text-white font-bold shrink-0" style={{ background: 'var(--apple-green)' }} aria-hidden="true">✓</span>
          <div className="min-w-0 flex-1 basis-[calc(100%-3.5rem)] sm:basis-auto">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-[14px] font-semibold text-apple-text">Hyperliquid connected</span>
              <Pill tone={net === 'mainnet' ? 'green' : 'orange'}>{net === 'mainnet' ? 'Mainnet' : 'Testnet'}</Pill>
              <Pill tone="blue">Trade-only agent</Pill>
            </div>
            <div className="text-[11px] text-apple-muted mt-0.5 font-mono truncate">
              Wallet {shortAddress(me.address)} · Agent {shortAddress(agent.agent_address)}
              {agent.valid_until ? ` · valid until ${new Date(agent.valid_until).toLocaleDateString('en-US', { day: 'numeric', month: 'short', year: 'numeric', timeZone: DISPLAY_TZ })}` : ''}
            </div>
          </div>
          <div className="flex gap-2 w-full sm:w-auto [&>*]:flex-1 sm:[&>*]:flex-none">
            <Btn tone="secondary" busy={busy === 'revoke'} onClick={() => run('revoke', async () => {
              if (!window.confirm('Remove Quentra’s trading access? Your algos will stop placing orders for this wallet.')) return;
              await revokeAgent(); await refresh();
            })}>Revoke access</Btn>
            <Btn tone="secondary" busy={busy === 'logout'} onClick={() => run('logout', disconnect)}>Disconnect</Btn>
          </div>
        </div>
        <p className="text-[11px] text-apple-dim mt-2.5">Choose which algos may trade, and their budgets, in the Automation panel. Nothing trades until you switch automated trading on.</p>
        {agent.valid_until && agent.valid_until - Date.now() < 14 * 86_400_000 && (
          <p role="status" className="text-[12px] text-apple-orange mt-2">
            Your agent approval expires {new Date(agent.valid_until).toLocaleDateString('en-US', { day: 'numeric', month: 'short', timeZone: DISPLAY_TZ })}.
            Approve again before then, or automated orders will stop.
          </p>
        )}
        {error && <p role="alert" className="text-[12px] text-apple-red mt-2">{error}</p>}
      </Card>
    );
  }

  return (
    <Card as="section" aria-label="Connect Hyperliquid">
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-[17px] font-semibold tracking-tight text-apple-text">Connect Hyperliquid</h2>
            <Pill tone={net === 'mainnet' ? 'green' : 'orange'}>{net === 'mainnet' ? 'Mainnet' : 'Testnet'}</Pill>
          </div>
          <p className="text-[12px] text-apple-muted mt-1 max-w-xl">
            Let your algos place orders on your Hyperliquid account. You keep custody: funds never leave your wallet's account.
          </p>
        </div>
        <Stepper stage={stage} />
      </div>

      <Permissions />

      <div className="mt-4 flex flex-wrap items-center gap-3">
        {stage === 'no-wallet' && (
          <p className="text-[12px] text-apple-muted">
            No browser wallet found. Install <b>MetaMask</b> or <b>Rabby</b> (or open this page in your wallet app's browser), then reload.
          </p>
        )}
        {stage === 'connect' && (
          <Btn busy={busy === 'connect'} disabled={unavailable} onClick={() => run('connect', async () => {
            await signInWithWallet(provider, emailToLink); await refresh(); await auth.refreshSession();
          })}>Connect wallet</Btn>
        )}
        {stage === 'approve' && (
          <>
            <Btn busy={busy === 'approve'} disabled={unavailable || !provider} onClick={() => run('approve', async () => {
              await approveAgent(provider, me.address); await refresh(true);
            })}>Approve trading agent</Btn>
            <span className="text-[12px] text-apple-muted font-mono">{shortAddress(me.address)}</span>
            <Btn tone="secondary" busy={busy === 'logout'} onClick={() => run('logout', disconnect)}>Disconnect</Btn>
          </>
        )}
        {stage !== 'no-wallet' && (
          <span className="text-[11px] text-apple-dim basis-full">
            {stage === 'connect'
              ? `Step 1 asks your wallet to sign a sign-in message. No transaction, no gas.${emailToLink ? ` The wallet is then connected to ${emailToLink}.` : ''}`
              : 'Step 2 asks your wallet to sign Hyperliquid’s “approve agent” message. No gas; you can revoke it any time.'}
          </span>
        )}
      </div>

      {unavailable && (
        <p role="status" className="text-[12px] mt-3 rounded-xl px-3 py-2" style={{ background: tint('--apple-orange', 12), color: 'var(--apple-orange)' }}>
          Wallet signing is being set up on the server. Connecting will be available shortly.
        </p>
      )}
      {agent?.status === 'active' && agent.on_chain === false && (
        <p role="status" className="text-[12px] text-apple-orange mt-3">Your previous approval is no longer listed on Hyperliquid (expired or removed). Approve again to continue.</p>
      )}
      {error && <p role="alert" className="text-[12px] text-apple-red mt-3">{error}</p>}
    </Card>
  );
}
