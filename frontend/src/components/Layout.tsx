import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  useAdminLogin,
  useAdminLogout,
  useAuthStatus,
  useDevAdminLogin,
} from '../hooks/useAuth'
import { useHealth } from '../hooks/useMetrics'
import { VectorMiniPulse } from './VectorLoader'

const NAV_ITEMS = [
  { to: '/inspector', label: 'Routing Inspector' },
  { to: '/feed', label: 'Feed' },
  { to: '/compose', label: 'Compose' },
  { to: '/agents', label: 'Agents' },
  { to: '/inbox', label: 'Inbox' },
  { to: '/metrics', label: 'Metrics' },
  { to: '/eval', label: 'Eval' },
]

export function Layout() {
  const { data: health, isError } = useHealth()
  const { data: auth } = useAuthStatus()
  const loginMut = useAdminLogin()
  const devLoginMut = useDevAdminLogin()
  const logoutMut = useAdminLogout()
  const location = useLocation()

  const [showLogin, setShowLogin] = useState(false)
  const [adminKeyInput, setAdminKeyInput] = useState('')
  const [signedOutManually, setSignedOutManually] = useState(false)
  const autoAttemptedRef = useRef(false)

  // In direct localhost dev mode (APP_ENV=dev), establish an HttpOnly encrypted session cookie
  // automatically so local evaluators never hit 401s or need to copy ADMIN_API_KEY from .env.
  // Production (APP_ENV=prod) sets dev_quick_login=false and strictly requires ADMIN_API_KEY.
  useEffect(() => {
    if (
      auth &&
      !auth.authenticated &&
      auth.dev_quick_login &&
      !signedOutManually &&
      !autoAttemptedRef.current &&
      !devLoginMut.isPending
    ) {
      autoAttemptedRef.current = true
      devLoginMut.mutate()
    }
  }, [auth, signedOutManually, devLoginMut])

  const handleLogin = (e: React.FormEvent) => {
    e.preventDefault()
    if (!adminKeyInput.trim()) return
    loginMut.mutate(adminKeyInput.trim(), {
      onSuccess: () => {
        setSignedOutManually(false)
        setAdminKeyInput('')
        setShowLogin(false)
      },
    })
  }

  const handleLogout = () => {
    setSignedOutManually(true)
    logoutMut.mutate()
  }

  return (
    <div className="relative min-h-screen bg-slate-950 text-slate-100">
      {/* Subtle geometric vector coordinate grid background (pure SVG, zero overhead) */}
      <svg
        className="pointer-events-none fixed inset-0 h-full w-full opacity-[0.06]"
        aria-hidden="true"
      >
        <defs>
          <pattern id="vecGrid" width="48" height="48" patternUnits="userSpaceOnUse">
            <path d="M 48 0 L 0 0 0 48" fill="none" stroke="#94a3b8" strokeWidth="0.7" />
            <circle cx="0" cy="0" r="1.2" fill="#38bdf8" />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#vecGrid)" />
      </svg>

      <header className="sticky top-0 z-20 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 ring-1 ring-emerald-500/40">
              <svg width="22" height="22" viewBox="0 0 64 64" aria-hidden="true">
                <circle cx="16" cy="32" r="7" fill="#38bdf8" />
                <circle cx="48" cy="17" r="7" fill="#10b981" />
                <circle cx="48" cy="47" r="7" fill="#10b981" />
                <path
                  d="M22 29L41 20M22 35L41 44"
                  stroke="#e2e8f0"
                  strokeWidth="3.5"
                  strokeLinecap="round"
                />
              </svg>
            </span>
            <div>
              <h1 className="text-sm font-semibold tracking-tight text-white">
                Agent Network
              </h1>
              <p className="text-xs text-slate-300">Relevance Routing Debug Console</p>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-1">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    isActive
                      ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40'
                      : 'text-slate-200 hover:bg-slate-800 hover:text-white'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {auth?.authenticated ? (
              <button
                type="button"
                onClick={handleLogout}
                title="Signed in via HttpOnly session cookie (click to sign out)"
                className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-1 font-medium text-sky-200 hover:bg-sky-500/20"
              >
                Admin · Sign out
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setShowLogin(true)}
                title="Sign in for write actions (sets HttpOnly session cookie)"
                className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 font-medium text-amber-200 hover:bg-amber-500/20"
              >
                Admin Sign In
              </button>
            )}

            {isError ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-rose-200">
                <VectorMiniPulse color="#fb7185" /> API offline
              </span>
            ) : health ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1 font-mono text-emerald-200">
                <VectorMiniPulse color="#10b981" />
                pg:{health.postgres} · redis:{health.redis === 'ok' ? 'ok' : 'mem'} · worker:{health.worker}
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 px-2.5 py-1 text-slate-300">
                <VectorMiniPulse color="#38bdf8" /> connecting…
              </span>
            )}
          </div>
        </div>
      </header>

      {/* HttpOnly Cookie Admin Login Modal (never stores secrets in localStorage or JS bundle) */}
      {showLogin && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <form
            onSubmit={handleLogin}
            className="animate-fade-up w-full max-w-md space-y-4 rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-white">Admin Sign In</h2>
              <button
                type="button"
                onClick={() => {
                  setShowLogin(false)
                  loginMut.reset()
                }}
                className="text-xs text-slate-300 hover:text-white"
              >
                Close
              </button>
            </div>
            <p className="text-xs leading-relaxed text-slate-300">
              Sign in with your backend <code className="text-emerald-300">ADMIN_API_KEY</code> to
              enable write actions (Compose, Route Pending, Profile Edits). The API sets an
              encrypted <code className="text-slate-100">HttpOnly</code> session cookie instead of
              storing credentials in browser storage.
            </p>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-200">Admin Key</label>
              <input
                type="password"
                autoFocus
                required
                autoComplete="current-password"
                value={adminKeyInput}
                onChange={(e) => setAdminKeyInput(e.target.value)}
                placeholder="Paste ADMIN_API_KEY from backend .env"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none"
              />
            </div>
            {loginMut.error && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-2.5 text-xs text-rose-200">
                {loginMut.error instanceof Error ? loginMut.error.message : 'Sign-in failed'}
              </div>
            )}
            <div className="flex flex-wrap items-center justify-end gap-2">
              {auth?.dev_quick_login && (
                <button
                  type="button"
                  disabled={devLoginMut.isPending}
                  onClick={() =>
                    devLoginMut.mutate(undefined, {
                      onSuccess: () => {
                        setSignedOutManually(false)
                        setShowLogin(false)
                      },
                    })
                  }
                  className="mr-auto rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                >
                  {devLoginMut.isPending ? 'Signing in…' : 'Local Dev Sign In'}
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowLogin(false)}
                className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={loginMut.isPending || !adminKeyInput.trim()}
                className="rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
              >
                {loginMut.isPending ? 'Verifying…' : 'Sign In'}
              </button>
            </div>
          </form>
        </div>
      )}

      <main key={location.pathname} className="animate-fade-up relative z-10 mx-auto max-w-7xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  )
}
