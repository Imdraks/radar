import type { Metadata } from "next";
import { OnsiteSigningPage } from "@/components/billing/OnsiteSignature";

export const metadata: Metadata = {
  title: "Signature du devis",
  robots: { index: false, follow: false },
};

export default function QuoteSignaturePage() {
  return <OnsiteSigningPage kind="quotes" />;
}
