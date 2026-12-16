/**
 * BrandLogo — reusable brand mark + wordmark.
 *
 * ACTIVE BRAND NAME: "MtejaAI" (keep until a new name is formally approved).
 * To rename later, change BRAND_NAME / BRAND_ACCENT below and update assets.
 */
export const BRAND_NAME = 'Mteja';
export const BRAND_ACCENT = 'AI';
export const BRAND_FULL = `${BRAND_NAME}${BRAND_ACCENT}`;
export const BRAND_TAGLINE_SW = 'Msaidizi wa biashara anayeongeza mauzo na uaminifu.';
export const BRAND_TAGLINE_EN = 'The intelligent assistant that grows your business.';

export function BrandMark({ size = 36, className = '', title = BRAND_FULL }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 64 64"
      width={size}
      height={size}
      fill="none"
      className={className}
      role="img"
      aria-label={`${title} logo`}
      style={{ flexShrink: 0, display: 'block' }}
    >
      <defs>
        <linearGradient id="mteja-mark-bg" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#1C4F7A" />
          <stop offset="100%" stopColor="#102D52" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="18" fill="url(#mteja-mark-bg)" />
      <path d="M18 40C18 27.5 24 20.5 32 16C40 20.5 46 27.5 46 40" stroke="#9AECE2" strokeWidth="2.2" strokeLinecap="round" />
      <path d="M21.4 37.8L28.2 33.8" stroke="#9AECE2" strokeWidth="2" strokeLinecap="round" />
      <path d="M42.6 37.8L35.8 33.8" stroke="#9AECE2" strokeWidth="2" strokeLinecap="round" />
      <path d="M32 20.2V27" stroke="#9AECE2" strokeWidth="2" strokeLinecap="round" />
      <circle cx="18" cy="40" r="3.5" fill="#2AD0B8" />
      <circle cx="32" cy="16" r="3.8" fill="#2AD0B8" />
      <circle cx="46" cy="40" r="3.5" fill="#2AD0B8" />
      <circle cx="32" cy="32" r="4.6" fill="#5BC2FF" />
      <path d="M24.5 46H39.5" stroke="#5BC2FF" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  );
}

export default function BrandLogo({
  size = 36,
  showWordmark = true,
  wordmarkColor,
  accentColor = '#2AD0B8',
  className = '',
  style = {},
  gap = 10,
}) {
  return (
    <span
      className={className}
      style={{ display: 'inline-flex', alignItems: 'center', gap, lineHeight: 1, ...style }}
      aria-label={BRAND_FULL}
    >
      <BrandMark size={size} />
      {showWordmark && (
        <span style={{ fontWeight: 700, fontSize: Math.max(14, size * 0.52), letterSpacing: '-0.02em', color: wordmarkColor, whiteSpace: 'nowrap' }}>
          <span>{BRAND_NAME}</span>
          <span style={{ color: accentColor }}>{BRAND_ACCENT}</span>
        </span>
      )}
    </span>
  );
}
