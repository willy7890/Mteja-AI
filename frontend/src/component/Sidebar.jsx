import {
  LayoutDashboard, Inbox, Users, Bot, Zap, BarChart3, ShieldCheck,
  UserCheck, Settings, CreditCard, ChevronRight, Package,
} from "lucide-react";
import {
  FaWhatsapp,
  FaTelegram,
  FaTiktok,
  FaInstagram,
  FaFacebookF,
  FaEnvelope,
  FaCommentSms,
  FaPhone,
} from 'react-icons/fa6';
import BrandLogo from './BrandLogo';
import { useLanguage } from '../i18n/LanguageContext';

export const Sidebar = ({
  t,
  user,
  currentPage,
  activePage,
  onNavigate,
  unreadInboxCount,
  mobileOpen,
  onCloseMobile,
  activeChannelFilter,
  onSelectChannelFilter,
}) => {
  const current = currentPage || activePage || "dashboard";
  const profileAvatar = user?.avatar_url || localStorage.getItem('mteja_profile_avatar');
  const { tr } = useLanguage();

  const mainNavItems = [
    { id: "dashboard", label: tr('sidebar.overview'), icon: LayoutDashboard },
    { id: "inbox", label: tr('sidebar.inbox'), icon: Inbox, badge: unreadInboxCount > 0 ? unreadInboxCount : undefined },
    { id: "customers", label: tr('sidebar.customers'), icon: Users },
    { id: "stock", label: tr('sidebar.stock'), icon: Package },
    { id: "ai-agent", label: tr('sidebar.aiAgent'), icon: Bot, badge: tr('sidebar.active') },
    { id: "automations", label: tr('sidebar.automations'), icon: Zap },
    { id: "analytics", label: tr('sidebar.analytics'), icon: BarChart3 },
  ];
  if (user?.is_superuser) {
    mainNavItems.push({ id: "admin", label: tr('sidebar.admin'), icon: ShieldCheck });
  }
  const channelItems = [
    { channel: "whatsapp", label: "WhatsApp", icon: FaWhatsapp, count: tr('sidebar.active') },
    { channel: "telegram", label: "Telegram", icon: FaTelegram, count: tr('sidebar.active') },
    { channel: "tiktok", label: "TikTok", icon: FaTiktok, count: tr('sidebar.new') },
    { channel: "instagram", label: "Instagram", icon: FaInstagram, count: tr('sidebar.oneNew') },
    { channel: "facebook", label: "Facebook", icon: FaFacebookF, count: tr('sidebar.new') },
    { channel: "email", label: "Email", icon: FaEnvelope, count: tr('sidebar.synced') },
    { channel: "sms", label: tr('sidebar.normalSms'), icon: FaCommentSms, count: tr('sidebar.new') },
    { channel: "call", label: tr('sidebar.callsVoice'), icon: FaPhone, count: tr('sidebar.oneVoice') },
  ];

  const handleChannelClick = (channel) => {
    if (onSelectChannelFilter) onSelectChannelFilter(channel);
    onNavigate("inbox");
    if (onCloseMobile) onCloseMobile();
  };

  const handleItemNavigate = (page) => {
    if (page === "inbox" && onSelectChannelFilter) onSelectChannelFilter(null);
    onNavigate(page);
    if (onCloseMobile) onCloseMobile();
  };

  return (
    <>
      {mobileOpen && (
        <div className="fixed inset-0 bg-black/40 z-40 md:hidden backdrop-blur-xs" onClick={onCloseMobile} />
      )}

      <aside
        className={`w-[260px] flex-shrink-0 flex flex-col justify-between h-screen sticky top-0 select-none z-50 md:z-30 transition-transform duration-200 ease-in-out ${
          mobileOpen ? "fixed left-0 top-0 translate-x-0" : "fixed -translate-x-full md:relative md:translate-x-0"
        }`}
        style={{ background: t.card, borderRight: `1px solid ${t.border}` }}
      >
        <div className="p-6 pb-2">
          <div className="flex items-center justify-between mb-6">
            <button onClick={() => handleItemNavigate("dashboard")} className="flex items-center gap-2.5 text-left" title="MtejaAI Dashboard">
              <BrandLogo size={34} wordmarkColor={t.text} accentColor={t.accent} />
            </button>

            {onCloseMobile && (
              <button onClick={onCloseMobile} className="md:hidden p-1.5 rounded-lg" style={{ color: t.muted }}>
                ✕
              </button>
            )}
          </div>

          <nav className="space-y-1">
            {mainNavItems.map((item) => {
              const Icon = item.icon;
              const isActive = current === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => handleItemNavigate(item.id)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-lg font-medium text-sm transition-colors"
                  style={{
                    background: isActive ? t.surface : 'transparent',
                    color: isActive ? t.accent : t.muted,
                    fontWeight: isActive ? 600 : 500,
                  }}
                >
                  <div className="flex items-center gap-3">
                    <Icon size={18} color={isActive ? t.accent : t.muted} />
                    <span>{item.label}</span>
                  </div>
                  {item.badge !== undefined && (
                    <span
                      className="text-[10px] font-bold px-2 py-0.5 rounded-full"
                      style={
                        typeof item.badge === "number"
                          ? { background: t.accent, color: t.accentText }
                          : { background: `${t.accent}26`, color: t.accent }
                      }
                    >
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="mt-8">
            <div className="flex items-center justify-between px-3 mb-2">
              <span className="text-[10px] font-bold uppercase tracking-widest" style={{ color: t.muted }}>{tr('sidebar.channels')}</span>
              <button onClick={() => handleItemNavigate("channels")} className="text-[10px] font-bold uppercase tracking-wider hover:underline" style={{ color: t.accent }}>
                {tr('sidebar.manage')}
              </button>
            </div>
            <div className="space-y-1">
              {channelItems.map((item) => {
                const Icon = item.icon;
                const isSelected = current === "inbox" && activeChannelFilter === item.channel;
                return (
                  <button
                    key={item.channel}
                    onClick={() => handleChannelClick(item.channel)}
                    className="w-full flex items-center justify-between px-3 py-2 rounded-lg text-sm transition-colors"
                    style={{
                      background: isSelected ? t.surface : 'transparent',
                      color: isSelected ? t.accent : t.muted,
                      fontWeight: isSelected ? 600 : 400,
                    }}
                  >
                    <div className="flex items-center gap-3">
                      <Icon size={16} aria-hidden="true" />
                      <span>{item.label}</span>
                    </div>
                    <span className="text-[10px] font-bold px-2 py-0.5 rounded-full" style={{ background: t.surface, color: t.text }}>
                      {item.count}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="mt-6">
            <div className="px-3 mb-2">
              <span className="text-[10px] font-bold uppercase tracking-widest" style={{ color: t.muted }}>{tr('sidebar.management')}</span>
            </div>
            <div className="space-y-1">
              {[
                { id: 'team', label: tr('sidebar.team'), Icon: UserCheck },
                { id: 'billing', label: tr('sidebar.billingUsage'), Icon: CreditCard },
                { id: 'settings', label: tr('sidebar.settings'), Icon: Settings },
              ].map(({ id, label, Icon }) => {
                const isActive = current === id;
                return (
                  <button
                    key={id}
                    onClick={() => handleItemNavigate(id)}
                    className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors"
                    style={{
                      background: isActive ? t.surface : 'transparent',
                      color: isActive ? t.accent : t.muted,
                      fontWeight: isActive ? 600 : 400,
                    }}
                  >
                    <Icon size={18} color={isActive ? t.accent : t.muted} />
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="mt-auto p-5" style={{ borderTop: `1px solid ${t.border}`, background: t.card }}>
          <button onClick={() => handleItemNavigate("profile")} className="w-full flex items-center gap-3 text-left p-2 rounded-xl transition-colors" style={{ background: 'transparent' }}>
            <div className="w-10 h-10 rounded-full flex items-center justify-center font-bold text-sm flex-shrink-0" style={{ background: t.text, color: t.bg }}>
              {/* First letter of the real name, falling back to "?" only
                  if user data somehow isn't loaded yet. */}
              {profileAvatar ? (
                <img src={profileAvatar} alt={user?.full_name || 'Profile'} className="w-full h-full rounded-full object-cover" />
              ) : (user?.full_name ? user.full_name.charAt(0).toUpperCase() : '?')}
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold truncate" style={{ color: t.text }}>
                {user?.full_name || tr('header.loading')}
              </div>
              <div className="text-[11px] truncate" style={{ color: t.muted }}>
                {user?.email || ''}
              </div>
            </div>
            <ChevronRight size={16} color={t.muted} />
          </button>
        </div>
      </aside>
    </>
  );
};

export default Sidebar;