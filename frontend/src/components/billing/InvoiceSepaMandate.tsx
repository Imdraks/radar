"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Download, PenLine } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useSubscriptionStore } from "@/store/subscriptionStore";
import {
  downloadSepaMandate, prepareSepaMandate, sepaMandateRequest, type SepaMandateStatus,
} from "@/lib/sepa-mandates";

const blockedMessages = {
  invoice_not_issued: "Émettez la facture pour préparer le mandat.",
  invoice_closed: "Cette facture est close.",
  invoice_not_signed: "Faites d’abord signer la facture. La signature est activée pour ce document.",
  missing_creditor_identifier: "Renseignez l’identifiant créancier SEPA de l’émetteur.",
};

export function InvoiceSepaMandate({ id, revision }: { id: number; revision: string }) {
  const canWrite = useSubscriptionStore(state => state.subscription?.can_write === true);
  const [status, setStatus] = useState<SepaMandateStatus>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!canWrite) return;
    const controller = new AbortController();
    setStatus(undefined);
    setError("");
    sepaMandateRequest(id, "", { signal: controller.signal }).then(response => response.json())
      .then(data => { if (!controller.signal.aborted) setStatus(data); })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [canWrite, id, revision]);

  if (!canWrite) return null;

  async function download() {
    setBusy(true);
    setError("");
    try {
      const current = await prepareSepaMandate(id);
      setStatus(current);
      await downloadSepaMandate(id, current);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const reason = status?.blocked_reason;
  return (
    <Card id="mandat-sepa" className="scroll-mt-24">
      <CardHeader><CardTitle>Mandat de prélèvement SEPA</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
        {!status && !error && <p role="status" className="text-sm text-muted-foreground">Chargement du mandat…</p>}
        {reason && <p className="text-sm text-muted-foreground">{blockedMessages[reason]}</p>}
        {reason === "missing_creditor_identifier" && (
          <Link className="inline-block text-sm text-primary underline" href="/workspace/settings?tab=billing">
            Paramètres de facturation
          </Link>
        )}
        {status && !reason && (
          <>
            <p className="text-sm text-muted-foreground">
              {status.signed_at
                ? `Signé le ${new Date(status.signed_at).toLocaleString("fr-FR")}`
                : "Prélèvement ponctuel. Téléchargez le formulaire pour l’envoyer au client ou faites-le signer sur place."}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" disabled={busy} onClick={download}>
                <Download className="mr-2 h-4 w-4" aria-hidden="true" />
                {status.signed_at ? "Télécharger le mandat signé" : "Télécharger le mandat"}
              </Button>
              {!status.signed_at && (
                <Button asChild>
                  <Link href={`/factures/${id}/mandat-sepa`}>
                    <PenLine className="mr-2 h-4 w-4" aria-hidden="true" /> Faire signer le mandat
                  </Link>
                </Button>
              )}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
