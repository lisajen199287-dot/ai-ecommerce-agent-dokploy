import { useEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
import type { Product } from '../fixtures';

export function Modal({ title, children, onClose, wide = false, initialFocus }: {
  title: string; children: ReactNode; onClose: () => void; wide?: boolean; initialFocus?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null);
  useEffect(() => {
    const node = ref.current!; node.showModal(); node.querySelector<HTMLElement>(initialFocus || 'input, select, textarea')?.focus(initialFocus ? { preventScroll: true } : undefined);
    return () => { node.close(); requestAnimationFrame(() => { const active = document.activeElement; if (active && active !== document.body && active !== node && !node.contains(active)) return; const target = opener.current; if (target?.isConnected && !target.matches(':disabled')) target.focus(); else { const next = target?.isConnected ? target.parentElement?.querySelector<HTMLElement>('button:not(:disabled), input:not(:disabled)') : null; (next || document.getElementById('main-content'))?.focus(); } }); };
  }, []);
  return <dialog ref={ref} className={`modal ${wide ? 'modal-wide' : ''}`}
    aria-label={title} onCancel={event => { event.preventDefault(); onClose(); }}>
    <header className="modal-header"><h2>{title}</h2><button className="icon-button" aria-label="关闭弹窗" onClick={onClose}><X /></button></header>
    {children}
  </dialog>;
}

export function Status({ children, tone = 'neutral' }: { children: ReactNode; tone?: string }) {
  return <span className={`status status-${tone}`}><span className="status-mark" aria-hidden="true" />{children}</span>;
}

export function PageHeader({ title, description, action, eyebrow }: {
  title: string; description?: string; action?: ReactNode; eyebrow?: string;
}) {
  return <div className="page-header"><div>{eyebrow && <p className="breadcrumb-label">{eyebrow}</p>}<h1>{title}</h1>{description && <p>{description}</p>}</div>{action && <div className="page-actions">{action}</div>}</div>;
}

export function ProductMark({ product, large = false }: { product: Product; large?: boolean }) {
  return <div className={`product-mark mark-${product.tone} ${large ? 'mark-large' : ''}`} aria-hidden="true">
    {product.id === 'trail-pack' ? <svg viewBox="0 0 64 64"><path d="M23 16v-3c0-7 18-7 18 0v3M19 17h26l5 13v25H14V30Z" /><path d="M22 34h20v14H22ZM15 28h34M25 21v7m14-7v7" /></svg>
    : product.id === 'camp-table' ? <svg viewBox="0 0 64 64"><path d="m9 24 25-11 22 12-25 12Z M9 24v6l22 12 25-12v-5M17 34v18m30-17v18M25 39l18 14m-7-16L19 52" /></svg>
    : product.id === 'camp-lamp' ? <svg viewBox="0 0 64 64"><path d="M22 19c0-15 20-15 20 0M18 22h28l-4 30H22ZM16 53h32M20 20h24M25 28v16m7-16v16m7-16v16" /></svg>
    : <svg viewBox="0 0 64 64"><path d="M12 20h33l7 29H19ZM12 20l7 29m-2-22h28M8 31h6m8 24h29M17 16h23" /></svg>}
  </div>;
}

