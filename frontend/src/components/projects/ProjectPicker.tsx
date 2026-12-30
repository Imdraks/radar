"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useDebounce } from "@/lib/performance";
import { searchProjectDirectory, type ProjectDirectoryEntry } from "@/lib/project-directory";

interface ProjectPickerProps {
  id: string;
  workspaceId: number;
  value: ProjectDirectoryEntry | null;
  onChange: (project: ProjectDirectoryEntry | null) => void;
  optional?: boolean;
  disabled?: boolean;
}

const pageSize = 20;

export function ProjectPicker({ id, workspaceId, value, onChange, optional = false, disabled }: ProjectPickerProps) {
  const [term, setTerm] = useState("");
  const [page, setPage] = useState(0);
  const search = useDebounce(term.trim());
  const waitingForSearch = search !== term.trim();
  const results = useQuery({
    queryKey: ["project-directory", workspaceId, "picker", search, page],
    queryFn: ({ signal }) => searchProjectDirectory({
      workspaceId, search, skip: page * pageSize, limit: pageSize, signal,
    }),
    enabled: !waitingForSearch,
  });
  const projects = waitingForSearch ? [] : results.data?.items ?? [];
  const options = value && !projects.some(project => project.id === value.id) ? [value, ...projects] : projects;
  const busy = waitingForSearch || results.isPending;
  const hasNext = (page + 1) * pageSize < (results.data?.total ?? 0);

  return (
    <div className="space-y-2">
      <label htmlFor={`${id}-search`} className="block text-sm font-medium">Rechercher un projet</label>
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
      <label htmlFor={id} className="block text-sm font-medium">{optional ? 'Projet (facultatif)' : 'Projet *'}</label>
      <select
        id={id}
        className="w-full rounded-lg border bg-background px-3 py-2"
        value={value?.id ?? ""}
        required={!optional}
        disabled={disabled}
        onChange={event => onChange(options.find(project => String(project.id) === event.target.value) ?? null)}
      >
        <option value="" disabled={!optional}>{optional ? 'Aucun projet' : 'Sélectionner un projet'}</option>
        {options.map(project => (
          <option key={project.id} value={project.id}>
            {project.client_name ? `${project.name} · ${project.client_name}` : project.name}
          </option>
        ))}
      </select>
      {busy && <p role="status" className="text-xs text-muted-foreground">Recherche des projets…</p>}
      {!busy && results.isError && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
          Impossible de rechercher les projets.
          <Button type="button" size="sm" variant="outline" onClick={() => void results.refetch()}>Réessayer</Button>
        </div>
      )}
      {!busy && results.isSuccess && projects.length === 0 && (
        <p role="status" className="text-xs text-muted-foreground">Aucun projet trouvé.</p>
      )}
      {!busy && (page > 0 || hasNext) && (
        <nav className="flex flex-wrap items-center justify-between gap-2" aria-label="Pagination des projets">
          <Button type="button" size="sm" variant="outline" disabled={disabled || page === 0} onClick={() => setPage(page - 1)}>
            Page précédente
          </Button>
          <span className="text-xs text-muted-foreground">Page {page + 1}</span>
          <Button type="button" size="sm" variant="outline" disabled={disabled || !hasNext} onClick={() => setPage(page + 1)}>
            Page suivante
          </Button>
        </nav>
      )}
    </div>
  );
}
