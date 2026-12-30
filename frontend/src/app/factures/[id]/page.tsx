'use client';
import { InvoiceCorrections } from '@/components/billing/InvoiceCorrections';
import {InvoiceLegalFields, type InvoiceLegalDetails} from '@/components/billing/InvoiceLegalFields';
import { InvoicePaymentTermsField, invoicePaymentTermsText, readInvoicePaymentTerms } from '@/components/billing/InvoicePaymentTerms';
import { InvoiceSepaMandate } from '@/components/billing/InvoiceSepaMandate';
import {
  BillingDocumentLines, BillingSaveActions, billingDocumentIsDirty, billingDraftTotals,
  formatBillingAmount as formatCurrency, type BillingLine,
} from '@/components/billing/BillingDocumentLines';
import { OnsiteSignature, OnsiteSignatureAction } from '@/components/billing/OnsiteSignature';
import { workspaceFetch } from "@/lib/workspace-fetch";
import { usesSepaMandate } from "@/lib/sepa-mandates";

import { useState, useEffect } from 'react';
import { useRouter, useParams } from 'next/navigation';
import { 
  FileCheck, ArrowLeft, Edit2, Plus, Save, Send, Check,
  Building2, User, Calendar, Clock, CreditCard, AlertTriangle, DollarSign,
  Download, Eye, Cloud, ExternalLink
} from 'lucide-react';
import { RadarSpinner } from '@/components/ui/radar-loader';
import { AppLayoutWithOnboarding, ProtectedRoute } from "@/components/layout";
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Progress } from '@/components/ui/progress';
import { toast } from 'sonner';

interface Client {
  id: number;
  name: string;
  email?: string;
  phone?: string;
  company_name?: string;
  address_line1?: string;
  city?: string;
  postal_code?: string;
}

interface Invoice {
  id: number;
  reference: string;
  onsite_signature_enabled?: boolean;
  onsite_signed_at?: string | null;
  title: string;
  description?: string;
  legal_details?: InvoiceLegalDetails | null;
  updated_at: string;
  credited_at?: string|null;
  status: 'DRAFT' | 'SENT' | 'PAID' | 'PARTIAL' | 'OVERDUE' | 'CANCELLED';
  issue_date: string;
  due_date?: string;
  paid_date?: string;
  client_id?: number;
  client?: Client;
  subtotal: number;
  tax_rate: number;
  tax_amount: number;
  discount_percent: number;
  discount_amount: number;
  total: number;
  amount_paid: number;
  payment_method?: string;
  terms?: string;
  notes?: string;
  items: BillingLine[];
  source_quote_id?: number;
  created_at: string;
}

