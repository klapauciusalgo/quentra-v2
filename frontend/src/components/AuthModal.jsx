import React, { useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { playRetroSound } from '../utils/formatters';
import { AlertCircle, X } from 'lucide-react';

// Shown when an anonymous visitor tries to open the terminal. The old Google
// sign-in (Supabase) is gone; the terminal currently opens only in local admin
// mode, so this dialog explains that instead of offering a sign-in button.
export default function AuthModal() {
  const { isAuthModalOpen, closeAuthModal } = useAuth();

  useEffect(() => {
    if (!isAuthModalOpen) return;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        playRetroSound('blip');
        closeAuthModal();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isAuthModalOpen, closeAuthModal]);

  if (!isAuthModalOpen) return null;

  const handleClose = () => {
    playRetroSound('blip');
    closeAuthModal();
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/40 dark:bg-black/80 flex items-center justify-center p-3.5 sm:p-6 overflow-y-auto"
      onClick={(event) => {
        if (event.target === event.currentTarget) handleClose();
      }}
    >
      <div
        className="relative w-full max-w-md bg-white dark:bg-[#0C0D12] border border-black/10 dark:border-white/[0.12] rounded-3xl shadow-2xl p-6 sm:p-7 text-apple-text animate-in zoom-in-95 duration-200 z-10 space-y-5"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-b from-black/[0.06] to-black/[0.01] dark:from-white/[0.12] dark:to-white/[0.02] border border-black/10 dark:border-white/15 flex items-center justify-center shadow-sm">
              <span className="w-3.5 h-3.5 rounded-sm bg-apple-blue flex items-center justify-center text-[9px] font-bold text-white">
                Q
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="font-semibold text-sm tracking-tight text-apple-text">Quentra</span>
              <span className="px-2 py-0.5 text-[10px] font-medium tracking-wide uppercase rounded-full bg-apple-blue/15 text-apple-cyan border border-apple-blue/30">
                Pro
              </span>
            </div>
          </div>

          <button
            type="button"
            onClick={handleClose}
            className="w-8 h-8 rounded-full bg-black/[0.04] dark:bg-white/[0.06] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] active:scale-95 flex items-center justify-center text-apple-muted hover:text-apple-text transition-all cursor-pointer"
            title="Close"
            aria-label="Close sign-in dialog"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-1">
          <h2 className="text-xl font-bold tracking-tight text-apple-text">Sign in to Trading Terminal</h2>
          <p className="text-xs text-apple-muted leading-relaxed">
            Live signals, charts, and algorithmic trading tools.
          </p>
        </div>

        <div className="p-3 bg-apple-orange/10 border border-apple-orange/30 rounded-2xl flex items-start gap-2.5 text-xs text-apple-orange">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <p className="leading-snug">
            Sign-in is not available yet. The trading terminal currently opens only on the operator's local admin setup.
          </p>
        </div>
      </div>
    </div>
  );
}
