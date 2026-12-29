'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/button';
import { personalRightsLabels } from '@/lib/privacy-api';

export function PublicRightsForm({ noticeVersion }: { noticeVersion: string }) {
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [receipt, setReceipt] = useState<number | null>(null);
  const submitting = useRef(false);
  const attempt = useRef<{ payload: string; key: string } | null>(null);
  const confirmation = useRef<HTMLParagraphElement>(null);

  useEffect(() => setReady(true), []);
  useEffect(() => {
    if (receipt !== null) confirmation.current?.focus();
  }, [receipt]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    const form = new FormData(event.currentTarget);
    submitting.current = true;
    setBusy(true);
    setError('');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 35000);
    try {
      const payload = JSON.stringify({
        email: String(form.get('email') ?? '').trim(),
        kind: form.get('kind'),
        details: String(form.get('details') ?? '').trim(),
        privacy_notice_version: noticeVersion,
      });
      if (attempt.current?.payload !== payload) attempt.current = { payload, key: crypto.randomUUID() };

      const response = await fetch('/api/v1/privacy/public-requests', {
        method: 'POST',
        credentials: 'omit',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': attempt.current.key },
        signal: controller.signal,
        body: payload,
      });
      if (response.status === 422) {
        setError('Vérifiez votre adresse e-mail et les informations saisies.');
        return;
      }
      if (response.status === 429) {
        setError('Trop de tentatives rapprochées. Patientez avant de réessayer.');
        return;
      }
      if (response.status === 409) {
        attempt.current = null;
        setError('La référence d’envoi correspond à d’autres informations. Vérifiez le formulaire avant de réessayer.');
        return;
      }
      if (!response.ok) throw new Error();
      const body = await response.json();
      if (!Number.isSafeInteger(body?.id) || body.id <= 0) throw new Error();
      attempt.current = null;
      setReceipt(body.id);
    } catch {
      setError('La réception de votre demande n’a pas pu être confirmée. Réessayez avec les mêmes informations depuis ce formulaire pour obtenir son numéro.');
    } finally {
      clearTimeout(timeout);
      submitting.current = false;
      setBusy(false);
    }
  }

  if (receipt !== null) return <p ref={confirmation} tabIndex={-1} role="status" className="rounded-lg border p-4">
    <strong>Demande enregistrée. Référence n°{receipt}.</strong> Conservez cette référence pour vos échanges avec Radar.
  </p>;

  const fieldClass = 'mt-1 block w-full rounded-lg border bg-white p-2 text-sm text-slate-950';

  return <form method="post" onSubmit={submit} aria-labelledby="public-rights-title" aria-describedby="public-rights-instructions" className="space-y-4">
    <noscript><p>Activez JavaScript pour envoyer la demande depuis ce formulaire.</p></noscript>
    <fieldset disabled={!ready || busy} className="space-y-4">
      <label className="block font-medium">Adresse e-mail de réponse
        <input type="email" name="email" autoComplete="email" required maxLength={254} className={fieldClass} />
      </label>
      <label className="block font-medium">Droit à exercer
        <select name="kind" className={fieldClass}>
          {Object.entries(personalRightsLabels).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}
        </select>
      </label>
      <label className="block font-medium">Précisions facultatives
        <textarea name="details" rows={4} maxLength={3000} className={fieldClass} />
      </label>
      <Button type="submit">{busy ? 'Envoi en cours…' : 'Envoyer la demande'}</Button>
    </fieldset>
    {error && <p role="alert" className="text-sm font-medium text-red-700">{error}</p>}
  </form>;
}
