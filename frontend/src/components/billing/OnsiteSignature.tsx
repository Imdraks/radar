"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ArrowRight, ArrowUpRight, Check, Download, PenLine } from "lucide-react";
import { RadarLogo } from "@/components/brand/RadarBrand";
import { ForceLightMode } from "@/components/landing/ForceLightMode";
import { ProtectedRoute } from "@/components/layout";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SignaturePad } from "@/components/billing/SignaturePad";
import { workspaceFetch } from "@/lib/workspace-fetch";
import { useSubscriptionStore } from "@/store/subscriptionStore";
import { usesSepaMandate } from "@/lib/sepa-mandates";
import "@/app/contact/contact.css";

type Kind = "quotes" | "invoices";

interface Preview {
  reference: string;
  document_sha256: string;
  document_version: string;
  attestation: string;
  url: string;
}

const STEPS = ["Lire le document", "Confirmer l’accord", "Signer"];

const documentPath = (kind: Kind, id: number | string) => "/" + (kind === "quotes" ? "devis" : "factures") + "/" + id;
const documentApi = (kind: Kind, id: number | string) => "/api/v1/billing/" + kind + "/" + id;
const authHeaders = () => ({ Authorization: "Bearer " + localStorage.getItem("access_token") });

async function requireSuccess(res: Response, fallback: string) {
  if (res.ok) return;
  const result = await res.json().catch(() => null);
  throw new Error(typeof result?.detail === "string" ? result.detail : fallback);
}

function SignedDownload({ kind, id }: { kind: Kind; id: number | string }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const download = async () => {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      const res = await workspaceFetch(documentApi(kind, id) + "/onsite-signature/pdf", { headers: authHeaders() });
      await requireSuccess(res, "L’exemplaire signé est indisponible.");
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = (kind === "quotes" ? "devis" : "facture") + "-" + id + "-signe.pdf";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Téléchargement impossible.");
    } finally {
      setBusy(false);
    }
  };

  return <>
    <Button type="button" variant="outline" className="min-h-11 rounded-full" disabled={busy} onClick={download}>
      <Download aria-hidden="true" className="mr-2 h-4 w-4" /> Télécharger l’exemplaire signé
    </Button>
    {message && <p role="alert" className="radar-contact-error">{message}</p>}
  </>;
}

export function OnsiteSignature({
  kind, id, signedAt, blockedReason,
}: {
  kind: Kind;
  id: number;
  signedAt?: string | null;
  blockedReason?: string;
}) {
  const canWrite = useSubscriptionStore(state => state.subscription?.can_write === true);
  if (!signedAt && canWrite && !blockedReason) return null;
  return (
    <Card>
      <CardHeader><CardTitle>Signature sur place</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        {signedAt ? (
          <>
            <p className="text-sm">Signé le {new Date(signedAt).toLocaleString("fr-FR")}</p>
            <SignedDownload kind={kind} id={id} />
          </>
        ) : !canWrite ? (
          <p className="text-sm text-muted-foreground">Le recueil de la signature est réservé aux membres autorisés à modifier les documents.</p>
        ) : <p className="text-sm text-muted-foreground">{blockedReason}</p>}
      </CardContent>
    </Card>
  );
}

export function OnsiteSignatureAction({
  kind, id, disabled = false,
}: {
  kind: Kind;
  id: number;
  disabled?: boolean;
}) {
  const canWrite = useSubscriptionStore(state => state.subscription?.can_write === true);
  if (!canWrite) return null;
  const label = <><PenLine aria-hidden="true" className="mr-2 h-4 w-4" /> Faire signer</>;
  if (disabled) return <Button type="button" disabled>{label}</Button>;
  return (
    <Button asChild>
      <Link href={documentPath(kind, id) + "/signature"}>{label}</Link>
    </Button>
  );
}

export function OnsiteSigningPage({ kind }: { kind: Kind }) {
  const { id } = useParams<{ id: string }>();
  return <ProtectedRoute><ForceLightMode><SigningSteps key={id} kind={kind} id={id} /></ForceLightMode></ProtectedRoute>;
}

