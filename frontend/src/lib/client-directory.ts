import { workspaceFetch } from "@/lib/workspace-fetch";

export interface ClientDirectoryEntry {
  id: number;
  name: string;
}

interface ClientDirectoryRequest {
  workspaceId: number;
  search: string;
  skip: number;
  limit: number;
  signal?: AbortSignal;
}

export async function searchClientDirectory<T extends ClientDirectoryEntry = ClientDirectoryEntry>({
  workspaceId, search, skip, limit, signal,
}: ClientDirectoryRequest): Promise<{ items: T[]; has_more: boolean }> {
  const res = await workspaceFetch(`/api/v1/agency/clients/search?workspace_id=${workspaceId}`, {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${localStorage.getItem("access_token")}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ search, skip, limit }),
    signal,
  });
  if (!res.ok) throw new Error("Impossible de charger les clients.");
  return res.json();
}
