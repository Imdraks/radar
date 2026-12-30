"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ArrowRight, ArrowUpRight, Check, Download } from "lucide-react";
import { SignaturePad } from "@/components/billing/SignaturePad";
import { RadarLogo } from "@/components/brand/RadarBrand";
import { ForceLightMode } from "@/components/landing/ForceLightMode";
import { ProtectedRoute } from "@/components/layout";
import { Button } from "@/components/ui/button";
import {
  downloadSepaMandate, prepareSepaMandate, sepaMandateRequest, type SepaMandateStatus,
} from "@/lib/sepa-mandates";
import "@/app/contact/contact.css";

const steps = ["Coordonnées bancaires", "Lire et autoriser", "Signer le mandat"];
const emptyDetails = { holder_name: "", holder_address: "", iban: "", bic: "", place: "" };
const ibanPrefillMessages = {
  missing: "Aucun IBAN n’est enregistré pour ce client. Saisissez l’IBAN complet figurant sur son RIB.",
  invalid: "L’IBAN enregistré sur la fiche client est incomplet ou invalide. Saisissez l’IBAN complet figurant sur son RIB.",
  unreadable: "L’IBAN enregistré ne peut pas être récupéré. Saisissez l’IBAN complet figurant sur le RIB du client.",
};

interface Preview {
  reference: string;
  attestation: string;
  document_sha256: string;
  url: string;
}

export default function SepaMandatePage() {
  const { id } = useParams<{ id: string }>();
  return <ProtectedRoute><ForceLightMode><MandateSteps key={id} id={id} /></ForceLightMode></ProtectedRoute>;
}

