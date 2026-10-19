// small shared pieces for the sign-up steps, settings and the info pages

import { useEffect, useRef, type ReactNode } from 'react';
import { openLink } from '../links';
import { LINKS } from '../config';

export function PrimaryButton({ children, onClick, disabled, busy, type = 'button', autoFocus, danger }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; busy?: boolean;
  type?: 'button' | 'submit'; autoFocus?: boolean; danger?: boolean;
}) {
  return (
    <button type={type} onClick={onClick} disabled={disabled || busy} autoFocus={autoFocus}
      className="w-full rounded-xl font-semibold transition-opacity disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
      style={{
        minHeight: 44, padding: '10px 16px', border: 'none', fontSize: '15px', fontFamily: 'var(--font-body)',
        background: danger ? 'var(--status-danger)' : 'var(--accent)', color: danger ? '#fff' : 'var(--accent-contrast)',
      }}>
      {busy ? (
        <span className="flex items-center justify-center gap-2">
          <span className="w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin" />
          {children}
        </span>
      ) : children}
    </button>
  );
}

export function TextButton({ children, onClick, disabled, color = 'var(--accent)', small, title }: {
  children: ReactNode; onClick: () => void; disabled?: boolean; color?: string; small?: boolean; title?: string;
}) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} title={title}
      className="bg-transparent border-none cursor-pointer font-semibold disabled:opacity-40 disabled:cursor-default text-left"
      style={{ color, padding: small ? '2px 0' : '6px 0', fontSize: small ? '12px' : '14px', fontFamily: 'var(--font-body)' }}>
      {children}
    </button>
  );
}

export function ErrorBanner({ message }: { message: string }) {
  return (
    <div role="alert" className="p-3 rounded-lg text-sm" style={{
      background: 'color-mix(in srgb, var(--status-danger) 10%, transparent)',
      border: '1px solid color-mix(in srgb, var(--status-danger) 30%, transparent)',
      color: 'var(--status-danger)',
    }}>
      {message}
    </div>
  );
}

export function Segmented<T extends string | number>({ options, value, onChange, label, disabled }: {
  options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label: string; disabled?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg p-0.5"
      style={{ background: 'var(--pill-bg)', border: '1px solid var(--pill-border)', opacity: disabled ? 0.5 : 1 }}>
      {options.map(o => {
        const on = o.value === value;
        return (
          <button key={String(o.value)} type="button" role="radio" aria-checked={on} disabled={disabled}
            onClick={() => onChange(o.value)}
            className="rounded-md border-none cursor-pointer text-[12px] font-medium transition-colors disabled:cursor-default"
            style={{
              padding: '4px 10px', fontFamily: 'var(--font-body)',
              background: on ? 'var(--accent)' : 'transparent',
              color: on ? 'var(--accent-contrast)' : 'var(--text-secondary)',
            }}>
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

export function Switch({ checked, onChange, label, disabled, tint = 'var(--accent)' }: {
  checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean; tint?: string;
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled}
      onClick={() => onChange(!checked)}
      className="relative rounded-full border-none cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-default flex-shrink-0"
      style={{ width: 40, height: 22, background: checked ? tint : 'var(--pill-border)' }}>
      <span className="absolute rounded-full transition-all" style={{
        top: 3, left: checked ? 21 : 3, width: 16, height: 16, background: '#fff',
      }} />
    </button>
  );
}

/** a titled group of rows with an optional footnote, as in the phone app's settings */
export function Section({ title, footer, children }: { title: string; footer?: ReactNode; children: ReactNode }) {
  return (
    <section className="mb-4" style={{ breakInside: 'avoid' }}>
      <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] mb-1.5 px-1" style={{ color: 'var(--text-muted)' }}>{title}</h2>
      <div className="surface-card settings-card flex flex-col" style={{ padding: '4px 14px' }}>{children}</div>
      {footer && <p className="text-[12px] mt-1.5 px-1 leading-snug" style={{ color: 'var(--text-muted)' }}>{footer}</p>}
    </section>
  );
}

export function Row({ label, children, hint }: { label: ReactNode; children?: ReactNode; hint?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2.5" style={{ borderBottom: '1px solid var(--border)' }}>
      <div className="flex flex-col min-w-0">
        <span className="text-[14px]" style={{ color: 'var(--text-primary)' }}>{label}</span>
        {hint && <span className="text-[12px]" style={{ color: 'var(--text-muted)' }}>{hint}</span>}
      </div>
      {children !== undefined && <div className="flex items-center gap-2 flex-shrink-0 text-[13px]" style={{ color: 'var(--text-secondary)' }}>{children}</div>}
    </div>
  );
}

export function ActionRow({ children, onClick, color = 'var(--accent)', disabled, chevron }: {
  children: ReactNode; onClick: () => void; color?: string; disabled?: boolean; chevron?: boolean;
}) {
  return (
    <button type="button" onClick={onClick} disabled={disabled}
      className="flex items-center justify-between w-full bg-transparent border-none cursor-pointer text-left py-2.5 disabled:opacity-40 disabled:cursor-default"
      style={{ borderBottom: '1px solid var(--border)', color, fontSize: '14px', fontFamily: 'var(--font-body)', fontWeight: 500 }}>
      <span>{children}</span>
      {chevron && <span aria-hidden style={{ color: 'var(--text-muted)' }}>›</span>}
    </button>
  );
}

/** a centred dialog over the window; Escape and the backdrop close it */
export function Dialog({ title, onClose, children, width = 420 }: {
  title: string; onClose: () => void; children: ReactNode; width?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 flex items-center justify-center" style={{ zIndex: 90, background: 'rgba(0,0,0,0.55)' }}
      onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title}
        className="rounded-2xl flex flex-col"
        style={{
          width, maxWidth: 'calc(100vw - 32px)', maxHeight: 'calc(100vh - 32px)', overflowY: 'auto',
          background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)', boxShadow: 'var(--shadow-pop)', padding: 20,
        }}>
        <h2 className="text-[17px] font-semibold mb-3" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>{title}</h2>
        {children}
      </div>
    </div>
  );
}

/** Privacy Policy, Terms of Use and Support, as on every first-run step */
export function PolicyLinks() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1">
      <TextButton small onClick={() => openLink(LINKS.privacy)}>Privacy Policy</TextButton>
      <TextButton small onClick={() => openLink(LINKS.terms)}>Terms of Use</TextButton>
      <TextButton small onClick={() => openLink(LINKS.support)}>Support</TextButton>
    </div>
  );
}

/** the violet strip pinned to the top of every screen while demo mode is on */
export function DemoBar() {
  return (
    <div role="status" className="flex items-center justify-center gap-2 text-[11px] font-semibold tracking-wide"
      style={{ height: 18, background: 'var(--demo)', color: '#fff', flexShrink: 0 }}>
      DEMO · sample data, not real readings · turn off in Settings
    </div>
  );
}

export function DemoChip() {
  return (
    <span className="text-[10px] font-bold rounded px-1.5 py-0.5" style={{ background: 'var(--demo)', color: '#fff' }}
      title="Demo Mode: sample data">DEMO</span>
  );
}
