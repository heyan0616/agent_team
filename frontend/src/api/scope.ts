/** Persistent Tenant/App execution scope sent with every API call.
 *
 * The backend validates both ids against the signed-in principal on every
 * request; these values only select the scope and are never a trust boundary.
 * `null` means "general" — the shared template catalog with legacy behaviour.
 */
export interface ActiveScope {
  tenant_id: string;
  app_id: string;
}

export const SCOPE_STORAGE_KEY = 'nexus.app.scope';

function readStoredScope(): ActiveScope | null {
  try {
    const raw = window.localStorage.getItem(SCOPE_STORAGE_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<ActiveScope>;
    if (typeof value.tenant_id === 'string' && typeof value.app_id === 'string' && value.tenant_id && value.app_id) {
      return { tenant_id: value.tenant_id, app_id: value.app_id };
    }
  } catch {
    /* corrupt storage is treated as general scope */
  }
  return null;
}

let currentScope: ActiveScope | null = typeof window === 'undefined' ? null : readStoredScope();

export function getActiveScope(): ActiveScope | null {
  return currentScope;
}

export function setActiveScope(scope: ActiveScope | null): void {
  currentScope = scope;
  try {
    if (scope) window.localStorage.setItem(SCOPE_STORAGE_KEY, JSON.stringify(scope));
    else window.localStorage.removeItem(SCOPE_STORAGE_KEY);
  } catch {
    /* private mode: the in-memory scope still applies until reload */
  }
}

export function scopeHeaders(): Record<string, string> {
  return currentScope
    ? { 'X-Tenant-Id': currentScope.tenant_id, 'X-App-Id': currentScope.app_id }
    : {};
}

export function scopeQuery(): Record<string, string> {
  return currentScope ? { tenant_id: currentScope.tenant_id, app_id: currentScope.app_id } : {};
}
