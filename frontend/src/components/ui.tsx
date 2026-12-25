import React, { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Check,
  ChevronRight,
  Copy,
  Inbox,
  Info,
  Loader2,
  RefreshCw,
  X,
  type LucideIcon,
} from 'lucide-react';
import { colorForString, cx, initials, prettyJson, statusLabel, statusTone, titleCase } from '../lib/format';
import { useToast } from '../state/AppState';

/* ----------------------------------------------------------------- buttons */

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'soft';
export type ButtonSize = 'sm' | 'md' | 'lg' | 'icon';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: LucideIcon;
  loading?: boolean;
}

export function Button({
  variant = 'secondary',
  size = 'md',
  icon: Icon,
  loading = false,
  children,
  className,
  disabled,
  type = 'button',
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cx('btn', `btn-${variant}`, `btn-${size}`, loading && 'is-loading', className)}
      disabled={disabled || loading}
      {...rest}
    >
      {loading ? <Loader2 size={15} className="spin" aria-hidden="true" /> : Icon ? <Icon size={15} aria-hidden="true" /> : null}
      {children ? <span className="btn-label">{children}</span> : null}
    </button>
  );
}

interface LinkButtonProps {
  to: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: LucideIcon;
  children?: React.ReactNode;
  className?: string;
  title?: string;
  target?: string;
  rel?: string;
  onClick?: () => void;
}

export function LinkButton({ to, variant = 'secondary', size = 'md', icon: Icon, children, className, title, target, rel, onClick }: LinkButtonProps) {
  return (
    <Link to={to} className={cx('btn', `btn-${variant}`, `btn-${size}`, className)} title={title} target={target} rel={rel} onClick={onClick}>
      {Icon ? <Icon size={15} aria-hidden="true" /> : null}
      {children ? <span className="btn-label">{children}</span> : null}
    </Link>
  );
}

/* ------------------------------------------------------------------ badges */

export type Tone = 'success' | 'danger' | 'warning' | 'info' | 'primary' | 'neutral';

export function Badge({ tone = 'neutral', children, className, title }: { tone?: Tone | string; children: React.ReactNode; className?: string; title?: string }) {
  return (
    <span className={cx('badge', `badge-${tone}`, className)} title={title}>
      {children}
    </span>
  );
}

export function StatusBadge({ status, label, className, pulse = false }: { status: unknown; label?: string; className?: string; pulse?: boolean }) {
  const tone = statusTone(status);
  const text = label ?? statusLabel(status);
  return (
    <span className={cx('badge status-badge', `badge-${tone}`, pulse && 'status-pulse', className)}>
      <span className="status-dot" aria-hidden="true" />
      {text}
    </span>
  );
}

export function Dot({ tone = 'success', className }: { tone?: Tone; className?: string }) {
  return <span className={cx('inline-dot', `dot-${tone}`, className)} aria-hidden="true" />;
}

export function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}

/* --------------------------------------------------------------- indicators */

export function Spinner({ size = 16, className }: { size?: number; className?: string }) {
  return <Loader2 size={size} className={cx('spin', className)} aria-hidden="true" />;
}