function SigningSteps({ kind, id }: { kind: Kind; id: string }) {
  const base = documentApi(kind, id);
  const back = documentPath(kind, id);
  const noun = kind === "quotes" ? "devis" : "facture";
  const article = kind === "quotes" ? "le devis" : "la facture";
  const [step, setStep] = useState(0);
  const [direction, setDirection] = useState<"forward" | "back">("forward");
  const [reload, setReload] = useState(0);
  const [preview, setPreview] = useState<Preview>();
  const [signedAt, setSignedAt] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [consent, setConsent] = useState(false);
  const [drawing, setDrawing] = useState("");
  const [sepa, setSepa] = useState(false);
  const [message, setMessage] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    let previewUrl = "";
    async function load() {
      setLoading(true);
      try {
        const headers = authHeaders();
        const options = { headers, signal: controller.signal };
        const status = await workspaceFetch(base, options);
        await requireSuccess(status, "Ce document est indisponible.");
        const { onsite_signed_at: alreadySigned, terms } = await status.json();
        if (controller.signal.aborted) return;
        setSepa(kind === "invoices" && usesSepaMandate(terms));
        if (alreadySigned) {
          setSignedAt(alreadySigned);
          return;
        }
        const res = await workspaceFetch(base + "/onsite-signature/preview", options);
        await requireSuccess(res, "Impossible d’ouvrir le PDF à signer.");
        const document = await res.json();
        const pdf = Uint8Array.from(atob(document.pdf_base64), character => character.charCodeAt(0));
        if (controller.signal.aborted) return;
        previewUrl = URL.createObjectURL(new Blob([pdf], { type: "application/pdf" }));
        setPreview({
          reference: document.reference,
          attestation: document.attestation,
          document_sha256: document.document_sha256,
          document_version: document.document_version,
          url: previewUrl,
        });
      } catch (error) {
        if (!controller.signal.aborted) setMessage(error instanceof Error ? error.message : "PDF indisponible.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => {
      controller.abort();
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [base, kind, reload]);

  useEffect(() => {
    if (!loading) heading.current?.focus();
  }, [step, signedAt, loading]);

  const goTo = (next: number) => {
    setDirection(next < step ? "back" : "forward");
    setMessage("");
    setStep(next);
  };

  const refresh = () => {
    setConsent(false);
    setDrawing("");
    setPreview(undefined);
    goTo(0);
    setReload(previous => previous + 1);
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!preview || busy) return;
    if (step === 0) { goTo(1); return; }
    if (step === 1 && name.trim().length >= 2 && consent) { goTo(2); return; }
    if (step !== 2 || !consent || !drawing) return;
    setBusy(true);
    setMessage("");
    try {
      const res = await workspaceFetch(base + "/onsite-signature", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          signer_name: name.trim(), consent, attestation: preview.attestation,
          document_sha256: preview.document_sha256, document_version: preview.document_version,
          signature_png: drawing,
        }),
      });
      await requireSuccess(res, "Impossible d’enregistrer la signature.");
      const result = await res.json();
      setDrawing("");
      setSignedAt(result.signed_at);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Impossible d’enregistrer la signature.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="radar-public radar-contact-shell">
      <main className="radar-contact-main">
        <header className="flex items-center justify-between gap-3">
          <RadarLogo compact />
          {!busy && (
            <Link href={back} className="inline-flex min-h-11 items-center gap-2 text-sm text-muted-foreground hover:text-primary">
              <ArrowLeft size={16} aria-hidden="true" /> Retour {kind === "quotes" ? "au devis" : "à la facture"}
            </Link>
          )}
        </header>
        <h1 className="sr-only">Signature du document</h1>
        <div className="radar-contact-frame">
          {signedAt ? (
            <div className="radar-contact-success">
              <span className="radar-contact-success-mark"><Check size={28} aria-hidden="true" /></span>
              <h2 tabIndex={-1} ref={heading}>{kind === "quotes" ? "Devis signé." : "Facture signée."}</h2>
              <p>Enregistré le {new Date(signedAt).toLocaleString("fr-FR")}.</p>
              <div className="mt-6 flex flex-wrap justify-center gap-2">
                <SignedDownload kind={kind} id={id} />
                {sepa && <Button asChild className="min-h-11 rounded-full"><Link href={back + "#mandat-sepa"}>Continuer vers le mandat SEPA</Link></Button>}
              </div>
            </div>
          ) : loading ? (
            <div className="radar-contact-step" role="status">Préparation du PDF…</div>
          ) : !preview ? (
            <div className="radar-contact-step">
              <h2 tabIndex={-1} ref={heading}>Signature du document</h2>
              <p role="alert" className="radar-contact-error">{message}</p>
              <Button type="button" className="radar-contact-continue" onClick={refresh}>Réessayer</Button>
            </div>
          ) : (
            <form onSubmit={submit} className="radar-contact-form" aria-labelledby="signature-step-title">
              <div className="radar-contact-progress" role="progressbar" aria-label="Progression de la signature"
                aria-valuemin={1} aria-valuemax={3} aria-valuenow={step + 1} aria-valuetext={(step + 1) + " sur 3 : " + STEPS[step]}>
                {STEPS.map((label, index) => <span key={label} data-reached={index <= step} />)}
              </div>
              <p className="radar-contact-step-count" aria-hidden="true">{step + 1} <span>/ 3</span></p>
              <div key={step} data-direction={direction} className="radar-contact-step">
                <p className="radar-contact-kicker [overflow-wrap:anywhere]">{preview.reference}</p>
                <h2 id="signature-step-title" ref={heading} tabIndex={-1}>
                  {step === 0 ? <>Lire <span>{article}</span></> : step === 1 ? <>Confirmer <span>votre accord</span></> : <>Signer <span>{article}</span></>}
                </h2>
                {step === 0 && (
                  <div className="mt-5 w-full space-y-3">
                    <p className="radar-contact-description">Consultez toutes les pages du PDF avant de continuer.</p>
                    <iframe title="Document à signer" src={preview.url} className="hidden h-64 w-full rounded-xl border sm:block" />
                    <a className="inline-flex min-h-11 items-center gap-2 text-sm font-medium underline" href={preview.url} target="_blank" rel="noopener noreferrer">
                      Ouvrir le PDF complet<ArrowUpRight size={14} aria-hidden="true" />
                    </a>
                  </div>
                )}
                {step === 1 && (
                  <div className="radar-contact-fields space-y-4 text-left">
                    <div>
                      <label className="radar-contact-label" htmlFor="onsite-signer-name">Nom et prénom du signataire</label>
                      <input className="radar-contact-input" id="onsite-signer-name" autoComplete="off" required minLength={2}
                        maxLength={160} value={name} onChange={event => setName(event.target.value)} />
                    </div>
                    <label className="flex min-h-11 items-start gap-3 rounded-xl border px-3 py-3 text-sm">
                      <input type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={consent} required
                        onChange={event => setConsent(event.target.checked)} />
                      <span>{preview.attestation}</span>
                    </label>
                  </div>
                )}
                {step === 2 && <SignaturePad value={drawing} onChange={setDrawing} disabled={busy} />}
                <Button type="submit" className="radar-contact-continue"
                  disabled={busy || (step === 1 && (name.trim().length < 2 || !consent)) || (step === 2 && !drawing)}>
                  {busy ? "Enregistrement…" : step === 2 ? "Enregistrer la signature" : <>Continuer<ArrowRight size={16} aria-hidden="true" /></>}
                </Button>
                {message && (
                  <div>
                    <p role="alert" className="radar-contact-error">{message}</p>
                    <Button type="button" variant="link" disabled={busy} onClick={refresh}>Recharger le PDF</Button>
                  </div>
                )}
              </div>
              <div className="radar-contact-bottomline">
                {step > 0 ? <button type="button" disabled={busy} onClick={() => goTo(step - 1)}><ArrowLeft size={14} aria-hidden="true" />Précédent</button> : <span aria-hidden="true" />}
                <span>Signature sur place · {noun}</span>
              </div>
            </form>
          )}
        </div>
        <div className="radar-contact-caption">
          <p>Le nom déclaré, le tracé et le PDF présenté sont conservés avec le document dans cet espace.{" "}
            <Link href="/privacy#signatures" target="_blank" rel="noopener noreferrer">Confidentialité<ArrowUpRight size={12} aria-hidden="true" /></Link>
          </p>
        </div>
      </main>
    </div>
  );
}
