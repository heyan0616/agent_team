import { AlertTriangle, CheckCircle2, Info, XCircle } from 'lucide-react';
import type { ValidationResult } from '../api/types';
import { issueMessage } from '../lib/format';
import { cx } from '../lib/format';

/**
 * Renders a ValidationResult from POST /workflows/{id}/validate or
 * POST /hives/{id}/validate. Works whether issues arrive as strings or
 * structured {severity,message,target,node_id,path} objects.
 */
export default function ValidationPanel({ result, className }: { result: ValidationResult; className?: string }) {
  const errors = result.errors ?? [];
  const warnings = result.warnings ?? [];
  const valid = result.valid !== undefined ? Boolean(result.valid) && errors.length === 0 : errors.length === 0;

  return (
    <section
      className={cx('validation-panel', valid ? 'is-valid' : 'is-invalid', className)}
      role="status"
      aria-live="polite"
    >
      <div className="validation-head">
        <span className="validation-icon">
          {valid ? <CheckCircle2 size={18} aria-hidden="true" /> : <XCircle size={18} aria-hidden="true" />}
        </span>
        <div className="validation-title">
          <strong>{valid ? 'Validation passed' : 'Validation found issues'}</strong>
          <span>
            {valid
              ? warnings.length > 0
                ? `No blocking errors · ${warnings.length} ${warnings.length === 1 ? 'warning' : 'warnings'} to review`
                : 'No errors or warnings — this definition looks ready to run.'
              : `${errors.length} ${errors.length === 1 ? 'error' : 'errors'} · ${warnings.length} ${warnings.length === 1 ? 'warning' : 'warnings'}`}
          </span>
        </div>
      </div>
      {errors.length > 0 ? (
        <ul className="validation-list">
          {errors.map((issue, index) => (
            <li key={`error-${index}`} className="validation-item is-error">
              <AlertTriangle size={14} aria-hidden="true" />
              <span>{issueMessage(issue)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {warnings.length > 0 ? (
        <ul className="validation-list">
          {warnings.map((issue, index) => (
            <li key={`warning-${index}`} className="validation-item is-warning">
              <Info size={14} aria-hidden="true" />
              <span>{issueMessage(issue)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {valid && errors.length === 0 && warnings.length === 0 ? null : (
        <p className="validation-footnote">Validation checks the last saved version. Save again and re-validate after editing.</p>
      )}
    </section>
  );
}