export function ProgressBar({ value, tone = 'primary', className, label }: { value: number; tone?: Tone | 'primary'; className?: string; label?: string }) {
  const pct = Math.min(100, Math.max(0, Number.isFinite(value) ? value : 0));
  return (
    <div
      className={cx('progress', `progress-${tone}`, className)}
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
      aria-label={label ?? 'Progress'}
    >
      <span className="progress-fill" style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Avatar({ name, color, size = 'md', className }: { name?: string | null; color?: string; size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl'; className?: string }) {
  const label = (name ?? '?').trim() || '?';
  const bg = color || colorForString(label);
  return (
    <span
      className={cx('avatar', `avatar-${size}`, className)}
      style={{ background: bg, color: '#fff' }}
      aria-hidden="true"
    >
      {initials(label)}
    </span>
  );
}

/* ------------------------------------------------------------------- layout */

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: React.ReactNode; description?: React.ReactNode; actions?: React.ReactNode }) {
  const descriptionText = typeof description === 'string' ? description : undefined;
  return (
    <header className="page-head">
      <div className="page-head-text">
        {eyebrow ? <div className="eyebrow">{eyebrow}</div> : null}
        <h1 className="page-title">{title}</h1>
        {description ? <p className="page-desc" title={descriptionText}>{description}</p> : null}
      </div>
      {actions ? <div className="page-actions">{actions}</div> : null}
    </header>
  );
}

export function SectionHead({ icon: Icon, title, hint, actions, className }: { icon?: LucideIcon; title: React.ReactNode; hint?: React.ReactNode; actions?: React.ReactNode; className?: string }) {
  return (
    <div className={cx('section-head', className)}>
      <div className="section-head-text">
        <h2 className="section-title">
          {Icon ? <Icon size={16} aria-hidden="true" /> : null}
          {title}
        </h2>
        {hint ? <p className="section-hint">{hint}</p> : null}
      </div>
      {actions ? <div className="section-actions">{actions}</div> : null}
    </div>
  );
}

export function EmptyState({ icon: Icon = Inbox, title, message, action, className }: { icon?: LucideIcon; title: string; message?: React.ReactNode; action?: React.ReactNode; className?: string }) {
  return (
    <div className={cx('empty', className)}>
      <span className="empty-icon">
        <Icon size={24} aria-hidden="true" />
      </span>
      <h3 className="empty-title">{title}</h3>
      {message ? <p className="empty-msg">{message}</p> : null}
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  );
}

export function ErrorBlock({ message, onRetry, title = 'Could not load this view' }: { message: string; onRetry?: () => void; title?: string }) {
  return (
    <div className="error-block" role="alert">
      <span className="error-block-icon">
        <AlertTriangle size={19} aria-hidden="true" />
      </span>
      <div className="error-block-text">
        <strong>{title}</strong>
        <p>{message}</p>
      </div>
      {onRetry ? (
        <Button variant="secondary" size="sm" icon={RefreshCw} onClick={onRetry}>
          Retry
        </Button>
      ) : null}
    </div>
  );
}

export function PageLoader({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="page-loader" role="status">
      <Spinner size={22} />
      <span>{label}</span>
    </div>
  );
}

export function Skeleton({ className, style }: { className?: string; style?: React.CSSProperties }) {
  return <span className={cx('skeleton', className)} style={style} aria-hidden="true" />;
}

export function SkeletonCards({ count = 6 }: { count?: number }) {
  return (
    <div className="skeleton-grid" aria-hidden="true">
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="skeleton-card">
          <Skeleton className="skeleton-line w-40" />
          <Skeleton className="skeleton-line w-80 h-24" />
          <Skeleton className="skeleton-line w-100" />
          <Skeleton className="skeleton-line w-60" />
          <div className="skeleton-row">
            <Skeleton className="skeleton-pill" />
            <Skeleton className="skeleton-pill" />
          </div>
        </div>
      ))}
    </div>
  );
}

/* -------------------------------------------------------------------- forms */

export function Field({
  label,
  hint,
  error,
  htmlFor,
  children,
  className,
  required,
}: {
  label?: React.ReactNode;
  hint?: React.ReactNode;
  error?: string | null;
  htmlFor?: string;
  children: React.ReactNode;
  className?: string;
  required?: boolean;
}) {
  return (
    <div className={cx('field', className)}>
      {label ? (
        htmlFor ? (
          <label className="field-label" htmlFor={htmlFor}>
            {label}
            {required ? <span className="req">*</span> : null}
          </label>
        ) : (
          <span className="field-label">
            {label}
            {required ? <span className="req">*</span> : null}
          </span>
        )
      ) : null}
      {children}
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="field-hint">{hint}</p>
      ) : null}
    </div>
  );
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  const { className, ...rest } = props;
  return <input {...rest} className={cx('input', className)} />;
}

export function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const { className, ...rest } = props;
  return <textarea {...rest} className={cx('textarea', className)} />;
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  const { className, children, ...rest } = props;
  return (
    <select {...rest} className={cx('select', className)}>
      {children}
    </select>
  );
}

export function Toggle({ checked, onChange, disabled, label, id }: { checked: boolean; onChange: (next: boolean) => void; disabled?: boolean; label?: string; id?: string }) {
  const button = (
    <button
      type="button"
      id={id}
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={cx('toggle', checked && 'is-on')}
      onClick={() => onChange(!checked)}
    >
      <span className="toggle-thumb" />
    </button>
  );
  if (!label) return button;
  return (
    <span className="toggle-field">
      {button}
      <span className="toggle-label">{label}</span>
    </span>
  );
}

export function TagInput({
  value,
  onChange,
  placeholder = 'Type and press Enter…',
  id,
  ariaLabel,
}: {
  value: string[];
  onChange: (next: string[]) => void;
  placeholder?: string;
  id?: string;
  ariaLabel?: string;
}) {
  const [text, setText] = useState('');

  const commit = (raw: string) => {
    const parts = raw
      .split(/[,\n]/)
      .map((part) => part.trim())
      .filter(Boolean);
    if (parts.length === 0) {
      setText('');
      return;
    }
    const next = [...value];
    for (const part of parts) if (!next.includes(part)) next.push(part);
    onChange(next);
    setText('');
  };

  return (
    <div className="tag-input">
      {value.map((tag) => (
        <span key={tag} className="tag-chip">
          {tag}
          <button
            type="button"
            aria-label={`Remove ${tag}`}
            onClick={() => onChange(value.filter((item) => item !== tag))}
          >
            <X size={11} />
          </button>
        </span>
      ))}
      <input
        id={id}
        className="tag-input-field"
        value={text}
        aria-label={ariaLabel ?? placeholder}
        placeholder={value.length === 0 ? placeholder : ''}
        onChange={(event) => setText(event.target.value)}
        onBlur={() => commit(text)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ',') {
            event.preventDefault();
            commit(text);
          } else if (event.key === 'Backspace' && text === '' && value.length > 0) {
            onChange(value.slice(0, -1));
          }
        }}
      />
    </div>
  );
}

