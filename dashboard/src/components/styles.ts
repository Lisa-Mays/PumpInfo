import type { CSSProperties } from 'react';

export const helperStyle: CSSProperties = { color: 'var(--text-muted)', fontSize: '13px', fontFamily: 'var(--font-body)' };

export const inputStyle: CSSProperties = {
  background: 'var(--bg-primary)', border: '1px solid var(--border)', color: 'var(--text-primary)',
  borderRadius: '8px', padding: '10px 12px', width: '100%', fontSize: '14px', outline: 'none',
  fontFamily: 'var(--font-body)', boxSizing: 'border-box',
};

export const labelStyle: CSSProperties = {
  display: 'block', marginBottom: '6px', fontSize: '13px', fontWeight: 500,
  color: 'var(--text-primary)', fontFamily: 'var(--font-body)',
};
