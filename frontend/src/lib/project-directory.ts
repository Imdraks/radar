import { workspaceFetch } from "@/lib/workspace-fetch";

export interface ProjectDirectoryEntry {
  id: number;
  name: string;
  client_name?: string | null;
}

interface ProjectDirectoryRequest {
  workspaceId: number;
  search: string;
  skip: number;
  limit: number;
  status?: string | null;
  signal?: AbortSignal;
}

export async function searchProjectDirectory<T extends ProjectDirectoryEntry = ProjectDirectoryEntry>({
  workspaceId, search, skip, limit, status, signal,
}: ProjectDirectoryRequest): Promise<{ items: T[]; total: number }> {
  const response = await workspaceFetch(`/api/v1/agency/projects/search?workspace_id=${workspaceId}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${localStorage.getItem("access_token")}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ search, skip, limit, status }),
    signal,
  });
  if (!response.ok) throw new Error("Impossible de rechercher les projets.");
  return response.json();
}
