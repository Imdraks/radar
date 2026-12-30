import type { Metadata } from "next";
import { OnsiteSigningPage } from "@/components/billing/OnsiteSignature";

export const metadata: Metadata = {
  title: "Signature de la facture",
  robots: { index: false, follow: false },
};

export default function InvoiceSignaturePage() {
  return <OnsiteSigningPage kind="invoices" />;
}