function MandateSteps({ id }: { id: string }) {
  const back = `/factures/${id}#mandat-sepa`;
  const [mandate, setMandate] = useState<SepaMandateStatus>();
  const [details, setDetails] = useState(emptyDetails);
  const [signer, setSigner] = useState("");
  const [consent, setConsent] = useState(false);
  const [drawing, setDrawing] = useState("");
  const [step, setStep] = useState(0);
  const [direction, setDirection] = useState<"forward" | "back">("forward");
  const [preview, setPreview] = useState<Preview>();
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const savedBankDetails = mandate?.bank_details;
  const ibanPrefillMessage = savedBankDetails?.iban_issue && ibanPrefillMessages[savedBankDetails.iban_issue];

  useEffect(() => {
    const controller = new AbortController();
    prepareSepaMandate(id, { signal: controller.signal, prefillBankDetails: true }).then(status => {
      if (controller.signal.aborted) return;
      setMandate(status);
      setDetails(previous => ({
        ...previous,
        holder_name: status.debtor_name ?? "",
        iban: status.bank_details?.iban ?? "",
        bic: status.bank_details?.bic ?? "",
      }));
    }).catch(error => {
      if (!controller.signal.aborted) setError(error.message);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [id]);

  useEffect(() => {
    if (!loading) heading.current?.focus();
  }, [step, loading, mandate?.signed_at]);

  useEffect(() => {
    if (preview) return () => URL.revokeObjectURL(preview.url);
  }, [preview]);

  function goTo(next: number) {
    setDirection(next < step ? "back" : "forward");
    setError("");
    setStep(next);
  }

  function changeDetails(name: keyof typeof details, value: string) {
    setDetails(previous => ({ ...previous, [name]: value }));
    setPreview(undefined);
    setConsent(false);
    setDrawing("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!mandate || busy) return;
    if (step === 1) {
      if (consent && signer.trim().length >= 2) goTo(2);
      return;
    }

    setBusy(true);
    setError("");
    try {
      if (step === 0) {
        const response = await sepaMandateRequest(id, "/preview", {
          method: "POST", body: JSON.stringify(details),
        });
        const document = await response.json();
        const pdf = Uint8Array.from(atob(document.pdf_base64), character => character.charCodeAt(0));
        setPreview({
          reference: document.reference,
          attestation: document.attestation,
          document_sha256: document.document_sha256,
          url: URL.createObjectURL(new Blob([pdf], { type: "application/pdf" })),
        });
        setConsent(false);
        setDrawing("");
        goTo(1);
      } else if (preview && consent && drawing && signer.trim().length >= 2) {
        const response = await sepaMandateRequest(id, "/sign", {
          method: "POST",
          body: JSON.stringify({
            ...details, signer_name: signer.trim(), consent, signature_png: drawing,
            document_sha256: preview.document_sha256,
          }),
        });
        const signed = await response.json();
        setMandate({
          reference: signed.reference, signed_at: signed.signed_at,
          debtor_name: null, blocked_reason: null,
        });
        setPreview(undefined);
        setDrawing("");
        setDetails(emptyDetails);
      }
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function download() {
    if (!mandate) return;
    setBusy(true);
    setError("");
    try {
      await downloadSepaMandate(id, mandate);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="radar-public radar-contact-shell">
      <main className="radar-contact-main">
        <header className="flex items-center justify-between gap-3">
          <RadarLogo compact />
          {!busy && (
            <Link href={back} className="inline-flex min-h-11 items-center gap-2 text-sm text-muted-foreground hover:text-primary">
              <ArrowLeft size={16} aria-hidden="true" /> Retour à la facture
            </Link>
          )}
        </header>
        <h1 className="sr-only">Mandat de prélèvement SEPA</h1>
        <div className="radar-contact-frame">
          {loading ? (
            <div className="radar-contact-step" role="status">Préparation du mandat…</div>
          ) : !mandate ? (
            <div className="radar-contact-step">
              <h2 tabIndex={-1} ref={heading}>Mandat de prélèvement SEPA</h2>
              <p role="alert" className="radar-contact-error">{error}</p>
            </div>
          ) : mandate.signed_at ? (
            <div className="radar-contact-success">
              <span className="radar-contact-success-mark"><Check size={28} aria-hidden="true" /></span>
              <h2 tabIndex={-1} ref={heading}>Mandat signé</h2>
              <p>Enregistré le {new Date(mandate.signed_at).toLocaleString("fr-FR")}.</p>
              <Button type="button" className="mt-6 min-h-11 rounded-full" onClick={download} disabled={busy}>
                <Download size={16} className="mr-2" aria-hidden="true" /> Télécharger le mandat signé
              </Button>
              {error && <p role="alert" className="radar-contact-error">{error}</p>}
            </div>
          ) : (
            <form onSubmit={submit} className="radar-contact-form" aria-labelledby="sepa-step-title">
              <div className="radar-contact-progress" role="progressbar" aria-label="Progression du mandat SEPA"
                aria-valuemin={1} aria-valuemax={steps.length} aria-valuenow={step + 1} aria-valuetext={steps[step]}>
                {steps.map((label, index) => <span key={label} data-reached={index <= step} />)}
              </div>
              <div key={step} data-direction={direction} className="radar-contact-step">
                <p className="radar-contact-kicker [overflow-wrap:anywhere]">{mandate.reference} · Prélèvement ponctuel</p>
                <h2 id="sepa-step-title" ref={heading} tabIndex={-1}>{steps[step]}</h2>
                {step === 0 && (
                  <div className="radar-contact-fields grid w-full gap-3 text-left sm:grid-cols-2">
                    <p className="text-sm text-muted-foreground sm:col-span-2">
                      Le créancier utilise ces coordonnées pour le prélèvement. Le mandat signé est conservé dans son espace Radar.
                    </p>
                    <label className="block text-sm sm:col-span-2">Titulaire du compte
                      <input className="radar-contact-input" autoComplete="off" required maxLength={160}
                        value={details.holder_name} onChange={event => changeDetails("holder_name", event.target.value)} />
                    </label>
                    <label className="block text-sm sm:col-span-2">Adresse du titulaire, si différente
                      <input className="radar-contact-input" autoComplete="off" maxLength={240}
                        value={details.holder_address} onChange={event => changeDetails("holder_address", event.target.value)} />
                    </label>
                    <div className="text-sm sm:col-span-2">
                      <label htmlFor="mandate-iban">IBAN</label>
                      <input id="mandate-iban" className="radar-contact-input" autoComplete="off" autoCapitalize="characters" spellCheck={false} required maxLength={60}
                        aria-describedby={ibanPrefillMessage ? "mandate-iban-hint" : undefined}
                        value={details.iban} onChange={event => changeDetails("iban", event.target.value)} />
                      {ibanPrefillMessage && <p id="mandate-iban-hint" className="mt-1 text-muted-foreground">{ibanPrefillMessage}</p>}
                    </div>
                    <label className="block text-sm">BIC, si demandé
                      <input className="radar-contact-input" autoComplete="off" autoCapitalize="characters" spellCheck={false} maxLength={20}
                        value={details.bic} onChange={event => changeDetails("bic", event.target.value)} />
                    </label>
                    <label className="block text-sm">Lieu de signature
                      <input className="radar-contact-input" autoComplete="off" required maxLength={120}
                        value={details.place} onChange={event => changeDetails("place", event.target.value)} />
                    </label>
                    {(savedBankDetails?.iban || savedBankDetails?.bic) && (
                      <p className="text-sm text-muted-foreground sm:col-span-2">
                        Coordonnées enregistrées sur la fiche client. Vérifiez-les avec le signataire.
                      </p>
                    )}
                  </div>
                )}
                {step === 1 && preview && (
                  <div className="mt-5 w-full space-y-3 text-left">
                    <a className="inline-flex min-h-11 items-center gap-2 text-sm font-medium underline"
                      href={preview.url} target="_blank" rel="noopener noreferrer">
                      Ouvrir le mandat complet <ArrowUpRight size={14} aria-hidden="true" />
                    </a>
                    <p className="text-sm leading-relaxed">{preview.attestation}</p>
                    <label className="block text-sm">Nom et prénom du signataire
                      <input className="radar-contact-input" autoComplete="off" required minLength={2} maxLength={160}
                        value={signer} onChange={event => setSigner(event.target.value)} />
                    </label>
                    <label className="flex min-h-11 items-start gap-3 rounded-xl border p-3 text-sm">
                      <input type="checkbox" required className="mt-1 h-4 w-4 shrink-0" checked={consent}
                        onChange={event => setConsent(event.target.checked)} />
                      J’ai lu ce mandat et j’autorise le prélèvement ponctuel.
                    </label>
                  </div>
                )}
                {step === 2 && <SignaturePad value={drawing} onChange={setDrawing} disabled={busy} />}
                <Button type="submit" className="radar-contact-continue"
                  disabled={busy || (step === 1 && (!consent || signer.trim().length < 2)) || (step === 2 && !drawing)}>
                  {busy ? "Traitement…" : step === 2 ? "Enregistrer le mandat signé" : <>Continuer <ArrowRight size={16} aria-hidden="true" /></>}
                </Button>
                {error && <p role="alert" className="radar-contact-error">{error}</p>}
              </div>
              {step > 0 && (
                <div className="radar-contact-bottomline">
                  <button type="button" disabled={busy} onClick={() => goTo(step - 1)}><ArrowLeft size={14} aria-hidden="true" /> Précédent</button>
                </div>
              )}
            </form>
          )}
        </div>
        <div className="radar-contact-caption">
          <Link href="/privacy#mandats-sepa" target="_blank" rel="noopener noreferrer">Confidentialité du mandat SEPA <ArrowUpRight size={12} aria-hidden="true" /></Link>
        </div>
      </main>
    </div>
  );
}
