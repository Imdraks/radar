/** Public contact uses the site's API proxy, without account/workspace state. */
const unavailable = 'Le service de contact est temporairement indisponible. Vos informations restent sur cette page ; réessayez ou utilisez le contact des mentions légales.';
const submissionConflict = 'La référence d’envoi correspond à une autre demande. Ouvrez un nouveau formulaire pour envoyer une nouvelle demande.';

export async function submitContactMessage(payload: string, key: string) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 35000);
  try {
    const response = await fetch('/api/v1/contact', {
      method: 'POST',
      credentials: 'omit',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
      body: payload, signal: controller.signal,
    });
    const result = await response.json().catch(() => null);
    if (response.ok && result?.status === 'ok') return;
    if (response.status === 409) throw new Error(submissionConflict);
    if (response.status === 422) throw new Error('Vérifiez le format de vos informations, notamment votre adresse e-mail. Votre demande reste sur cette page.');
    if (response.status === 429) throw new Error('Trop de tentatives rapprochées. Patientez avant de réessayer ; vos informations sont conservées sur cette page.');
    const reference = result?.detail?.code === 'CONTACT_UNAVAILABLE' && /^[a-f0-9]{12}$/.test(result?.detail?.reference || '') ? ` Référence : ${result.detail.reference}.` : '';
    throw new Error(unavailable + reference);
  } catch (failure) {
    if (failure instanceof Error && (failure.message === submissionConflict || failure.message.startsWith(unavailable) || failure.message.startsWith('Vérifiez le format') || failure.message.startsWith('Trop de tentatives'))) throw failure;
    throw new Error('La connexion au service de contact a échoué ou a expiré. Vos informations restent sur cette page ; vérifiez votre connexion puis réessayez.');
  } finally { clearTimeout(timeout); }
}
