'use client';

import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useSubscriptionStore } from '@/store/subscriptionStore';

export interface ProductionEvent {
  id: number;
  name: string;
  venue: string | null;
  starts_at: string;
  ends_at: string;
  project_id: number;
  forecast_budget: number | string | null;
}

interface EventArtist {
  id: string;
  name: string;
}

export function useEventDetails(eventId: number | null) {
  const workspaceId = useSubscriptionStore(state => state.subscription?.workspace_id);
  return useQuery({
    queryKey: ['event', workspaceId, eventId],
    queryFn: async ({ signal }) =>
      (await api.get<{ event: ProductionEvent; artists: EventArtist[] }>(`/events/${eventId}`, { signal })).data,
    enabled: eventId !== null && workspaceId !== undefined,
  });
}

export function EventArtists({ artists }: { artists: EventArtist[] }) {
  if (!artists.length) return <p>Aucun artiste enregistré.</p>;

  return (
    <ul className="space-y-2">
      {artists.map(artist => (
        <li key={artist.id}>
          <Link className="break-words underline" href={`/discovery/${artist.id}`}>{artist.name}</Link>
        </li>
      ))}
    </ul>
  );
}
