"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api, googleCalendarApi, googleWorkspaceApi } from "@/lib/api";

export type GoogleProvider = "drive" | "calendar";
export type GoogleFeedback = "granted" | "denied" | "failed";

type Authorization = {
  id: GoogleProvider;
  state: "not_configured" | "not_connected" | "authorization_present" | "authorization_expired" | "unknown";
  configured: boolean;
  authorization_stored: boolean;
};

const providers = {
  drive: {
    name: "Google Drive",
    description: "Utilisez Drive, Docs et Sheets pour les dossiers et documents de production.",
    start: (workspaceId: number) => googleWorkspaceApi.getGoogleAuthUrl("/workspace/settings?tab=google", workspaceId),
    disconnect: googleWorkspaceApi.disconnectGoogle,
  },
  calendar: {
    name: "Google Calendar",
    description: "Retrouvez vos événements Google dans le calendrier des échéances.",
    start: googleCalendarApi.getAuthUrl,
    disconnect: googleCalendarApi.disconnect,
  },
};

const labels: Record<Authorization["state"], string> = {
  not_configured: "Configuration requise sur le serveur",
  not_connected: "Aucune autorisation enregistrée",
  authorization_present: "Autorisation enregistrée · accès à vérifier",
  authorization_expired: "Jeton d’accès expiré · reconnexion possible",
  unknown: "État de l’autorisation indisponible",
};

export function GoogleConnection({ provider, workspaceId, feedback }: {
  provider: GoogleProvider;
  workspaceId: number;
  feedback?: GoogleFeedback;
}) {
  const config = providers[provider];
  const cache = useQueryClient();
  const key = ["integration-status", workspaceId];
  const overview = useQuery({
    queryKey: [...key, "connections"],
    queryFn: async ({ signal }) => {
      const { data } = await api.get<{ providers: Authorization[] }>("/integrations/status", {
        signal,
        params: { workspace_id: workspaceId, include_observations: false },
      });
      return data.providers;
    },
    retry: false,
  });
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState("");
  const [showFeedback, setShowFeedback] = useState(true);
  const [disconnected, setDisconnected] = useState(false);
  const authorization = overview.data?.find(item => item.id === provider);
  const state = authorization?.state ?? "unknown";
  const canConnect = !overview.isError && state !== "unknown" && authorization?.configured;

  const connect = async () => {
    if (pending || !canConnect) return;
    setPending(true);
    setActionError("");
    setShowFeedback(false);
    setDisconnected(false);
    try {
      window.location.assign(await config.start(workspaceId));
    } catch {
      setActionError(`Impossible de démarrer la connexion à ${config.name}. Réessayez.`);
      setPending(false);
    }
  };

  const disconnect = async () => {
    if (pending || !authorization?.authorization_stored) return;
    setPending(true);
    setActionError("");
    setShowFeedback(false);
    try {
      await config.disconnect();
      await cache.invalidateQueries({ queryKey: key });
      if (provider === "calendar") {
        await cache.invalidateQueries({ queryKey: ["google-calendar-status"] });
        cache.removeQueries({ queryKey: ["google-calendar-events"] });
      }
      setDisconnected(true);
    } catch {
      setActionError(`Impossible de retirer l’autorisation ${config.name} de Radar. Réessayez.`);
    } finally {
      setPending(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>{config.name}</CardTitle>
        <CardDescription>{config.description} Cette autorisation appartient à votre compte.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <p role="status" className="font-medium">
          {overview.isPending ? "Vérification de l’autorisation…" : labels[state]}
        </p>
        {showFeedback && feedback === "denied" && (
          <p role="status" className="text-sm">Vous avez refusé l’autorisation dans Google.</p>
        )}
        {showFeedback && feedback === "failed" && (
          <p role="alert" className="text-sm text-destructive">L’autorisation Google n’a pas pu être enregistrée.</p>
        )}
        {showFeedback && feedback === "granted" && !overview.isPending && state !== "authorization_present" && (
          <p role="alert" className="text-sm text-destructive">Radar ne confirme pas l’enregistrement de cette autorisation.</p>
        )}
        {disconnected && <p role="status" className="text-sm">Autorisation retirée de Radar.</p>}
        {actionError && <p role="alert" className="text-sm text-destructive">{actionError}</p>}
        {authorization?.authorization_stored && !authorization.configured && (
          <p className="text-sm text-muted-foreground">La configuration Google du serveur est incomplète.</p>
        )}
        <div className="flex flex-wrap gap-2">
          {canConnect && (
            <Button type="button" onClick={connect} disabled={pending}>
              {authorization.authorization_stored ? "Reconnecter" : "Connecter"} {config.name}
            </Button>
          )}
          {authorization?.authorization_stored && (
            <Button type="button" variant="outline" onClick={disconnect} disabled={pending}>
              Déconnecter de Radar
            </Button>
          )}
          {!overview.isPending && state === "unknown" && (
            <Button type="button" variant="outline" onClick={() => void overview.refetch()} disabled={overview.isFetching}>
              Revérifier
            </Button>
          )}
        </div>
        <a
          href="https://myaccount.google.com/connections"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-block text-sm text-primary underline"
        >
          Gérer les autorisations dans Google
        </a>
      </CardContent>
    </Card>
  );
}
