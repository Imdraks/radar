"use client";

import { Pencil, Plus, Save, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

export interface BillingLine {
  id: number;
  position: number;
  description: string;
  quantity: number | string;
  unit: string;
  unit_price: number | string;
  line_total: number | string;
}

interface DocumentTotals {
  subtotal: number | string;
  tax_rate: number | string;
  tax_amount: number | string;
  discount_percent: number | string;
  discount_amount: number | string;
  total: number | string;
}

interface LineEditor {
  add: () => void;
  edit: (line: BillingLine) => void;
  remove: (id: number) => void;
  saving: boolean;
}

const euros = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });
const quantities = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });

export function formatBillingAmount(amount: number | string) {
  return euros.format(Number(amount));
}

export function billingDocumentIsDirty(
  draft: Record<string, string>,
  original: Record<string, string>,
  lines: BillingLine[],
  originalLines: BillingLine[],
) {
  return Object.entries(draft).some(([field, value]) => value !== original[field]) ||
    lines.length !== originalLines.length ||
    lines.some((line, index) => {
      const before = originalLines[index];
      return line.id !== before.id ||
        line.description !== before.description ||
        Number(line.quantity) !== Number(before.quantity) ||
        line.unit !== before.unit ||
        Number(line.unit_price) !== Number(before.unit_price);
    });
}

export function billingDraftTotals(lines: BillingLine[], taxRate: string, discount: string): DocumentTotals {
  const subtotal = lines.reduce((sum, line) => sum + (Number(line.line_total) || 0), 0);
  const discountAmount = subtotal * (Number(discount) / 100);
  const afterDiscount = subtotal - discountAmount;
  const taxAmount = afterDiscount * (Number(taxRate) / 100);
  return {
    subtotal,
    discount_percent: Number(discount),
    discount_amount: discountAmount,
    tax_rate: Number(taxRate),
    tax_amount: taxAmount,
    total: afterDiscount + taxAmount,
  };
}

export function BillingTotals({ amounts }: { amounts: DocumentTotals }) {
  return (
    <dl className="space-y-2 text-sm tabular-nums">
      <div className="flex flex-wrap justify-between gap-x-3">
        <dt className="text-muted-foreground">Sous-total HT</dt>
        <dd>{formatBillingAmount(amounts.subtotal)}</dd>
      </div>
      {Number(amounts.discount_amount) > 0 && (
        <div className="flex flex-wrap justify-between gap-x-3">
          <dt className="text-muted-foreground">Remise ({Number(amounts.discount_percent)} %)</dt>
          <dd>−{formatBillingAmount(amounts.discount_amount)}</dd>
        </div>
      )}
      <div className="flex flex-wrap justify-between gap-x-3">
        <dt className="text-muted-foreground">TVA ({Number(amounts.tax_rate)} %)</dt>
        <dd>{formatBillingAmount(amounts.tax_amount)}</dd>
      </div>
      <div className="flex flex-wrap justify-between gap-x-3 border-t pt-2 text-base font-semibold">
        <dt>Total TTC</dt>
        <dd>{formatBillingAmount(amounts.total)}</dd>
      </div>
    </dl>
  );
}

export function BillingDocumentLines({
  title,
  emptyMessage,
  lines,
  amounts,
  editor,
}: {
  title: string;
  emptyMessage: string;
  lines: BillingLine[];
  amounts: DocumentTotals;
  editor?: LineEditor;
}) {
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3 space-y-0">
        <CardTitle>{title}</CardTitle>
        {editor && (
          <Button size="sm" onClick={editor.add} disabled={editor.saving}>
            <Plus className="mr-2 h-4 w-4" aria-hidden="true" />
            Ajouter une ligne
          </Button>
        )}
      </CardHeader>
      <CardContent className="p-0">
        {lines.length === 0 ? (
          <p className="px-4 pb-6 text-center text-sm text-muted-foreground">{emptyMessage}</p>
        ) : (
          <>
            <Table aria-label={title} className="table-fixed sm:table-auto">
              <TableHeader>
                <TableRow>
                  <TableHead scope="col" className="px-3 sm:w-[50%]">Description</TableHead>
                  <TableHead scope="col" className="hidden text-right sm:table-cell">Qté</TableHead>
                  <TableHead scope="col" className="hidden sm:table-cell">Unité</TableHead>
                  <TableHead scope="col" className="hidden text-right sm:table-cell">Prix unit.</TableHead>
                  <TableHead scope="col" className="w-[36%] px-3 text-right sm:w-auto">Total HT</TableHead>
                  {editor && (
                    <TableHead scope="col" className="w-12 p-0 sm:w-[100px]">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  )}
                </TableRow>
              </TableHeader>
              <TableBody>
                {lines.map(line => (
                  <TableRow key={line.id}>
                    <TableCell className="p-3 [overflow-wrap:anywhere]">
                      <span className="font-medium">{line.description}</span>
                      <span className="mt-1 block text-xs text-muted-foreground sm:hidden">
                        {quantities.format(Number(line.quantity))} {line.unit} × {formatBillingAmount(line.unit_price)}
                      </span>
                    </TableCell>
                    <TableCell className="hidden text-right tabular-nums sm:table-cell">{quantities.format(Number(line.quantity))}</TableCell>
                    <TableCell className="hidden sm:table-cell">{line.unit}</TableCell>
                    <TableCell className="hidden text-right tabular-nums sm:table-cell">{formatBillingAmount(line.unit_price)}</TableCell>
                    <TableCell className="p-3 text-right font-medium tabular-nums [overflow-wrap:anywhere]">{formatBillingAmount(line.line_total)}</TableCell>
                    {editor && (
                      <TableCell className="px-0 py-2 sm:px-2">
                        <div className="flex flex-col items-center sm:flex-row">
                          <Button type="button" variant="ghost" size="icon" className="h-11 w-11" aria-label="Modifier la ligne" disabled={editor.saving} onClick={() => editor.edit(line)}>
                            <Pencil className="h-4 w-4" aria-hidden="true" />
                          </Button>
                          <Button type="button" variant="ghost" size="icon" className="h-11 w-11 text-destructive" aria-label="Supprimer la ligne" disabled={editor.saving} onClick={() => editor.remove(line.id)}>
                            <Trash2 className="h-4 w-4" aria-hidden="true" />
                          </Button>
                        </div>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <div className="border-t bg-muted/30 p-4 sm:px-6">
              <BillingTotals amounts={amounts} />
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export function BillingSaveActions({
  saving,
  onCancel,
  onSave,
}: {
  saving: boolean;
  onCancel: () => void;
  onSave: () => void;
}) {
  return (
    <div role="group" aria-label="Enregistrement du document" className="sticky top-[72px] z-20 flex flex-wrap justify-end gap-2 rounded-xl border bg-card p-2 shadow-sm">
      <Button type="button" variant="outline" className="min-h-11" disabled={saving} onClick={onCancel}>Annuler</Button>
      <Button type="button" className="min-h-11" disabled={saving} onClick={onSave}>
        <Save className="mr-2 h-4 w-4" aria-hidden="true" />
        {saving ? "Enregistrement…" : "Enregistrer"}
      </Button>
    </div>
  );
}
