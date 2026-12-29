import type { User } from './types';

export const privacySettingsPath = '/settings/privacy';
export const privacyIntentQuery = '?intent=privacy';
const ssoPrivacyIntentKey = 'radar-sso-privacy-intent';

export function requestsPrivacy(params: Pick<URLSearchParams, 'get'>) {
  return params.get('intent') === 'privacy';
}

export function rememberSsoPrivacyIntent(requested: boolean) {
  try {
    if (requested) sessionStorage.setItem(ssoPrivacyIntentKey, 'true');
    else sessionStorage.removeItem(ssoPrivacyIntentKey);
  } catch { /* The OAuth flow can continue if browser storage is unavailable. */ }
}

export function consumeSsoPrivacyIntent() {
  try {
    const requested = sessionStorage.getItem(ssoPrivacyIntentKey) === 'true';
    sessionStorage.removeItem(ssoPrivacyIntentKey);
    return requested;
  } catch {
    return false;
  }
}

export function loginDestination(user: User | null, privacyRequested = false) {
  if (user?.must_change_password || user?.security_setup_pending) {
    return '/account/setup' + (privacyRequested ? privacyIntentQuery : '');
  }
  if (user && privacyRequested) return privacySettingsPath;
  if (user?.is_collaborator) return '/account/workspaces';
  return user?.is_superuser ? '/admin' : '/account/entry';
}
