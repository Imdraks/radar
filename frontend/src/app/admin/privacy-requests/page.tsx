'use client';

import { useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ProtectedRoute, AdminLayout } from '@/components/layout';
import { RightsPagination } from '@/components/legal/RightsPagination';
import { Button } from '@/components/ui/button';
import { useAuthStore } from '@/store/auth';
import { fetchRightsPage, privacyFetch, requestStatus, rightsLabels, type RightsRequest } from '@/lib/privacy-api';

type OperatorRequest = RightsRequest & { user_id: number | null; requester_email?: string | null };

const pendingStatus = 'pending';

function Content() {
  const user = useAuthStore(state => state.user);
  const cache = useQueryClient();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(pendingStatus);
  const [page, setPage] = useState(0);
  const [caseInput, setCaseInput] = useState('');
  const [caseNumber, setCaseNumber] = useState<number>();
  const listKey = ['privacy-admin', user?.id];
  const { data, isError, isLoading } = useQuery({
    queryKey: [...listKey, status, page, caseNumber],
    queryFn: ({ signal }) => fetchRightsPage<OperatorRequest>(
      'admin/requests', page, signal, status === pendingStatus ? undefined : status, caseNumber,
    ),
    enabled: user?.is_superuser === true,
  });

  async function respond(event: FormEvent<HTMLFormElement>, id: number) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    setBusy(true);
    setMessage('');
    try {
      await privacyFetch('admin/requests/' + id + '/respond', {
        method: 'POST',
        body: JSON.stringify({ status: form.get('status'), response: form.get('response'), reference: form.get('reference') }),
      });
      setMessage('Réponse et trace opérateur enregistrées.');
      element.reset();
      await cache.invalidateQueries({ queryKey: listKey });
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!user?.is_superuser) return <p>Accès réservé à l’opérateur de plateforme.</p>;

  return <div className="mx-auto max-w-[1440px] space-y-6 px-4 pt-4 pb-16 sm:px-8 sm:pt-8">
    <h1 className="text-2xl font-semibold">Demandes de droits et de réversibilité</h1>
    <p className="text-sm">Les demandes sont triées par échéance de suivi. Pour un dépôt sans compte, contactez la personne par un canal adapté après les vérifications nécessaires, puis tracez le traitement ici. Une éventuelle prolongation doit être motivée et notifiée dans le délai légal applicable.</p>
    <form className="max-w-md space-y-2 text-sm" onSubmit={event => {
      event.preventDefault();
      const number = Number(caseInput);
      if (!Number.isInteger(number) || number < 1 || number > 2147483647) return;
      setCaseNumber(number);
      setStatus(pendingStatus);
      setPage(0);
      setMessage('');
    }}>
      <label htmlFor="rights-case-number" className="block">Numéro de dossier</label>
      <div className="flex flex-wrap gap-2">
        <input id="rights-case-number" type="number" min={1} max={2147483647} required value={caseInput} onChange={event => setCaseInput(event.target.value)} className="min-w-24 flex-1 rounded border bg-background p-2" />
        <Button type="submit" variant="outline" disabled={busy}>Rechercher</Button>
        {caseNumber !== undefined && <Button type="button" variant="ghost" disabled={busy} onClick={() => {
          setCaseNumber(undefined);
          setCaseInput('');
          setPage(0);
          setMessage('');
        }}>Retour à la file</Button>}
      </div>
    </form>
    {caseNumber === undefined && <div className="max-w-xs space-y-2 text-sm">
      <label htmlFor="rights-list-status">Statut des demandes</label>
      <select id="rights-list-status" value={status} disabled={busy} onChange={event => {
        setStatus(event.target.value);
        setPage(0);
        setMessage('');
      }} className="block w-full rounded border bg-background p-2">
        <option value={pendingStatus}>À traiter</option>
        <option value="received">Reçues</option>
        <option value="in_progress">En cours</option>
        <option value="answered">Réponses disponibles</option>
        <option value="refused">Refus motivés</option>
      </select>
    </div>}
    {message && <p role="status">{message}</p>}
    {isLoading ? <p>Chargement…</p> : isError ? <p role="alert">Demandes indisponibles.</p> : !data?.items.length ? <p>{caseNumber !== undefined ? 'Dossier introuvable.' : page > 0 ? 'Aucune demande sur cette page.' : 'Aucune demande pour ce statut.'}</p> : data.items.map(row => {
      const open = row.status === 'received' || row.status === 'in_progress';
      const external = Boolean(row.requester_email);
      const due = new Date(row.response_due_at + 'Z');
      const scopeLabel = row.scope === 'workspace'
        ? (row.workspace_id === null ? 'espace indisponible' : 'espace ' + row.workspace_id)
        : 'périmètre personnel';
      return <article className="space-y-3 rounded-xl border bg-card p-5" key={row.id}>
        <h2 className="font-semibold">
          N°{row.id} · {rightsLabels[row.kind] || row.kind} · {external ? 'dépôt sans compte' : row.user_id === null ? 'compte indisponible' : 'utilisateur ' + row.user_id} · {scopeLabel}
        </h2>
        <p className="text-sm">
          {external && row.status === 'answered' ? 'Réponse tracée' : requestStatus[row.status] || row.status} · échéance de suivi <time dateTime={row.response_due_at}>{due.toLocaleDateString('fr-FR')}</time>
        </p>
        {open && due.getTime() < Date.now() && <p className="text-sm font-medium text-red-700 dark:text-red-300">Échéance de suivi dépassée</p>}
        {external && <p className="break-all text-sm">Adresse déclarée · {row.requester_email}</p>}
        <p className="whitespace-pre-wrap text-sm">{row.details}</p>
        {row.response && <p className="whitespace-pre-wrap text-sm">{row.response}</p>}
        {open && <form className="space-y-3" onSubmit={event => respond(event, row.id)}>
          <div className="text-sm">
            <label htmlFor={'rights-status-' + row.id}>Statut</label>
            <select id={'rights-status-' + row.id} name="status" className="block w-full rounded border bg-background p-2">
              <option value="in_progress">En cours</option>
              <option value="answered">{external ? 'Réponse traitée hors de Radar' : 'Réponse disponible'}</option>
              <option value="refused">Refus motivé</option>
            </select>
          </div>
          <label className="block text-sm">{external ? 'Note interne de traitement' : 'Réponse visible par le demandeur'}
            <textarea required minLength={10} maxLength={5000} name="response" className="block w-full rounded border bg-background p-2" />
          </label>
          <label className="block text-sm">Référence interne de traitement
            <input required minLength={3} maxLength={150} name="reference" className="block w-full rounded border bg-background p-2" />
          </label>
          <button disabled={busy} className="rounded bg-violet-700 px-4 py-2 text-white">{external ? 'Enregistrer la trace de traitement' : 'Enregistrer la réponse'}</button>
        </form>}
      </article>;
    })}
    <RightsPagination page={page} hasMore={data?.hasMore ?? false} disabled={busy || isLoading} onPageChange={next => {
      setPage(next);
      setMessage('');
    }} />
  </div>;
}

export default function Page() {
  return <ProtectedRoute><AdminLayout><Content /></AdminLayout></ProtectedRoute>;
}
