import { Globe } from 'lucide-react';
import { useLanguage } from '../i18n/LanguageContext';

/** Top-bar EN/SW switch. Persists via LanguageContext. */
function LanguageToggle({ t, className = '' }) {
  const { language, setLanguage } = useLanguage();

  return (
    <div
      className={`inline-flex items-center gap-0.5 rounded-full p-0.5 ${className}`}
      style={{ background: t?.surface ?? 'rgba(0,0,0,0.04)', border: `1px solid ${t?.border ?? 'transparent'}` }}
      title="Switch language / Badilisha lugha"
    >
      <Globe size={13} style={{ color: t?.muted ?? '#68756F', marginLeft: 6, marginRight: 2 }} aria-hidden="true" />
      {[
        { id: 'en', label: 'EN' },
        { id: 'sw', label: 'SW' },
      ].map(({ id, label }) => {
        const active = language === id;
        return (
          <button
            key={id}
            type="button"
            onClick={() => setLanguage(id)}
            aria-pressed={active}
            aria-label={id === 'en' ? 'Use English' : 'Tumia Kiswahili'}
            className="px-2 py-1 rounded-full text-[10px] font-bold transition-colors"
            style={{
              background: active ? t?.accent ?? '#287A59' : 'transparent',
              color: active ? t?.accentText ?? '#FFFFFF' : t?.muted ?? '#68756F',
            }}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}

export default LanguageToggle;
