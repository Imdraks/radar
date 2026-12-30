'use client';

import { useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import Link from 'next/link';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { AppLayout, ProtectedRoute } from '@/components/layout';
import { RightsPagination } from '@/components/legal/RightsPagination';
import { api } from '@/lib/api';
import { fetchRightsPage, privacyFetch, requestStatus, rightsLabels } from '@/lib/privacy-api';
import { useAuthStore } from '@/store/auth';
import { selectedWorkspace } from '@/store/subscriptionStore';

type AccountWorkspace = { id: number; name: string; can_manage_data: boolean };
type RetentionRow = { dataset: string; label: string; count: number; oldest_record_at: string | null };
const commercialKinds = new Set(['cancellation', 'switching']);

function subscribeToWorkspace(listener: () => void) {
  window.addEventListener('storage', listener);
  window.addEventListener('workspace-changed', listener);
  return () => {
    window.removeEventListener('storage', listener);
    window.removeEventListener('workspace-changed', listener);
  };
}

async function downloadPrivacyFile(path: string, filename: string) {
  const response = await privacyFetch(path);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

function RequestForm({ workspace, userId, onSaved }: { workspace?: AccountWorkspace; userId?: number; onSaved: () => void }) {
  const cache = useQueryClient();
  const [scope, setScope] = useState<'personal' | 'workspace'>('personal');
  const [kind, setKind] = useState('access');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const submitting = useRef(false);
  const attempt = useRef<{ path: string; body: string; key: string } | null>(null);
  const workspaceRequest = scope === 'workspace';
  const workspaceUnavailable = workspaceRequest && !workspace;

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (workspaceUnavailable || submitting.current) return;
    const element = event.currentTarget;
    const details = String(new FormData(element).get('details') ?? '').trim();
    const path = workspaceRequest && workspace ? 'requests?workspace_id=' + workspace.id : 'requests';
    const body = JSON.stringify({ kind, scope, details });
    const retryMessage = 'La réception n’a pas pu être confirmée. Réessayez avec les mêmes informations pour retrouver la référence de votre demande.';
    submitting.current = true;
    setBusy(true);
    setMessage('');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 35000);
    try {
      if (attempt.current?.path !== path || attempt.current.body !== body) {
        attempt.current = { path, body, key: crypto.randomUUID() };
      }
      const result = await (await privacyFetch(path, {
        method: 'POST',
        headers: { 'Idempotency-Key': attempt.current.key },
        signal: controller.signal,
        body,
      })).json();
      if (!Number.isSafeInteger(result?.id) || result.id <= 0) throw new Error(retryMessage);
      attempt.current = null;
      setMessage('Demande n°' + result.id + ' enregistrée. Vous pourrez consulter ici la réponse de l’opérateur.');
      element.reset();
      setScope('personal');
      setKind('access');
      onSaved();
      await cache.invalidateQueries({ queryKey: ['privacy-requests', userId] });
    } catch (error) {
      setMessage(error instanceof TypeError || error instanceof SyntaxError || controller.signal.aborted
        ? retryMessage
        : (error as Error).message);
    } finally {
      clearTimeout(timeout);
      submitting.current = false;
      setBusy(false);
    }
  };

  return <form className="space-y-4 rounded-2xl border bg-card p-6" onSubmit={submit}>
    <h2 className="text-lg font-semibold">Nouvelle demande</h2>
    {(workspace || workspaceUnavailable) && <div className="text-sm">
      <label htmlFor="rights-scope">Périmètre</label>
      <select id="rights-scope" name="scope" value={scope} onChange={event => {
        const next = event.target.value === 'workspace' ? 'workspace' : 'personal';
        if (next === 'personal' && commercialKinds.has(kind)) setKind('access');
        setScope(next);
      }} className="mt-2 block w-full rounded-lg border bg-background p-3">
        <option value="personal">Mes données personnelles</option>
        <option value="workspace" disabled={!workspace}>{workspace?.name || 'Espace indisponible'}</option>
      </select>
    </div>}
    <div className="text-sm">
      <label htmlFor="rights-kind">Objet</label>
      <select id="rights-kind" name="kind" value={kind} onChange={event => setKind(event.target.value)} className="mt-2 block w-full rounded-lg border bg-background p-3">
        {Object.entries(rightsLabels)
          .filter(([key]) => workspaceRequest || !commercialKinds.has(key))
          .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select>
    </div>
    <label className="block text-sm">Précisions facultatives
      <textarea name="details" maxLength={3000} rows={4} className="mt-2 block w-full rounded-lg border bg-background p-3" aria-describedby="rights-data-warning" />
    </label>
    <p id="rights-data-warning" className="text-xs text-muted-foreground">Ne joignez ni pièce d’identité, ni mot de passe, ni secret d’intégration. Une vérification proportionnée ne sera demandée qu’en cas de doute raisonnable.</p>
    <button disabled={busy || workspaceUnavailable} className="rounded-lg bg-violet-700 px-4 py-2 text-white disabled:opacity-50">Enregistrer la demande</button>
    {message && <p role="status" className="rounded-lg border p-3 text-sm">{message}</p>}
  </form>;
}

function Content() {
  const user = useAuthStore(state => state.user);
  const workspaceId = useSyncExternalStore(subscribeToWorkspace, selectedWorkspace, () => undefined);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [page, setPage] = useState(0);
  const [inventory, setInventory] = useState<{ workspaceId: number; rows: RetentionRow[] } | null>(null);
  const { data: workspaces } = useQuery<AccountWorkspace[]>({
    queryKey: ['account-workspace-data-access', user?.id],
    queryFn: async () => (await api.get('/auth/account/workspaces')).data,
    enabled: Boolean(user),
  });
  const workspace = workspaces?.find(space => space.id === workspaceId && space.can_manage_data);
  const canChooseManagedWorkspace = workspaces?.some(space => space.can_manage_data);
  const { data, isLoading, isError } = useQuery({
    queryKey: ['privacy-requests', user?.id, page],
    queryFn: ({ signal }) => fetchRightsPage('requests', page, signal),
    enabled: !!user,
  });

  async function runDataAction(action: () => Promise<void>) {
    setBusy(true);
    setMessage('');
    try {
      await action();
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="mx-auto max-w-4xl space-y-7">
    <h1 className="text-3xl font-semibold">Données et droits</h1>
    <p className="text-sm leading-7 text-muted-foreground">Déposez une demande concernant vos données. Son enregistrement ne supprime pas automatiquement les données. Les droits restent accessibles indépendamment de l’abonnement.</p>
    <div className="flex flex-wrap gap-4">
      <Link className="text-violet-700 underline" href="/privacy">Politique de confidentialité</Link>
      <Link className="text-violet-700 underline" href="/reversibility">Périmètre de réversibilité</Link>
      {user?.is_superuser && <Link className="underline" href="/admin/privacy-requests">Traiter les demandes de droits</Link>}
    </div>
    <section className="space-y-3">
      <button type="button" disabled={busy} className="rounded-lg border bg-card px-4 py-2" onClick={() => runDataAction(() => downloadPrivacyFile('account-export', 'radar-account.json'))}>Exporter mes données de compte (JSON)</button>
      <p className="text-xs text-muted-foreground">Export partiel de l’identité du compte et de ses demandes. Les mots de passe et les données des autres membres en sont exclus.</p>
    </section>
    <RequestForm key={workspaceId ?? 'no-workspace'} workspace={workspace} userId={user?.id} onSaved={() => setPage(0)} />
    {workspace && <section className="space-y-3 rounded-xl border bg-card p-5">
      <h2 className="font-semibold">Restitution des données du workspace</h2>
      <p className="text-sm font-medium">{workspace.name}</p>
      <p className="text-sm text-muted-foreground">L’archive contient les données métier de cet espace en JSON, un manifeste et des empreintes. Les fichiers externes sont référencés, sans copie de leur contenu.</p>
      <button type="button" disabled={busy} className="rounded-lg border px-4 py-2 text-sm" onClick={() => runDataAction(() =>
        downloadPrivacyFile('workspace-export?workspace_id=' + workspace.id, 'radar-workspace-' + workspace.id + '.zip')
      )}>Télécharger l’archive métier du workspace</button>
      <button type="button" disabled={busy} className="block rounded-lg border px-4 py-2 text-sm" onClick={() => runDataAction(async () => {
        const result = await (await privacyFetch('retention-inventory?workspace_id=' + workspace.id)).json();
        setInventory({ workspaceId: workspace.id, rows: result.datasets });
      })}>Consulter l’inventaire de conservation</button>
      {inventory?.workspaceId === workspace.id && <div className="space-y-2 text-sm">
        <p>L’ancienneté seule ne suffit pas à décider d’un effacement.</p>
        {inventory.rows.map(row => {
          const oldest = row.oldest_record_at
            ? new Date(row.oldest_record_at + 'Z').toLocaleDateString('fr-FR')
            : 'date indisponible';
          return <p key={row.dataset}>{row.label} : {row.count}{row.count > 0 && <> · plus ancien : {oldest}</>}</p>;
        })}
      </div>}
      <Link className="block text-sm underline" href="/settings/contracts">Contrats et réversibilité acceptés</Link>
    </section>}
    {!workspace && canChooseManagedWorkspace && <Link className="text-sm text-violet-700 underline" href="/account/workspaces">Ouvrir un espace que j’administre</Link>}
    {message && <p role="status" className="rounded-lg border p-3 text-sm">{message}</p>}
    <section className="space-y-4">
      <h2 className="text-lg font-semibold">Mes demandes</h2>
      {isLoading ? <p>Chargement…</p> : isError ? <p role="alert">Impossible de charger vos demandes.</p> : !data?.items.length ? <p>{page > 0 ? 'Aucune demande sur cette page.' : 'Aucune demande enregistrée.'}</p> : data.items.map(row =>
        <article key={row.id} className="space-y-2 rounded-xl border bg-card p-5">
          <h3 className="font-medium">N°{row.id} · {rightsLabels[row.kind] || row.kind} · {requestStatus[row.status] || row.status}</h3>
          <p className="text-xs text-muted-foreground">Reçue le {new Date(row.created_at + 'Z').toLocaleDateString('fr-FR')} · échéance de suivi : {new Date(row.response_due_at + 'Z').toLocaleDateString('fr-FR')}</p>
          <p className="whitespace-pre-wrap text-sm">{row.details}</p>
          {row.response && <p className="whitespace-pre-wrap rounded-lg bg-violet-50 p-3 text-sm text-violet-950">{row.response}</p>}
        </article>
      )}
      <RightsPagination page={page} hasMore={data?.hasMore ?? false} disabled={isLoading} onPageChange={setPage} />
    </section>
  </div>;
}

export default function Page() {
  return <ProtectedRoute><AppLayout><Content /></AppLayout></ProtectedRoute>;
}
