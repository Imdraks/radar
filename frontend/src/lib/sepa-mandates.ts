import { workspaceFetch } from "@/lib/workspace-fetch";

export function usesSepaMandate(terms: unknown): boolean {
  if (typeof terms !== "string") return false;
  return ["mandat de prélèvement", "mandat de prélèvement sepa"].includes(terms.trim().toLowerCase());
}

export interface SepaMandateStatus {
  reference: string | null;
  signed_at: string | null;
  debtor_name: string | null;
  bank_details?: { iban?: string; bic?: string; iban_issue?: "missing" | "invalid" | "unreadable" };
  blocked_reason: "invoice_not_issued" | "invoice_closed" | "invoice_not_signed" | "missing_creditor_identifier" | null;
}

export async function sepaMandateRequest(invoiceId: string | number, path = "", options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  headers.set("Authorization", "Bearer " + localStorage.getItem("access_token"));
  if (options.body) headers.set("Content-Type", "application/json");
  const response = await workspaceFetch(`/api/v1/billing/invoices/${invoiceId}/sepa-mandate${path}`, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    if (typeof body?.detail === "string") throw new Error(body.detail);
    if (response.status === 422) throw new Error("Vérifiez les coordonnées bancaires et les informations du mandat.");
    throw new Error("Le mandat SEPA est temporairement indisponible.");
  }
  return response;
}

export async function prepareSepaMandate(invoiceId: string | number, options?: {
  signal?: AbortSignal;
  prefillBankDetails?: boolean;
}): Promise<SepaMandateStatus> {
  const path = options?.prefillBankDetails ? "/prepare?prefill_bank_details=true" : "/prepare";
  return (await sepaMandateRequest(invoiceId, path, { method: "POST", signal: options?.signal })).json();
}

export async function downloadSepaMandate(invoiceId: string | number, status: SepaMandateStatus) {
  const response = await sepaMandateRequest(invoiceId, "/pdf");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = `mandat-sepa-${status.reference}${status.signed_at ? "-signe" : "-a-completer"}.pdf`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
