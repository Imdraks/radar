"use client";

import { useId } from "react";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

const paymentOptions = [
  { value: "direct-debit", label: "Mandat de prélèvement" },
  { value: "bank-transfer", label: "Virement" },
  { value: "online-payment", label: "Paiement en ligne" },
] as const;

type PaymentChoice = typeof paymentOptions[number]["value"] | "unspecified" | "other";

export type InvoicePaymentTerms = {
  choice: PaymentChoice;
  details: string;
};

export function readInvoicePaymentTerms(terms: string | null | undefined): InvoicePaymentTerms {
  if (!terms?.trim()) return { choice: "unspecified", details: "" };
  const option = paymentOptions.find(({ label }) => label === terms);
  return option
    ? { choice: option.value, details: "" }
    : { choice: "other", details: terms };
}

export function invoicePaymentTermsText(value: InvoicePaymentTerms): string {
  if (value.choice === "other") return value.details;
  return paymentOptions.find(({ value: option }) => option === value.choice)?.label ?? "";
}

export function InvoicePaymentTermsField({ value, onChange }: {
  value: InvoicePaymentTerms;
  onChange: (value: InvoicePaymentTerms) => void;
}) {
  const id = useId();
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>Conditions de règlement</Label>
      <Select
        value={value.choice}
        onValueChange={(choice: PaymentChoice) => onChange({ ...value, choice })}
      >
        <SelectTrigger id={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="unspecified">Non renseigné</SelectItem>
          {paymentOptions.map(option => (
            <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>
          ))}
          <SelectItem value="other">Autre</SelectItem>
        </SelectContent>
      </Select>
      {value.choice === "other" && (
        <div className="space-y-2">
          <Label htmlFor={id + "-details"}>Préciser les conditions de règlement</Label>
          <Textarea
            id={id + "-details"}
            value={value.details}
            onChange={event => onChange({ ...value, details: event.target.value })}
            required
          />
        </div>
      )}
    </div>
  );
}
