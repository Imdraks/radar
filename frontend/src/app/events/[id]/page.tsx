'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { AppLayout, ProtectedRoute } from '@/components/layout';
import { EventArtists, useEventDetails } from '@/components/EventDetails';
import { EventExpenses } from '@/components/EventExpenses';
import { formatDateTime } from '@/lib/utils';

const budgetFormat = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' });

function EventContent() {
  const { id } = useParams<{ id: string }>();
  const parsedId = Number(id);
  const eventId = /^[1-9]\d*$/.test(id) && Number.isSafeInteger(parsedId) ? parsedId : null;
  const { data: detail, isError, isPending, refetch } = useEventDetails(eventId);

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Link href="/events" className="text-sm text-primary underline">Tous les événements</Link>
      {eventId === null ? (
        <p role="alert">Événement introuvable.</p>
      ) : isError ? (
        <div className="space-y-3">
          <p role="alert">Impossible de charger cet événement.</p>
          <button type="button" className="underline" onClick={() => void refetch()}>Réessayer</button>
        </div>
      ) : isPending ? (
        <p role="status">Chargement de l’événement…</p>
      ) : detail && (
        <>
          <header className="space-y-3 rounded-2xl border bg-card p-5 sm:p-6">
            <h1 className="break-words text-3xl font-semibold">{detail.event.name}</h1>
            <p className="break-words">{detail.event.venue || 'Lieu à définir'}</p>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-muted-foreground">Début</dt>
                <dd>{formatDateTime(new Date(detail.event.starts_at + 'Z'))}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Fin</dt>
                <dd>{formatDateTime(new Date(detail.event.ends_at + 'Z'))}</dd>
              </div>
              {detail.event.forecast_budget != null && (
                <div>
                  <dt className="text-muted-foreground">Budget prévisionnel</dt>
                  <dd>{budgetFormat.format(Number(detail.event.forecast_budget))}</dd>
                </div>
              )}
            </dl>
            <Link href={`/projects/${detail.event.project_id}`} className="inline-block text-primary underline">
              Production, documents et tâches
            </Link>
          </header>
          <section className="space-y-3 rounded-2xl border bg-card p-5 sm:p-6">
            <h2 className="text-lg font-semibold">Artistes</h2>
            <EventArtists artists={detail.artists} />
          </section>
          <section className="rounded-2xl border bg-card p-5 sm:p-6">
            <EventExpenses eventId={detail.event.id} />
          </section>
        </>
      )}
    </div>
  );
}

export default function EventPage() {
  return <ProtectedRoute><AppLayout><EventContent /></AppLayout></ProtectedRoute>;
}
