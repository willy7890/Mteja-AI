import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Eye, EyeOff, Mail, Lock, Loader2 } from 'lucide-react';
import { API_BASE_URL, apiPost, apiPostForm } from '../api/Client';
import BrandLogo from '../component/BrandLogo';

function isValidEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
}

// Reads a param from the URL hash (#...) first, then from the query string (?...)
function readAuthParams() {
  const query = new URLSearchParams(window.location.search);
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  const get = (key) => hash.get(key) || query.get(key);
  return {
    accessToken: get('access_token'),
    refreshToken: get('refresh_token'),
    oauthError: get('error_description') || get('error'),
  };
}

function LoginPage({ t }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);
  const [focused, setFocused] = useState(null);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isGoogleSubmitting, setIsGoogleSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(() => {
    const { oauthError } = readAuthParams();
    return oauthError ? `Google login failed: ${oauthError}` : '';
  });
  const [submitNotice, setSubmitNotice] = useState(
    location.state?.notice || (location.state?.justSignedUp
      ? `Your ${location.state.trialDays || 14}-day free trial has started. Log in to continue.`
      : '')
  );
  const [otpStep, setOtpStep] = useState(false);
  const [otp, setOtp] = useState('');
  const [verificationEmail, setVerificationEmail] = useState('');
  const [resendSeconds, setResendSeconds] = useState(0);

  // True when we landed here from Google with tokens in the URL
  const [isFinishingGoogle] = useState(() => {
    const { accessToken, refreshToken } = readAuthParams();
    return Boolean(accessToken && refreshToken);
  });

  useEffect(() => {
    const { accessToken, refreshToken, oauthError } = readAuthParams();

    if (accessToken && refreshToken) {
      localStorage.setItem('access_token', accessToken);
      localStorage.setItem('refresh_token', refreshToken);
      // Remove tokens from the URL and browser history
      window.history.replaceState(null, '', window.location.pathname);
      // Full reload so the whole app re-reads the new token from localStorage
      window.location.replace('/dashboard');
      return;
    }

    if (oauthError) {
      window.history.replaceState(null, '', window.location.pathname);
    }
  }, []);

  useEffect(() => {
    if (resendSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => setResendSeconds((seconds) => seconds - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  const inputStyle = (fieldName, hasError) => ({
    background: t.bg,
    border: `1.5px solid ${
      hasError ? '#E5484D' : focused === fieldName ? t.accent : t.border
    }`,
    color: t.text,
  });

  function validate() {
    const next = {};
    if (!email.trim()) next.email = 'Email is required.';
    else if (!isValidEmail(email)) next.email = 'Enter a valid email address.';

    if (!password) next.password = 'Password is required.';

    return next;
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setSubmitError('');
    setSubmitNotice('');

    const foundErrors = validate();
    setErrors(foundErrors);
    if (Object.keys(foundErrors).length > 0) return;

    setIsSubmitting(true);

    try {
      const data = await apiPostForm('/api/v1/auth/login', { username: email, password });
      localStorage.setItem('access_token', data.access_token);
      localStorage.setItem('refresh_token', data.refresh_token);
      window.location.replace('/dashboard');
    } catch (err) {
      if (err.data?.code === 'EMAIL_NOT_VERIFIED') {
        setVerificationEmail(email);
        setOtpStep(true);
        setResendSeconds(60);
        setSubmitError('Email not verified. Enter the code sent to your inbox.');
        try {
          await apiPost('/api/v1/auth/resend-verification', { email });
        } catch (resendError) {
          setSubmitError(resendError.message || 'Could not send a verification code.');
        }
        return;
      }
      setSubmitError(err.message || 'Login failed. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleVerifyOtp(e) {
    e.preventDefault();
    setSubmitError('');

    if (!/^\d{6}$/.test(otp)) {
      setSubmitError('Enter the 6-digit code sent to your email.');
      return;
    }

    setIsSubmitting(true);

    try {
      const data = await apiPost('/api/v1/auth/verify-email', {
        email: verificationEmail,
        code: otp,
      });
      localStorage.setItem('access_token', data.access_token);
      localStorage.setItem('refresh_token', data.refresh_token);
      window.location.replace('/dashboard');
    } catch (err) {
      setSubmitError(err.message || 'Invalid OTP. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleResendVerification() {
    setSubmitError('');
    try {
      await apiPost('/api/v1/auth/resend-verification', { email: verificationEmail });
      setResendSeconds(60);
    } catch (err) {
      setSubmitError(err.message || 'Could not send a verification code.');
    }
  }

  function handleGoogleLogin() {
    setSubmitError('');
    setIsGoogleSubmitting(true);
    const currentOrigin = window.location.origin;
    const redirectTarget =
      currentOrigin.includes('localhost') || currentOrigin.includes('127.0.0.1')
        ? 'http://localhost:5173'
        : currentOrigin;
    window.location.href = `${API_BASE_URL}/api/v1/auth/google?redirect_to=${encodeURIComponent(redirectTarget)}`;
  }

  // Shown briefly while we save Google tokens and redirect to the dashboard
  if (isFinishingGoogle) {
    return (
      <div className="min-h-[100dvh] flex flex-col items-center justify-center gap-3">
        <Loader2 size={28} className="animate-spin" style={{ color: t.accent }} />
        <p className="text-sm" style={{ color: t.muted }}>
          Signing you in…
        </p>
      </div>
    );
  }

  return (
    <div className="min-h-[100dvh] pt-[calc(4.3125rem+env(safe-area-inset-top))] sm:pt-[calc(4.8125rem+env(safe-area-inset-top))] flex items-center justify-center px-4 sm:px-6 py-6 sm:py-12">
      <div className="w-full max-w-sm">
        <div className="mb-6">
          <BrandLogo size={40} wordmarkColor={t.text} accentColor={t.accent} />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight mb-2" style={{ color: t.text }}>
          Welcome back
        </h1>
        <p className="text-sm mb-8" style={{ color: t.muted }}>
          {otpStep ? `Enter the code sent to ${verificationEmail}.` : 'Log in to your MtejaAI account.'}
        </p>

        {submitError && (
          <div
            className="mb-5 px-4 py-3 rounded-xl text-sm"
            style={{ background: 'rgba(229,72,77,0.1)', color: '#E5484D' }}
          >
            {submitError}
          </div>
        )}

        {submitNotice && !submitError && (
          <div className="mb-5 px-4 py-3 rounded-xl text-sm" style={{ background: `${t.accent}18`, color: t.accent }}>
            {submitNotice}
          </div>
        )}

        {otpStep ? (
          <form className="space-y-4" onSubmit={handleVerifyOtp} noValidate>
            <div>
              <label htmlFor="login-verification-code" className="text-xs font-medium block mb-1.5" style={{ color: t.muted }}>
                Verification code
              </label>
              <input
                id="login-verification-code"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={otp}
                onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))}
                placeholder="000000"
                className="w-full min-h-12 px-4 py-3 rounded-xl text-base tracking-[0.35em] text-center outline-none transition-colors"
                style={inputStyle('otp', !!submitError)}
                autoFocus
              />
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full min-h-11 py-3 rounded-xl font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 flex items-center justify-center gap-2 disabled:opacity-70"
              style={{ background: t.accent, color: t.accentText }}
            >
              {isSubmitting && <Loader2 size={16} className="animate-spin" />}
              {isSubmitting ? 'Verifying…' : 'Verify and log in'}
            </button>

            <button
              type="button"
              disabled={resendSeconds > 0}
              onClick={handleResendVerification}
              className="w-full min-h-11 text-sm font-medium disabled:opacity-60"
              style={{ color: t.accent }}
            >
              {resendSeconds > 0 ? `Resend code in ${resendSeconds}s` : 'Resend code'}
            </button>

            <button
              type="button"
              onClick={() => {
                setOtpStep(false);
                setOtp('');
                setSubmitError('');
              }}
              className="w-full min-h-11 text-sm hover:opacity-70"
              style={{ color: t.muted }}
            >
              Back to login
            </button>
          </form>
        ) : (
          <form className="space-y-4" onSubmit={handleSubmit} noValidate>
            <div>
                <label htmlFor="login-email" className="text-xs font-medium block mb-1.5" style={{ color: t.muted }}>
                Email address
              </label>
              <div className="relative">
                <Mail
                  size={16}
                  className="absolute left-3.5 top-1/2 -translate-y-1/2"
                  style={{ color: t.muted }}
                />
                <input
                  id="login-email"
                  type="email"
                  inputMode="email"
                  autoComplete="email"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@business.com"
                  onFocus={() => setFocused('email')}
                  onBlur={() => setFocused(null)}
                  className="w-full min-h-11 pl-10 pr-4 py-2.5 rounded-xl text-base sm:text-sm outline-none transition-colors"
                  style={inputStyle('email', !!errors.email)}
                />
              </div>
              {errors.email && (
                <p className="text-xs mt-1.5" style={{ color: '#E5484D' }}>
                  {errors.email}
                </p>
              )}
            </div>

            <div>
              <div className="flex justify-between items-center mb-1.5">
                <label htmlFor="login-password" className="text-xs font-medium" style={{ color: t.muted }}>
                  Password
                </label>
                <button
                  type="button"
                  onClick={() =>
                    navigate('/forgot-password', { state: { email } })
                  }
                  className="min-h-11 px-2 text-xs font-medium hover:opacity-70"
                  style={{ color: t.accent }}
                >
                  Forgot password?
                </button>
              </div>
              <div className="relative">
                <Lock
                  size={16}
                  className="absolute left-3.5 top-1/2 -translate-y-1/2"
                  style={{ color: t.muted }}
                />
                <input
                  type={showPassword ? 'text' : 'password'}
                  id="login-password"
                  autoComplete="current-password"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  onFocus={() => setFocused('password')}
                  onBlur={() => setFocused(null)}
                  className="w-full min-h-11 pl-10 pr-10 py-2.5 rounded-xl text-base sm:text-sm outline-none transition-colors"
                  style={inputStyle('password', !!errors.password)}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  className="absolute right-1 top-1/2 -translate-y-1/2 min-h-11 min-w-11 flex items-center justify-center"
                  style={{ color: t.muted }}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
              {errors.password && (
                <p className="text-xs mt-1.5" style={{ color: '#E5484D' }}>
                  {errors.password}
                </p>
              )}
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full min-h-11 py-3 rounded-xl font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 flex items-center justify-center gap-2 disabled:opacity-70"
              style={{ background: t.accent, color: t.accentText }}
            >
              {isSubmitting && <Loader2 size={16} className="animate-spin" />}
              {isSubmitting ? 'Logging in…' : 'Log in'}
            </button>
          </form>
        )}

        {!otpStep && (
          <div className="flex items-center gap-3 my-6">
            <div className="flex-1 h-px" style={{ background: t.border }} />
            <span className="text-xs" style={{ color: t.muted }}>
              or continue with
            </span>
            <div className="flex-1 h-px" style={{ background: t.border }} />
          </div>
        )}

        {!otpStep && (
          <button
            type="button"
            disabled={isGoogleSubmitting || isSubmitting}
            onClick={handleGoogleLogin}
            className="w-full min-h-11 py-3 px-3 rounded-xl font-medium text-sm flex items-center justify-center gap-2 disabled:opacity-70"
            style={{ border: `1px solid ${t.border}`, color: t.text }}
          >
            {isGoogleSubmitting ? (
              <Loader2 size={16} className="animate-spin" />
            ) : (
              <svg width="16" height="16" viewBox="0 0 48 48">
                <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.9 2.4 30.4 0 24 0 14.6 0 6.5 5.4 2.5 13.2l7.9 6.1C12.3 13.1 17.7 9.5 24 9.5z" />
                <path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.6c-.5 3-2.2 5.5-4.7 7.2l7.3 5.7c4.3-4 6.8-9.8 6.8-17.4z" />
                <path fill="#FBBC05" d="M10.4 28.3A14.4 14.4 0 0 1 9.6 24c0-1.5.3-3 .7-4.3l-7.9-6.1A24 24 0 0 0 0 24c0 3.9.9 7.5 2.5 10.7l7.9-6.4z" />
                <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.3-5.7c-2 1.4-4.7 2.3-8.6 2.3-6.3 0-11.7-3.6-13.6-8.8l-7.9 6.4C6.5 42.6 14.6 48 24 48z" />
              </svg>
            )}
            {isGoogleSubmitting ? 'Connecting to Google…' : 'Continue with Google'}
          </button>
        )}

        {!otpStep && (
          <p className="text-center text-sm mt-8" style={{ color: t.muted }}>
            Don't have an account?{' '}
            <Link to="/signup" className="font-medium" style={{ color: t.accent }}>
              Sign up free
            </Link>
          </p>
        )}
      </div>
    </div>
  );
}

export default LoginPage;