/* ---------------------------------------------------------------- json views */

export function JsonView({ value, className }: { value: unknown; className?: string }) {
  const text = prettyJson(value);
  return <pre className={cx('json-view', className)}>{text || '—'}</pre>;
}

export function JsonBlock({ label = 'Details', value, defaultOpen = false, className }: { label?: React.ReactNode; value: unknown; defaultOpen?: boolean; className?: string }) {
  return (
    <details className={cx('json-block', className)} open={defaultOpen || undefined}>
      <summary>
        <ChevronRight size={13} className="json-caret" aria-hidden="true" />
        <span>{label}</span>
      </summary>
      <JsonView value={value} />
    </details>
  );
}

export function CopyButton({ text, label = 'Copy', className, size = 14 }: { text: string; label?: string; className?: string; size?: number }) {
  const [copied, setCopied] = useState(false);
  const toast = useToast();
  const timer = useRef<number | null>(null);

  useEffect(() => () => {
    if (timer.current) window.clearTimeout(timer.current);
  }, []);

  const handle = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      if (timer.current) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied(false), 1600);
    } catch {
      toast.error('Could not copy to the clipboard.');
    }
  };

  return (
    <button type="button" className={cx('copy-btn', copied && 'is-copied', className)} aria-label={copied ? 'Copied' : label} title={copied ? 'Copied' : label} onClick={() => void handle()}>
      {copied ? <Check size={size} /> : <Copy size={size} />}
    </button>
  );
}

/* ------------------------------------------------------------------- callout */

export function Callout({
  tone = 'info',
  title,
  icon,
  children,
  actions,
  className,
}: {
  tone?: 'info' | 'warning' | 'danger' | 'success';
  title?: React.ReactNode;
  icon?: LucideIcon;
  children?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  const Icon = icon ?? (tone === 'warning' || tone === 'danger' ? AlertTriangle : tone === 'success' ? Check : Info);
  return (
    <div className={cx('callout', `callout-${tone}`, className)} role={tone === 'danger' ? 'alert' : undefined}>
      <span className="callout-icon">
        <Icon size={17} aria-hidden="true" />
      </span>
      <div className="callout-body">
        {title ? <div className="callout-title">{title}</div> : null}
        {children ? <div className="callout-content">{children}</div> : null}
      </div>
      {actions ? <div className="callout-actions">{actions}</div> : null}
    </div>
  );
}

/* --------------------------------------------------------------------- modal */

export function Modal({
  open,
  onClose,
  title,
  eyebrow,
  children,
  footer,
  size = 'md',
  className,
  dismissible = true,
}: {
  open: boolean;
  onClose: () => void;
  title?: React.ReactNode;
  eyebrow?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl';
  className?: string;
  dismissible?: boolean;
}) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && dismissible) {
        event.stopPropagation();
        onClose();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, dismissible, onClose]);

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const timer = window.setTimeout(() => {
      const dialog = dialogRef.current;
      if (dialog && !dialog.contains(document.activeElement)) dialog.focus();
    }, 30);
    return () => {
      window.clearTimeout(timer);
      if (previous && document.contains(previous)) previous.focus();
    };
    // Only on open/close — not on every parent render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previous;
    };
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && dismissible) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className={cx('modal', `modal-${size}`, className)}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        tabIndex={-1}
      >
        <header className="modal-head">
          <div>
            {eyebrow ? <div className="eyebrow">{eyebrow}</div> : null}
            {title ? (
              <h2 id={titleId} className="modal-title">
                {title}
              </h2>
            ) : null}
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close dialog">
            <X size={18} />
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer ? <footer className="modal-foot">{footer}</footer> : null}
      </div>
    </div>,
    document.body,
  );
}

/* -------------------------------------------------------------- tiny helpers */

export function InlineCode({ children }: { children: React.ReactNode }) {
  return <code className="inline-code">{children}</code>;
}

export function MetaItem({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="meta-item">
      <span className="meta-label">{label}</span>
      <span className="meta-value">{children}</span>
    </div>
  );
}

export function Tag({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: Tone }) {
  return <span className={cx('tag', `tag-${tone}`)}>{children}</span>;
}

export function keyLabel(value: unknown): string {
  return titleCase(value) || '—';
}
