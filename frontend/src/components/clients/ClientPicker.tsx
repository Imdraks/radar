"use client";

import { useState } from "react";
import { skipToken, useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { searchClientDirectory, type ClientDirectoryEntry } from "@/lib/client-directory";
import { useDebounce } from "@/lib/performance";
import { useFeature, useSubscriptionStore } from "@/store/subscriptionStore";

interface ClientPickerProps {
  id: string;
  value: ClientDirectoryEntry | null;
  onChange: (client: ClientDirectoryEntry | null) => void;
  allowInternal?: boolean;
  disabled?: boolean;
}

const pageSize = 20;

export function ClientPicker({ id, value, onChange, allowInternal = false, disabled }: ClientPickerProps) {
  const workspaceId = useSubscriptionStore(state => state.subscription?.workspace_id);
  const canBrowse = useFeature("clients");
  const [term, setTerm] = useState("");
  const [page, setPage] = useState(0);
  const search = useDebounce(term.trim());
  const waitingForSearch = term.trim() !== search;
  const results = useQuery({
    queryKey: ["clients", workspaceId, "picker", search, page],
    queryFn: workspaceId === undefined ? skipToken : ({ signal }) => searchClientDirectory({
      workspaceId, search, skip: page * pageSize, limit: pageSize, signal,
    }),
    enabled: canBrowse && workspaceId !== undefined && !waitingForSearch,
  });

  if (!canBrowse) {
    return value ? <p className="text-sm break-words">Client lié · {value.name}</p> : null;
  }

  const clients = waitingForSearch ? [] : results.data?.items ?? [];
  const options = value && !clients.some(client => client.id === value.id) ? [value, ...clients] : clients;
  const busy = waitingForSearch || results.isPending;
  const inputStyle = "w-full rounded-lg border border-gray-300 px-3 py-2 focus:border-purple-500 focus:ring-2 focus:ring-purple-500";

  return (
    <div className="space-y-2">
      <label htmlFor={`${id}-search`} className="block text-sm font-medium text-gray-700">Rechercher un client</label>
      <Input
        id={`${id}-search`}
        type="search"
        value={term}
        maxLength={255}
        disabled={disabled}
        onKeyDown={event => {
          if (event.key === "Enter") event.preventDefault();
        }}
        onChange={event => {
          setTerm(event.target.value);
          setPage(0);
        }}
      />
      <label htmlFor={id} className="block text-sm font-medium text-gray-700">
        {allowInternal ? "Client (facultatif)" : "Client *"}
      </label>
      <select
        id={id}
        value={value?.id ?? ""}
        required={!allowInternal}
        disabled={disabled}
        className={inputStyle}
        onChange={event => onChange(options.find(client => String(client.id) === event.target.value) ?? null)}
      >
        <option value="" disabled={!allowInternal}>{allowInternal ? "Production interne" : "Sélectionner un client"}</option>
        {options.map(client => <option key={client.id} value={client.id}>{client.name}</option>)}
      </select>
      {busy && <p role="status" className="text-xs text-muted-foreground">Recherche des clients…</p>}
      {!busy && results.isError && (
        <div role="alert" className="space-y-1 text-sm text-destructive">
          <p>Impossible de rechercher les clients.</p>
          <Button type="button" size="sm" variant="outline" onClick={() => void results.refetch()}>Réessayer</Button>
        </div>
      )}
      {!busy && results.isSuccess && clients.length === 0 && (
        <p role="status" className="text-xs text-muted-foreground">Aucun client trouvé.</p>
      )}
      {!busy && (page > 0 || results.data?.has_more) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button type="button" size="sm" variant="outline" disabled={disabled || page === 0} onClick={() => setPage(page - 1)}>
            Page précédente
          </Button>
          <span className="text-xs text-muted-foreground">Page {page + 1}</span>
          <Button type="button" size="sm" variant="outline" disabled={disabled || !results.data?.has_more} onClick={() => setPage(page + 1)}>
            Page suivante
          </Button>
        </div>
      )}
    </div>
  );
}