const STATUS_CONFIG = {
  DRAFT: { label: 'Brouillon', color: 'bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-200' },
  SENT: { label: 'Envoyée', color: 'bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200' },
  PAID: { label: 'Payée', color: 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200' },
  PARTIAL: { label: 'Partielle', color: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200' },
  OVERDUE: { label: 'En retard', color: 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200' },
  CANCELLED: { label: 'Annulée', color: 'bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400' },
};

const PAYMENT_METHODS = {
  BANK_TRANSFER: 'Virement bancaire',
  CHECK: 'Chèque',
  CARD: 'Carte bancaire',
  CASH: 'Espèces',
  OTHER: 'Autre',
};

export default function InvoiceDetailPage() {
  const router = useRouter();
  const params = useParams();
  const invoiceId = params.id as string;
  
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [clients, setClients] = useState<Client[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(false);
  const [showAddItemDialog, setShowAddItemDialog] = useState(false);
  const [showPaymentDialog, setShowPaymentDialog] = useState(false);
  const [showEditItemDialog, setShowEditItemDialog] = useState(false);
  const [editingItemId, setEditingItemId] = useState<number | null>(null);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [generatingPdf, setGeneratingPdf] = useState(false);
  const [savingToDrive, setSavingToDrive] = useState(false);
  const [driveLink, setDriveLink] = useState<string | null>(null);
  
  // Edit form
  const [editForm, setEditForm] = useState({
    title: '',
    description: '',
    client_id: '',
    due_date: '',
    tax_rate: '20',
    discount_percent: '0',
    terms: readInvoicePaymentTerms(null),
    notes: '',
  });

  // Original form values (cached when entering edit mode)
  const [originalForm, setOriginalForm] = useState({
    title: '',
    description: '',
    client_id: '',
    due_date: '',
    tax_rate: '20',
    discount_percent: '0',
    terms: readInvoicePaymentTerms(null),
    notes: '',
  });

  // Local items management (for temporary edits before saving)
  const [localItems, setLocalItems] = useState<BillingLine[]>([]);
  const [originalItems, setOriginalItems] = useState<BillingLine[]>([]);
  const [nextTempId, setNextTempId] = useState(-1); // IDs négatifs pour les nouveaux items

  // Edit item form
  const [editItem, setEditItem] = useState({
    description: '',
    quantity: '1',
    unit: 'unité',
    unit_price: '',
  });

  // New item form
  const [newItem, setNewItem] = useState({
    description: '',
    quantity: '1',
    unit: 'unité',
    unit_price: '',
  });

  // Payment form
  const [payment, setPayment] = useState({
    amount: '',
    method: 'BANK_TRANSFER',
  });

  const applyInvoice = (data: Invoice) => {
    setInvoice(data);
    setEditForm({
      title: data.title ?? '',
      description: data.description ?? '',
      client_id: data.client_id ? String(data.client_id) : '',
      due_date: data.due_date ?? '',
      tax_rate: String(data.tax_rate ?? 20),
      discount_percent: String(data.discount_percent ?? 0),
      terms: readInvoicePaymentTerms(data.terms),
      notes: data.notes ?? '',
    });
    const items = [...data.items].sort((a, b) => a.position - b.position || a.id - b.id);
    setLocalItems(items);
    setOriginalItems(items);
  };

  const fetchInvoice = async () => {
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch(`/api/v1/billing/invoices/${invoiceId}`, {
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (res.ok) {
        applyInvoice(await res.json());
      } else {
        toast.error('Facture non trouvée');
        router.push('/factures');
      }
    } catch (err) {
      console.error('Failed to fetch invoice', err);
    } finally {
      setLoading(false);
    }
  };

  const fetchClients = async () => {
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch('/api/v1/billing/clients', {
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setClients(data);
      }
    } catch (err) {
      console.error('Failed to fetch clients', err);
    }
  };

  useEffect(() => {
    fetchInvoice();
    fetchClients();
  }, [invoiceId]);

  const saveInvoice = async () => {
    if (!invoice || saving) return;
    const terms = invoicePaymentTermsText(editForm.terms);
    if (editForm.terms.choice === 'other' && !terms.trim()) {
      toast.error('Précisez les conditions de règlement.');
      return;
    }
    setSaving(true);
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch('/api/v1/billing/invoices/' + invoiceId, {
        method: 'PATCH',
        headers: {
          Authorization: 'Bearer ' + token,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          title: editForm.title,
          description: editForm.description || null,
          client_id: editForm.client_id ? Number(editForm.client_id) : null,
          due_date: editForm.due_date || null,
          tax_rate: editForm.tax_rate,
          discount_percent: editForm.discount_percent,
          terms: terms || null,
          notes: editForm.notes || null,
          expected_updated_at: invoice.updated_at,
          items: localItems.map(item => ({
            id: item.id > 0 ? item.id : undefined,
            description: item.description,
            quantity: item.quantity,
            unit: item.unit,
            unit_price: item.unit_price,
          })),
        }),
      });

      if (!res.ok) {
        const error = await res.json().catch(() => null);
        toast.error(typeof error?.detail === 'string' ? error.detail : 'Vérifiez les informations et les lignes du document.');
        return;
      }

      applyInvoice(await res.json());
      if (pdfUrl) {
        window.URL.revokeObjectURL(pdfUrl);
        setPdfUrl(null);
      }
      setDriveLink(null);
      setEditing(false);
      toast.success('Facture mise à jour');
    } catch {
      toast.error('Erreur de connexion');
    } finally {
      setSaving(false);
    }
  };

  const discardEdits = () => {
    setEditForm(originalForm);
    setLocalItems(originalItems);
    setEditing(false);
  };

  const addItem = () => {
    if (!newItem.description || !newItem.unit_price) {
      toast.error('Description et prix requis');
      return;
    }
    
    // Ajouter localement avec un ID temporaire négatif
    const tempItem: BillingLine = {
      id: nextTempId,
      position: localItems.length,
      description: newItem.description,
      quantity: parseFloat(newItem.quantity),
      unit: newItem.unit,
      unit_price: parseFloat(newItem.unit_price),
      line_total: parseFloat(newItem.quantity) * parseFloat(newItem.unit_price),
    };
    
    setLocalItems([...localItems, tempItem]);
    setNextTempId(nextTempId - 1);
    setShowAddItemDialog(false);
    setNewItem({ description: '', quantity: '1', unit: 'unité', unit_price: '' });
    toast.success('Ligne ajoutée (non enregistrée)');
  };

  const deleteItem = (itemId: number) => {
    // Supprimer localement
    setLocalItems(localItems.filter(item => item.id !== itemId));
    toast.success('Ligne supprimée (non enregistrée)');
  };

  const openEditItemDialog = (item: BillingLine) => {
    setEditingItemId(item.id);
    setEditItem({
      description: item.description,
      quantity: String(item.quantity),
      unit: item.unit,
      unit_price: String(item.unit_price),
    });
    setShowEditItemDialog(true);
  };

  const updateItem = () => {
    if (!editingItemId || !editItem.description || !editItem.unit_price) {
      toast.error('Description et prix requis');
      return;
    }
    
    // Modifier localement
    setLocalItems(localItems.map(item => {
      if (item.id === editingItemId) {
        return {
          ...item,
          description: editItem.description,
          quantity: parseFloat(editItem.quantity),
          unit: editItem.unit,
          unit_price: parseFloat(editItem.unit_price),
          line_total: parseFloat(editItem.quantity) * parseFloat(editItem.unit_price),
        };
      }
      return item;
    }));
    
    setShowEditItemDialog(false);
    setEditingItemId(null);
    toast.success('Ligne modifiée (non enregistrée)');
  };

  const updateStatus = async (status: string) => {
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch(`/api/v1/billing/invoices/${invoiceId}`, {
        method: 'PATCH',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ status }),
      });
      
      if (res.ok) {
        toast.success('Statut mis à jour');
        fetchInvoice();
      } else {
        const error = await res.json();
        toast.error(error.detail || 'Erreur');
      }
    } catch (err) {
      toast.error('Erreur de connexion');
    }
  };

  const recordPayment = async () => {
    if (!payment.amount) {
      toast.error('Montant requis');
      return;
    }
    
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch(`/api/v1/billing/invoices/${invoiceId}/payment`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          amount_paid: (Number(invoice?.amount_paid || 0) + Number(payment.amount)).toFixed(2),
          expected_amount_paid: Number(invoice?.amount_paid || 0).toFixed(2),
          payment_method: payment.method,
        }),
      });
      
      if (res.ok) {
        toast.success('Paiement enregistré');
        setShowPaymentDialog(false);
        setPayment({ amount: '', method: 'BANK_TRANSFER' });
        fetchInvoice();
      } else {
        const error = await res.json();
        toast.error(error.detail || 'Erreur');
      }
    } catch (err) {
      toast.error('Erreur de connexion');
    }
  };

  const formatDate = (dateStr: string) => {
    return new Date(dateStr).toLocaleDateString('fr-FR');
  };

  if (loading) {
    return (
      <ProtectedRoute>
        <AppLayoutWithOnboarding>
          <div className="p-6 flex items-center justify-center">
            <div className="text-gray-500">Chargement...</div>
          </div>
        </AppLayoutWithOnboarding>
      </ProtectedRoute>
    );
  }

  if (!invoice) {
    return null;
  }

  const isEditable = invoice.status === 'DRAFT';
  const amounts = editing ? billingDraftTotals(localItems, editForm.tax_rate, editForm.discount_percent) : invoice;
  const hasChanges = editing && (
    editForm.terms.choice !== originalForm.terms.choice ||
    billingDocumentIsDirty(
      { ...editForm, terms: invoicePaymentTermsText(editForm.terms) },
      { ...originalForm, terms: invoicePaymentTermsText(originalForm.terms) },
      localItems,
      originalItems,
    )
  );
  const remaining = invoice.credited_at ? 0 : Number(invoice.total) - Number(invoice.amount_paid);
  const paymentProgress = Number(invoice.total) > 0 
    ? (Number(invoice.amount_paid) / Number(invoice.total)) * 100 
    : 0;

  const generatePdf = async () => {
    setGeneratingPdf(true);
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch(`/api/v1/billing/invoices/${invoiceId}/pdf`, {
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (res.ok) {
        const blob = await res.blob();
        if (pdfUrl) window.URL.revokeObjectURL(pdfUrl);
        const url = window.URL.createObjectURL(blob);
        setPdfUrl(url);
        toast.success('PDF généré avec succès');
      } else {
        const error = await res.json();
        toast.error(error.detail || 'Erreur de génération du PDF');
      }
    } catch (err) {
      toast.error('Erreur de connexion');
    } finally {
      setGeneratingPdf(false);
    }
  };

  const viewPdf = () => {
    if (pdfUrl) window.open(pdfUrl, '_blank');
  };

  const saveToDrive = async () => {
    setSavingToDrive(true);
    try {
      const token = localStorage.getItem('access_token');
      const res = await workspaceFetch(`/api/v1/billing/invoices/${invoiceId}/pdf/drive`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setDriveLink(data.web_view_link);
        if (pdfUrl) {
          window.URL.revokeObjectURL(pdfUrl);
          setPdfUrl(null);
        }
        toast.success('PDF sauvegardé sur Google Drive');
      } else {
        const error = await res.json();
        toast.error(error.detail || 'Erreur de sauvegarde sur Drive');
      }
    } catch (err) {
      toast.error('Erreur de connexion');
    } finally {
      setSavingToDrive(false);
    }
  };

  const openDriveLink = () => {
    if (driveLink) window.open(driveLink, '_blank');
  };

  const downloadPdf = () => {
    if (pdfUrl) {
      const a = document.createElement('a');
      a.href = pdfUrl;
      a.download = `${invoice?.reference || 'facture'}${invoice?.onsite_signed_at ? '-signe' : ''}.pdf`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    }
  };

  return (
    <ProtectedRoute>
      <AppLayoutWithOnboarding>
        <div className="space-y-6 sm:p-6">
      {/* Header */}
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 max-w-full items-start gap-4">
          <Button variant="ghost" onClick={() => router.push('/factures')}>
            <ArrowLeft className="h-4 w-4 mr-2" />
            Retour
          </Button>
          <div className="min-w-0">
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              <h1 className="min-w-0 break-all text-2xl font-bold text-gray-900 dark:text-white">
                {invoice.reference}
              </h1>
              <Badge className={STATUS_CONFIG[invoice.status].color}>
                {STATUS_CONFIG[invoice.status].label}
              </Badge>
            </div>
            <p className="text-gray-500 dark:text-gray-400">{invoice.title}</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" onClick={generatePdf} disabled={editing || generatingPdf}>
            {generatingPdf ? <RadarSpinner className="h-4 w-4 mr-2 animate-spin" /> : <Download className="h-4 w-4 mr-2" />}
            {generatingPdf ? 'Chargement…' : invoice.onsite_signed_at ? 'PDF signé' : 'PDF'}
          </Button>
          {pdfUrl && (
            <>
              <Button variant="outline" disabled={editing} onClick={viewPdf}>
                <Eye className="h-4 w-4 mr-2" />
                Voir PDF
              </Button>
              <Button variant="outline" disabled={editing} onClick={downloadPdf}>
                <Download className="h-4 w-4 mr-2" />
                Télécharger
              </Button>
              <Button variant="outline" onClick={saveToDrive} disabled={editing || savingToDrive}>
                <Cloud className="h-4 w-4 mr-2" />
                {savingToDrive ? 'Sauvegarde…' : invoice.onsite_signed_at ? 'Sauver le PDF signé sur Drive' : 'Sauver sur Drive'}
              </Button>
            </>
          )}
          {driveLink && (
            <Button variant="outline" disabled={editing} onClick={openDriveLink}>
              <ExternalLink className="h-4 w-4 mr-2" />
              Voir sur Drive
            </Button>
          )}
          {invoice.onsite_signature_enabled && !invoice.onsite_signed_at && invoice.status !== 'CANCELLED' && !invoice.credited_at && (
            <OnsiteSignatureAction kind="invoices" id={invoice.id} disabled={editing || invoice.status === 'DRAFT'} />
          )}
          {invoice.status === 'DRAFT' && (
            <Button variant="outline" disabled={editing} onClick={() => updateStatus('SENT')}>
              <Send className="h-4 w-4 mr-2" />
              Marquer envoyée
            </Button>
          )}
          {!invoice.credited_at && ['SENT', 'PARTIAL', 'OVERDUE'].includes(invoice.status) && (
            <Button 
              onClick={() => {
                setPayment({ amount: String(remaining), method: 'BANK_TRANSFER' });
                setShowPaymentDialog(true);
              }}
              className="bg-green-600 hover:bg-green-700"
            >
              <CreditCard className="h-4 w-4 mr-2" />
              Enregistrer paiement
            </Button>
          )}
          {isEditable && (
            <Button variant="outline" disabled={saving} onClick={() => {
              if (editing) {
                discardEdits();
                return;
              }
              setOriginalForm({ ...editForm });
              setOriginalItems([...localItems]);
              setEditing(true);
            }}>
              <Edit2 className="h-4 w-4 mr-2" />
              {editing ? 'Quitter' : 'Modifier'}
            </Button>
          )}
        </div>
      </div>

      {hasChanges && <BillingSaveActions saving={saving} onCancel={discardEdits} onSave={saveInvoice} />}

      {invoice.onsite_signature_enabled && (
        <OnsiteSignature
          key={invoice.id}
          kind="invoices"
          id={invoice.id}
          signedAt={invoice.onsite_signed_at}
          blockedReason={editing ? 'Terminez la modification de la facture pour la faire signer.' : invoice.status === 'DRAFT' ? 'Émettez la facture avant de la faire signer.' : invoice.status === 'CANCELLED' || invoice.credited_at ? 'Cette facture est close.' : undefined}
        />
      )}
      {usesSepaMandate(invoice.terms) && !editing && (
        <InvoiceSepaMandate key={invoice.id} id={invoice.id} revision={invoice.updated_at} />
      )}

      {invoice.status === 'DRAFT' && (
        <fieldset disabled={editing} className="min-w-0">
          <InvoiceLegalFields
            key={invoice.id + ':' + invoice.updated_at}
            invoiceId={invoice.id}
            details={invoice.legal_details}
            dueDate={invoice.due_date}
            onSaved={fetchInvoice}
          />
        </fieldset>
      )}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <InvoiceCorrections invoiceId={invoice.id} status={invoice.status} credited={!!invoice.credited_at} onChanged={fetchInvoice}/>
      {/* Main Content */}
        <div className="min-w-0 space-y-6 lg:col-span-2">
          {/* Invoice Info */}
          {editing ? (
            <Card>
              <CardHeader>
                <CardTitle>Informations de la facture</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <Label>Titre</Label>
                    <Input
                      value={editForm.title}
                      onChange={(e) => setEditForm({ ...editForm, title: e.target.value })}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label>Client</Label>
                    <Select 
                      value={editForm.client_id} 
                      onValueChange={(v) => setEditForm({ ...editForm, client_id: v })}
                    >
                      <SelectTrigger>
                        <SelectValue placeholder="Sélectionner" />
                      </SelectTrigger>
                      <SelectContent>
                        {clients.map((client) => (
                          <SelectItem key={client.id} value={client.id.toString()}>
                            {client.company_name || client.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                </div>
                <div className="space-y-2">
                  <Label>Description</Label>
                  <Textarea
                    value={editForm.description}
                    onChange={(e) => setEditForm({ ...editForm, description: e.target.value })}
                  />
                </div>
                <div className="grid grid-cols-3 gap-4">
                  <div className="space-y-2">
                    <Label>Date d'échéance</Label>
                    <Input
                      type="date"
                      value={editForm.due_date}
                      onChange={(e) => setEditForm({ ...editForm, due_date: e.target.value })}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label>TVA (%)</Label>
                    <Input
                      type="number"
                      step="0.01"
                      value={editForm.tax_rate}
                      onChange={(e) => setEditForm({ ...editForm, tax_rate: e.target.value })}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label>Remise (%)</Label>
                    <Input
                      type="number"
                      step="0.01"
                      value={editForm.discount_percent}
                      onChange={(e) => setEditForm({ ...editForm, discount_percent: e.target.value })}
                    />
                  </div>
                </div>
                <InvoicePaymentTermsField
                  value={editForm.terms}
                  onChange={terms => setEditForm(current => ({ ...current, terms }))}
                />
                <div className="space-y-2">
                  <Label>Notes internes</Label>
                  <Textarea
                    value={editForm.notes}
                    onChange={(e) => setEditForm({ ...editForm, notes: e.target.value })}
                  />
                </div>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle>{invoice.title}</CardTitle>
                  <div className="text-sm text-gray-500 space-x-4">
                    <span>
                      <Calendar className="h-4 w-4 inline mr-1" />
                      {formatDate(invoice.issue_date)}
                    </span>
                    {invoice.due_date && (
                      <span className={invoice.status === 'OVERDUE' ? 'text-red-600' : ''}>
                        <Clock className="h-4 w-4 inline mr-1" />
                        Échéance: {formatDate(invoice.due_date)}
                      </span>
                    )}
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                {invoice.description && (
                  <p className="text-gray-600 dark:text-gray-300 mb-4">{invoice.description}</p>
                )}
                {invoice.terms && (
                  <div className="mt-4 p-3 bg-gray-50 dark:bg-gray-800 rounded-lg">
                    <p className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Conditions de règlement</p>
                    <p className="whitespace-pre-wrap break-words text-sm text-gray-600 dark:text-gray-400">{invoice.terms}</p>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {/* Items Table */}
          <BillingDocumentLines
            title="Lignes de la facture"
            emptyMessage="Ajoutez une ligne pour détailler la facture."
            lines={localItems}
            amounts={amounts}
            editor={editing ? {
              add: () => setShowAddItemDialog(true),
              edit: openEditItemDialog,
              remove: deleteItem,
              saving,
            } : undefined}
          />
        </div>

        {/* Sidebar */}
        <div className="space-y-6">
          {/* Payment Status Card */}
          <Card className={invoice.status === 'PAID' ? 'border-green-200 bg-green-50 dark:bg-green-950' : ''}>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <DollarSign className="h-5 w-5" />
                Paiement
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div>
                <div className="flex justify-between text-sm mb-2">
                  <span>Progression</span>
                  <span>{paymentProgress.toFixed(0)}%</span>
                </div>
                <Progress value={paymentProgress} className="h-2" />
              </div>
              <div className="space-y-2">
                <div className="flex justify-between">
                  <span className="text-gray-500">Montant total</span>
                  <span className="font-medium">{formatCurrency(Number(invoice.total))}</span>
                </div>
                <div className="flex justify-between text-green-600">
                  <span>Payé</span>
                  <span className="font-medium">{formatCurrency(Number(invoice.amount_paid))}</span>
                </div>
                {remaining > 0 && (
                  <div className="flex justify-between text-orange-600">
                    <span>Reste à payer</span>
                    <span className="font-medium">{formatCurrency(remaining)}</span>
                  </div>
                )}
              </div>
              {invoice.payment_method && (
                <div className="pt-2 border-t">
                  <span className="text-sm text-gray-500">Mode de paiement: </span>
                  <span className="text-sm">{PAYMENT_METHODS[invoice.payment_method as keyof typeof PAYMENT_METHODS]}</span>
                </div>
              )}
              {invoice.paid_date && (
                <div>
                  <span className="text-sm text-gray-500">Date de paiement: </span>
                  <span className="text-sm">{formatDate(invoice.paid_date)}</span>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Client Card */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                {invoice.client?.company_name ? (
                  <Building2 className="h-5 w-5" />
                ) : (
                  <User className="h-5 w-5" />
                )}
                Client
              </CardTitle>
            </CardHeader>
            <CardContent>
              {invoice.client ? (
                <div className="space-y-2">
                  <p className="font-medium">{invoice.client.company_name || invoice.client.name}</p>
                  {invoice.client.company_name && (
                    <p className="text-sm text-gray-500">{invoice.client.name}</p>
                  )}
                  {invoice.client.email && (
                    <p className="text-sm text-gray-600 dark:text-gray-400">{invoice.client.email}</p>
                  )}
                  {invoice.client.phone && (
                    <p className="text-sm text-gray-600 dark:text-gray-400">{invoice.client.phone}</p>
                  )}
                  {invoice.client.address_line1 && (
                    <div className="text-sm text-gray-600 dark:text-gray-400 pt-2 border-t">
                      <p>{invoice.client.address_line1}</p>
                      <p>{invoice.client.postal_code} {invoice.client.city}</p>
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-gray-500">Aucun client sélectionné</p>
              )}
            </CardContent>
          </Card>

          {/* Overdue Warning */}
          {invoice.status === 'OVERDUE' && (
            <Card className="border-red-200 bg-red-50 dark:bg-red-950">
              <CardContent className="p-4">
                <div className="flex items-center gap-2 text-red-700 dark:text-red-300">
                  <AlertTriangle className="h-5 w-5" />
                  <span className="font-medium">Facture en retard</span>
                </div>
                <p className="text-sm text-red-600 dark:text-red-400 mt-1">
                  L'échéance était le {invoice.due_date && formatDate(invoice.due_date)}
                </p>
              </CardContent>
            </Card>
          )}

          {/* Source Quote */}
          {invoice.source_quote_id && (
            <Card className="border-blue-200 bg-blue-50 dark:bg-blue-950">
              <CardContent className="p-4">
                <div className="flex items-center gap-2 text-blue-700 dark:text-blue-300">
                  <FileCheck className="h-5 w-5" />
                  <span>Créée depuis un devis</span>
                </div>
                <Button 
                  variant="link" 
                  className="text-blue-700 p-0 mt-2"
                  onClick={() => router.push(`/devis/${invoice.source_quote_id}`)}
                >
                  Voir le devis →
                </Button>
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      {/* Add Item Dialog */}
      <Dialog open={showAddItemDialog} onOpenChange={setShowAddItemDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Ajouter une ligne</DialogTitle>
            <DialogDescription>
              Ajoutez une prestation ou un produit à la facture
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label>Description *</Label>
              <Textarea
                placeholder="Description de la prestation..."
                value={newItem.description}
                onChange={(e) => setNewItem({ ...newItem, description: e.target.value })}
              />
            </div>
            <div className="grid grid-cols-3 gap-4">
              <div className="space-y-2">
                <Label>Quantité</Label>
                <Input
                  type="number"
                  step="0.01"
                  value={newItem.quantity}
                  onChange={(e) => setNewItem({ ...newItem, quantity: e.target.value })}
                />
              </div>
              <div className="space-y-2">
                <Label>Unité</Label>
                <Select 
                  value={newItem.unit} 
                  onValueChange={(v) => setNewItem({ ...newItem, unit: v })}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="unité">Unité</SelectItem>
                    <SelectItem value="heure">Heure</SelectItem>
                    <SelectItem value="jour">Jour</SelectItem>
                    <SelectItem value="forfait">Forfait</SelectItem>
                    <SelectItem value="mois">Mois</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label>Prix unitaire HT *</Label>
                <Input
                  type="number"
                  step="0.01"
                  placeholder="0.00"
                  value={newItem.unit_price}
                  onChange={(e) => setNewItem({ ...newItem, unit_price: e.target.value })}
                />
              </div>
            </div>
            {newItem.quantity && newItem.unit_price && (
              <div className="p-3 bg-gray-50 dark:bg-gray-800 rounded-lg">
                <div className="flex justify-between text-sm">
                  <span>Total ligne HT</span>
                  <span className="font-medium">
                    {formatCurrency(parseFloat(newItem.quantity) * parseFloat(newItem.unit_price))}
                  </span>
                </div>
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowAddItemDialog(false)}>
              Annuler
            </Button>
            <Button onClick={addItem}>
              <Plus className="h-4 w-4 mr-2" />
              Ajouter
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Payment Dialog */}
      <Dialog open={showPaymentDialog} onOpenChange={setShowPaymentDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Enregistrer un paiement</DialogTitle>
            <DialogDescription>
              Reste à payer: {formatCurrency(remaining)}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label>Montant payé *</Label>
              <Input
                type="number"
                step="0.01"
                placeholder="0.00"
                value={payment.amount}
                onChange={(e) => setPayment({ ...payment, amount: e.target.value })}
              />
            </div>
            <div className="space-y-2">
              <Label>Mode de paiement</Label>
              <Select 
                value={payment.method} 
                onValueChange={(v) => setPayment({ ...payment, method: v })}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="BANK_TRANSFER">Virement bancaire</SelectItem>
                  <SelectItem value="CHECK">Chèque</SelectItem>
                  <SelectItem value="CARD">Carte bancaire</SelectItem>
                  <SelectItem value="CASH">Espèces</SelectItem>
                  <SelectItem value="OTHER">Autre</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowPaymentDialog(false)}>
              Annuler
            </Button>
            <Button onClick={recordPayment} className="bg-green-600 hover:bg-green-700">
              <Check className="h-4 w-4 mr-2" />
              Enregistrer
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit Item Dialog */}
      <Dialog open={showEditItemDialog} onOpenChange={setShowEditItemDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Modifier la ligne</DialogTitle>
            <DialogDescription>
              Modifiez les détails de cette ligne
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label>Description *</Label>
              <Textarea
                placeholder="Description de la prestation..."
                value={editItem.description}
                onChange={(e) => setEditItem({ ...editItem, description: e.target.value })}
              />
            </div>
            <div className="grid grid-cols-3 gap-4">
              <div className="space-y-2">
                <Label>Quantité</Label>
                <Input
                  type="number"
                  step="0.01"
                  value={editItem.quantity}
                  onChange={(e) => setEditItem({ ...editItem, quantity: e.target.value })}
                />
              </div>
              <div className="space-y-2">
                <Label>Unité</Label>
                <Select 
                  value={editItem.unit} 
                  onValueChange={(v) => setEditItem({ ...editItem, unit: v })}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="unité">Unité</SelectItem>
                    <SelectItem value="heure">Heure</SelectItem>
                    <SelectItem value="jour">Jour</SelectItem>
                    <SelectItem value="forfait">Forfait</SelectItem>
                    <SelectItem value="mois">Mois</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label>Prix unitaire HT *</Label>
                <Input
                  type="number"
                  step="0.01"
                  placeholder="0.00"
                  value={editItem.unit_price}
                  onChange={(e) => setEditItem({ ...editItem, unit_price: e.target.value })}
                />
              </div>
            </div>
            {editItem.quantity && editItem.unit_price && (
              <div className="p-3 bg-gray-50 dark:bg-gray-800 rounded-lg">
                <div className="flex justify-between text-sm">
                  <span>Total ligne HT</span>
                  <span className="font-medium">
                    {formatCurrency(parseFloat(editItem.quantity) * parseFloat(editItem.unit_price))}
                  </span>
                </div>
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowEditItemDialog(false)}>
              Annuler
            </Button>
            <Button onClick={updateItem}>
              <Save className="h-4 w-4 mr-2" />
              Enregistrer
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
        </div>
      </AppLayoutWithOnboarding>
    </ProtectedRoute>
    
  );
}
