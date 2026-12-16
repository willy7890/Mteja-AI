import { useState, useRef, useEffect } from "react";
import { Search, Bell, LogOut, User, CreditCard, Settings, Layers, ChevronDown } from "lucide-react";
import ThemeToggle from './ThemeToggle';
import LanguageToggle from './LanguageToggle';
import { useLanguage } from '../i18n/LanguageContext';

export const TopHeader = ({
  t,
  dark,
  setDark,
  user,
  currentPage,
  activePage,
  unreadCount,
  unreadNotificationsCount,
  onNavigate,
  onLogout,
  onOpenCommandPalette,
  onToggleMobileMenu,
}) => {
  const current = currentPage || activePage || "dashboard";
  const notifCount = unreadCount ?? unreadNotificationsCount ?? 0;
  const [profileDropdownOpen, setProfileDropdownOpen] = useState(false);
  const [pageSwitcherOpen, setPageSwitcherOpen] = useState(false);
  const dropdownRef = useRef(null);
  const switcherRef = useRef(null);
  const { tr } = useLanguage();
  const profileAvatar = user?.avatar_url || localStorage.getItem('mteja_profile_avatar');

  useEffect(() => {
    const handleClickOutside = (event) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) setProfileDropdownOpen(false);
      if (switcherRef.current && !switcherRef.current.contains(event.target)) setPageSwitcherOpen(false);
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const getPageTitle = (page) => {
    const keys = {
      dashboard: 'page.dashboard', inbox: 'page.inbox', customers: 'page.customers',
      stock: 'page.stock',
      'ai-agent': 'page.aiAgent', automations: 'page.automations',
      analytics: 'page.analytics', channels: 'page.channels',
      team: 'page.team', settings: 'page.settings', billing: 'page.billing',
      notifications: 'page.notifications', profile: 'page.profile',
      admin: 'page.admin',
    };
    return tr(keys[page] || 'page.overview');
  };

  
  const allPages = [
    { id: "dashboard", label: tr('page.dashboard'), category: tr('category.core') },
    { id: "inbox", label: tr('page.inbox'), category: tr('category.core') },
    { id: "customers", label: tr('page.customers'), category: tr('category.core') },
    { id: "stock", label: tr('page.stock'), category: tr('category.core') },
    { id: "ai-agent", label: tr('page.aiAgent'), category: tr('category.ai') },
    { id: "automations", label: tr('page.automations'), category: tr('category.ai') },
    { id: "analytics", label: tr('page.analytics'), category: tr('category.intelligence') },
    { id: "channels", label: tr('page.channels'), category: tr('category.integrations') },
    { id: "team", label: tr('page.team'), category: tr('category.settings') },
    { id: "settings", label: tr('page.settings'), category: tr('category.settings') },
    { id: "billing", label: tr('page.billing'), category: tr('category.settings') },
    { id: "notifications", label: tr('page.notifications'), category: tr('category.core') },
    { id: "profile", label: tr('header.myProfile'), category: tr('category.account') },
  ];
  if (user?.is_superuser) {
    allPages.push({ id: "admin", label: tr('page.admin'), category: tr('category.admin') });
  }

  return (
    <header className="min-h-16 flex items-center justify-between gap-2 px-3 sm:px-8 py-2 sticky top-0 z-20" style={{ background: t.card, borderBottom: `1px solid ${t.border}` }}>
      <div className="flex items-center gap-3">
        {onToggleMobileMenu && (
          <button onClick={onToggleMobileMenu} className="md:hidden p-1.5 rounded-lg" style={{ color: t.muted }} title={tr('header.toggleMenu')}>
            <svg width="20" height="20" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
        )}

        <h1 className="text-sm sm:text-lg font-semibold truncate" style={{ color: t.text }}>{getPageTitle(current)}</h1>

        <div className="relative" ref={switcherRef}>
          <button
            onClick={() => setPageSwitcherOpen(!pageSwitcherOpen)}
            className="hidden sm:flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full font-medium transition-colors"
            style={{ background: `${t.accent}1A`, color: t.accent, border: `1px solid ${t.accent}33` }}
            title={tr('header.allViews')}
          >
            <Layers size={14} />
            <span>{tr('header.allViews')}</span>
            <ChevronDown size={12} />
          </button>

          {pageSwitcherOpen && (
            <div className="absolute left-0 mt-2 w-72 rounded-2xl shadow-lg p-2 z-50 max-h-96 overflow-y-auto" style={{ background: t.card, border: `1px solid ${t.border}` }}>
              <div className="px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-widest" style={{ color: t.muted, borderBottom: `1px solid ${t.border}` }}>
                {tr('header.allDashboardViews')}
              </div>
              <div className="space-y-0.5 mt-1">
                {allPages.map((p) => {
                  const isCurrent = current === p.id;
                  return (
                    <button
                      key={p.id}
                      onClick={() => { onNavigate(p.id); setPageSwitcherOpen(false); }}
                      className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-medium flex items-center justify-between transition-colors"
                      style={{ background: isCurrent ? t.accent : 'transparent', color: isCurrent ? t.accentText : t.text }}
                    >
                      <span>{p.label}</span>
                      <span className="text-[10px] px-1.5 py-0.5 rounded" style={{ background: isCurrent ? `${t.accentText}33` : t.surface, color: isCurrent ? t.accentText : t.muted }}>
                        {p.category}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="flex items-center gap-3 sm:gap-4">
        {setDark && <ThemeToggle dark={dark} setDark={setDark} />}
        <LanguageToggle t={t} />
        <div onClick={onOpenCommandPalette} className="relative cursor-pointer hidden sm:block" title={tr('header.search')}>
          <input
            type="text"
            readOnly
            placeholder={tr('header.search').replace(' (Cmd+K)', '')}
            className="pl-10 pr-4 py-2 border-none rounded-full text-sm w-44 md:w-64 outline-none cursor-pointer"
            style={{ background: t.surface, color: t.text }}
          />
          <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2" style={{ color: t.muted }} />
        </div>

        <div
          onClick={() => onNavigate("notifications")}
          className="w-8 h-8 flex items-center justify-center rounded-full cursor-pointer transition-colors relative"
          style={{ color: t.muted }}
          title={tr('header.notifications')}
        >
          <Bell size={18} />
          {notifCount > 0 && (
            <span className="absolute top-1 right-1 w-2 h-2 rounded-full" style={{ background: t.accent, boxShadow: `0 0 0 2px ${t.card}` }} />
          )}
        </div>

        <button
          onClick={() => onNavigate("inbox")}
          className="hidden sm:inline-flex px-4 py-2 rounded-full text-sm font-medium transition-colors"
          style={{ background: t.accent, color: t.accentText }}
        >
          {tr('header.newBroadcast')}
        </button>

        <div className="relative" ref={dropdownRef}>
          <button
            onClick={() => setProfileDropdownOpen(!profileDropdownOpen)}
            className="w-8 h-8 rounded-full flex items-center justify-center font-bold text-xs transition-all"
            style={profileAvatar ? undefined : { background: t.text, color: t.bg }}
          >
            {profileAvatar ? (
              <img src={profileAvatar} alt={user?.full_name || 'Profile'} className="w-full h-full rounded-full object-cover" />
            ) : (user?.full_name ? user.full_name.charAt(0).toUpperCase() : '?')}
          </button>

          {profileDropdownOpen && (
            <div className="absolute right-0 mt-2 w-56 rounded-2xl shadow-lg p-2 z-50" style={{ background: t.card, border: `1px solid ${t.border}` }}>
              <div className="px-3 py-2" style={{ borderBottom: `1px solid ${t.border}` }}>
                <p className="text-xs font-bold" style={{ color: t.text }}>{user?.full_name || tr('header.loading')}</p>
                <p className="text-[11px] truncate" style={{ color: t.muted }}>{user?.email || ''}</p>
              </div>

              <div className="py-1">
                {[
                  { id: 'profile', label: tr('header.myProfile'), Icon: User },
                  { id: 'billing', label: tr('header.billingSubscription'), Icon: CreditCard },
                  { id: 'settings', label: tr('header.settings'), Icon: Settings },
                ].map(({ id, label, Icon }) => (
                  <button
                    key={id}
                    onClick={() => { onNavigate(id); setProfileDropdownOpen(false); }}
                    className="w-full flex items-center gap-2.5 px-3 py-1.5 text-xs rounded-lg transition-colors"
                    style={{ color: t.text }}
                  >
                    <Icon size={14} color={t.muted} />
                    <span>{label}</span>
                  </button>
                ))}
              </div>

              <div className="pt-1" style={{ borderTop: `1px solid ${t.border}` }}>
                <button
                  onClick={() => { onLogout?.(); setProfileDropdownOpen(false); }}
                  className="w-full flex items-center gap-2.5 px-3 py-1.5 text-xs rounded-lg transition-colors"
                  style={{ color: t.text }}
                >
                  <LogOut size={14} color={t.muted} />
                  <span>{tr('header.signOut')}</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </header>
  );
};

export default TopHeader;