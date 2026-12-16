import BrandLogo from './BrandLogo';

function TrustBar({ t }) {
  return (
    <div className="px-6 pb-16">
      <div className="max-w-4xl mx-auto text-center">
        <p className="text-xs uppercase tracking-wider mb-6" style={{ color: t.muted }}>
          Imejengwa kwa biashara zinazokua kwa kasi
        </p>
        <div className="flex flex-wrap justify-center items-center gap-x-10 gap-y-6 opacity-80">
          <BrandLogo size={30} wordmarkColor={t.text} accentColor={t.accent} />
          <span className="text-sm font-medium" style={{ color: t.muted }}>Powered by Gemini AI</span>
        </div>
      </div>
    </div>
  );
}

export default TrustBar;