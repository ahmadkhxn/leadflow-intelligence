import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  BarChart3, BookOpen, Building2, FileUp, Inbox, LayoutDashboard, LogOut, Mail, Megaphone,
  Menu, Plug, ScrollText, Settings as SettingsIcon, Workflow as WorkflowIcon, X,
} from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { cx } from './ui'

const NAV = [
  {
    section: 'Overview',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { to: '/how-it-works', label: 'How it works', icon: BookOpen },
    ],
  },
  {
    section: 'Pipeline',
    items: [
      { to: '/imports', label: 'Imports', icon: FileUp },
      { to: '/leads', label: 'Leads', icon: Building2 },
      { to: '/drafts', label: 'Drafts', icon: Inbox, badgeKey: 'pending' },
      { to: '/workflows', label: 'Workflows', icon: WorkflowIcon },
    ],
  },
  {
    section: 'Outreach',
    items: [
      { to: '/campaigns', label: 'Campaigns', icon: Megaphone },
      { to: '/deliveries', label: 'Deliveries', icon: Mail },
    ],
  },
  {
    section: 'Setup',
    items: [
      { to: '/scoring', label: 'Scoring', icon: BarChart3 },
      { to: '/integrations', label: 'Integrations', icon: Plug },
      { to: '/audit', label: 'Audit log', icon: ScrollText },
      { to: '/settings', label: 'Settings', icon: SettingsIcon },
    ],
  },
]

export function BrandMark({ compact = false, dark = false }: { compact?: boolean; dark?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <div className={cx('grid h-8 w-8 place-items-center rounded-lg ring-1', dark ? 'bg-white/10 ring-white/15' : 'bg-navy-900 ring-navy-900')}>
        <svg viewBox="0 0 32 32" className="h-5 w-5">
          <path d="M9 23V9h3.2v11H23v3H9z" fill="#FBFBF8" />
          <circle cx="21.5" cy="12" r="2.6" fill="#E8A33D" />
        </svg>
      </div>
      {!compact && (
        <div className="leading-tight">
          <p className={cx('text-[15px] font-semibold tracking-tight', dark ? 'text-white' : 'text-ink')}>LeadFlow</p>
          <p className={cx('text-[10px] font-medium uppercase tracking-[0.18em]', dark ? 'text-white/45' : 'text-slate-400')}>Intelligence</p>
        </div>
      )}
    </div>
  )
}

export default function Layout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)

  const pending = useQuery({
    queryKey: ['drafts', 'pending-count'],
    queryFn: async () => (await api.get('/drafts', { params: { status: 'pending_approval', page_size: 1 } })).data.total as number,
    refetchInterval: 15000,
  })

  async function handleLogout() {
    await logout()
    navigate('/login')
  }

  const sidebar = (
    <div className="flex h-full w-[248px] flex-col bg-navy-950 text-white">
      <div className="flex items-center justify-between px-5 pb-5 pt-5">
        <NavLink to="/" onClick={() => setMobileOpen(false)}><BrandMark dark /></NavLink>
        <button className="text-white/60 hover:text-white lg:hidden" onClick={() => setMobileOpen(false)} aria-label="Close menu"><X className="h-5 w-5" /></button>
      </div>
      <nav className="flex-1 space-y-6 overflow-y-auto px-3 pb-4">
        {NAV.map((group) => (
          <div key={group.section}>
            <p className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-white/35">{group.section}</p>
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon
                const badge = 'badgeKey' in item && item.badgeKey === 'pending' ? pending.data : undefined
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={'end' in item ? Boolean(item.end) : false}
                    onClick={() => setMobileOpen(false)}
                    className={({ isActive }) =>
                      cx(
                        'group flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] font-medium transition-colors',
                        isActive ? 'bg-white/10 text-white' : 'text-white/60 hover:bg-white/5 hover:text-white',
                      )
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span className="flex-1">{item.label}</span>
                    {badge !== undefined && badge > 0 && (
                      <span className="rounded-full bg-amber-400/90 px-1.5 py-0.5 text-[10px] font-semibold leading-none text-navy-950">{badge}</span>
                    )}
                  </NavLink>
                )
              })}
            </div>
          </div>
        ))}
      </nav>
      <div className="border-t border-white/10 px-4 py-4">
        <div className="mb-3 truncate">
          <p className="truncate text-sm font-medium text-white">{user?.full_name || 'Founder'}</p>
          <p className="truncate text-xs text-white/45">{user?.email}</p>
        </div>
        <button onClick={handleLogout} className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-xs font-medium text-white/60 hover:bg-white/5 hover:text-white">
          <LogOut className="h-3.5 w-3.5" /> Sign out
        </button>
      </div>
    </div>
  )

  return (
    <div className="min-h-screen bg-canvas">
      <aside className="fixed inset-y-0 left-0 z-30 hidden lg:block">{sidebar}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div className="absolute inset-0 bg-navy-950/50" onClick={() => setMobileOpen(false)} />
          <div className="relative h-full">{sidebar}</div>
        </div>
      )}
      <div className="lg:pl-[248px]">
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-line bg-canvas/90 px-4 py-3 backdrop-blur lg:hidden">
          <BrandMark />
          <button onClick={() => setMobileOpen(true)} className="rounded-lg border border-line bg-white p-2 text-ink" aria-label="Open menu"><Menu className="h-4 w-4" /></button>
        </header>
        <main className="mx-auto w-full max-w-[1320px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
