'use client';
import { workspaceFetch } from "@/lib/workspace-fetch";

import { Suspense, useState, useEffect } from 'react';
import { useSearchParams } from 'next/navigation';
import { toast } from 'sonner';
import {
  FileText,
  Plus,
  Clock,
  CheckCircle2,
  AlertTriangle,
  User,
  MoreHorizontal,
  X,
  ExternalLink,
  Eye,
  Trash2,
  Edit,
} from 'lucide-react';
import { RadarSpinner } from '@/components/ui/radar-loader';
import Link from 'next/link';
import { AppLayoutWithOnboarding, ProtectedRoute } from "@/components/layout";
import { ProjectPicker } from "@/components/projects/ProjectPicker";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import type { ProjectDirectoryEntry } from "@/lib/project-directory";
import { useSubscriptionStore, useWorkspaceWrite } from "@/store/subscriptionStore";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

interface ProductionItem {
  id: number;
  name: string;
  type?: string;
  status: string;
  due_date?: string;
  days_until_due?: number;
  is_urgent: boolean;
  project_id: number;
  project_name: string;
  client_name: string;
  has_pending_approval: boolean;
  link?: string;
}

interface ProductionColumn {
  status: string;
  label: string;
  items: ProductionItem[];
  count: number;
}

interface ProductionData {
  columns: ProductionColumn[];
  total_items: number;
}

const STATUS_COLORS: Record<string, string> = {
  draft: 'bg-gray-400',
  to_review: 'bg-purple-500',
  changes_requested: 'bg-amber-500',
  approved: 'bg-green-500',
  delivered: 'bg-blue-500',
};

export default function ProductionPage() {
  return (
    <ProtectedRoute>
      <AppLayoutWithOnboarding>
        <Suspense fallback={<p role="status">Chargement de la production…</p>}>
          <ProductionScope />
        </Suspense>
      </AppLayoutWithOnboarding>
    </ProtectedRoute>
  );
}

function ProductionScope() {
  const rawProject = useSearchParams().get('project_id');
  const workspaceId = useSubscriptionStore(state => state.subscription?.workspace_id);
  const parsedProject = Number(rawProject);
  const projectId = rawProject === null ? undefined : parsedProject;
  if (rawProject !== null && (!/^[1-9]\d*$/.test(rawProject) || !Number.isSafeInteger(parsedProject) || parsedProject > 2147483647)) {
    return (
      <div className="space-y-3 rounded-xl border p-5">
        <h1 className="text-xl font-semibold">Production</h1>
        <p role="alert">La référence du projet est invalide.</p>
        <Link href="/production" className="text-primary underline">Voir toute la production</Link>
      </div>
    );
  }
  if (workspaceId === undefined) return null;
  return <ProductionContent key={`${workspaceId}:${projectId ?? 'all'}`} workspaceId={workspaceId} projectId={projectId} />;
}

function ProductionContent({ workspaceId, projectId }: { workspaceId: number; projectId?: number }) {
  const canWrite = useWorkspaceWrite();
  const [data, setData] = useState<ProductionData | null>(null);
  const [scopedProject, setScopedProject] = useState<ProjectDirectoryEntry | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [showAddModal, setShowAddModal] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [createError, setCreateError] = useState('');
  const [draggedItem, setDraggedItem] = useState<ProductionItem | null>(null);
  const [moving, setMoving] = useState(false);
  
  // View/Edit/Delete states
  const [selectedItem, setSelectedItem] = useState<ProductionItem | null>(null);
  const [showViewModal, setShowViewModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [editItem, setEditItem] = useState<{
    name: string;
    type: string;
    due_date: string;
    link: string;
  }>({ name: '', type: '', due_date: '', link: '' });

  // Form state
  const [projectSelection, setProjectSelection] = useState<ProjectDirectoryEntry | null>(null);
  const selectedProject = scopedProject ?? projectSelection;
  const [newDeliverable, setNewDeliverable] = useState({
    name: '',
    type: '',
    due_date: '',
    link: '',
    notes: '',
  });

  const fetchData = async () => {
    setLoadError('');
    try {
      const token = localStorage.getItem('access_token');
      const workspace = `workspace_id=${workspaceId}`;
      const scope = projectId === undefined ? workspace : `${workspace}&project_id=${projectId}`;
      const headers = { Authorization: `Bearer ${token}` };
      const [productionRes, projectRes] = await Promise.all([
        workspaceFetch(`/api/v1/agency/production?${scope}`, { headers }),
        projectId === undefined ? null : workspaceFetch(`/api/v1/agency/projects/${projectId}?${workspace}`, {
          headers,
        }),
      ]);
      
      if (projectRes?.status === 404) {
        setLoadError('Ce projet est introuvable dans cet espace.');
        return;
      }
      if (!productionRes.ok || projectRes?.ok === false) {
        throw new Error('Production indisponible');
      }
      setData(await productionRes.json());
      if (projectRes) {
        setScopedProject(await projectRes.json());
      }
    } catch {
      setLoadError('Impossible de charger la production.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleDragStart = (item: ProductionItem) => {
    setDraggedItem(item);
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
  };

  const moveDeliverable = async (item: ProductionItem, newStatus: string) => {
    if (!canWrite || moving || item.status === newStatus) return;
    setMoving(true);
    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`/api/v1/agency/deliverables/${item.id}/status?status=${encodeURIComponent(newStatus)}`, {
        method: 'PUT',
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (!response.ok) {
        toast.error('Impossible de changer le statut du livrable.');
        return;
      }
      await fetchData();
    } catch {
      toast.error('Impossible de changer le statut du livrable.');
    } finally {
      setMoving(false);
    }
  };

  const handleDrop = (newStatus: string) => {
    if (draggedItem) void moveDeliverable(draggedItem, newStatus);
    setDraggedItem(null);
  };

  const handleCreateDeliverable = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWrite || isCreating || !selectedProject) return;
    setIsCreating(true);
    setCreateError('');
    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`/api/v1/agency/deliverables?workspace_id=${workspaceId}`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...newDeliverable,
          project_id: selectedProject.id,
          due_date: newDeliverable.due_date || null,
        }),
      });
      
      if (!response.ok) throw new Error('Production write failed');
      setShowAddModal(false);
      setProjectSelection(null);
      setNewDeliverable({ name: '', type: '', due_date: '', link: '', notes: '' });
      await fetchData();
    } catch {
      setCreateError('Impossible de créer le livrable. Vérifiez le projet et réessayez.');
    } finally {
      setIsCreating(false);
    }
  };

  const requestApproval = async (deliverableId: number) => {
    try {
      const token = localStorage.getItem('access_token');
      await workspaceFetch('/api/v1/agency/approvals', {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ deliverable_id: deliverableId }),
      });
      
      await fetchData();
    } catch (err) {
      console.error('Failed to request approval:', err);
    }
  };

  const handleViewItem = (item: ProductionItem) => {
    setSelectedItem(item);
    setShowViewModal(true);
  };

  const handleEditItem = (item: ProductionItem) => {
    setSelectedItem(item);
    setEditItem({
      name: item.name,
      type: item.type || '',
      due_date: item.due_date?.slice(0, 10) ?? '',
      link: item.link || '',
    });
    setShowEditModal(true);
  };

  const handleSaveEdit = async () => {
    if (!selectedItem) return;
    const { due_date, ...details } = editItem;
    const previousDate = selectedItem.due_date?.slice(0, 10) ?? '';
    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`/api/v1/agency/deliverables/${selectedItem.id}`, {
        method: 'PUT',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...details,
          ...(due_date !== previousDate ? { due_date: due_date || null } : {}),
        }),
      });
      if (response.ok) {
        setShowEditModal(false);
        setSelectedItem(null);
        await fetchData();
      }
    } catch (err) {
      console.error('Failed to update deliverable:', err);
    }
  };

  const handleDeleteItem = async (item: ProductionItem) => {
    if (!confirm(`Supprimer le livrable "${item.name}" ?`)) return;
    try {
      const token = localStorage.getItem('access_token');
      await workspaceFetch(`/api/v1/agency/deliverables/${item.id}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` },
      });
      await fetchData();
    } catch (err) {
      console.error('Failed to delete deliverable:', err);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-96">
        <RadarSpinner className="h-8 w-8 animate-spin text-primary" />
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="space-y-3 rounded-xl border bg-card p-5">
        <h1 className="text-xl font-semibold">Production</h1>
        <p role="alert">{loadError}</p>
        {projectId !== undefined && <Link href="/production" className="block text-primary underline">Voir toute la production</Link>}
        <button type="button" className="rounded-lg border px-3 py-2" onClick={() => void fetchData()}>Réessayer</button>
      </div>
    );
  }

  const totalItems = data?.total_items ?? 0;
  const selectedStatus = data?.columns.find(column => column.status === selectedItem?.status);

  return (
    <div className="h-full flex flex-col">
      <Dialog
        open={canWrite && showAddModal}
        onOpenChange={open => {
          if (!isCreating) {
            setCreateError('');
            setShowAddModal(open);
          }
        }}
      >
      {/* Header */}
      <div className="px-6 py-4 bg-white border-b border-gray-200">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Production</h1>
            {projectId !== undefined && (
              <p className="flex flex-wrap items-baseline gap-2 text-sm text-muted-foreground">
                <Link href={`/projects/${projectId}`} className="font-medium text-primary underline">{scopedProject?.name}</Link>
                <Link href="/production" className="underline">Voir toute la production</Link>
              </p>
            )}
            <p className="text-gray-600">
              {totalItems} {totalItems > 1 ? 'livrables' : 'livrable'} en cours
            </p>
          </div>
          {canWrite && (
            <DialogTrigger asChild>
              <button type="button" className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90">
                <Plus className="h-4 w-4" />
                Nouveau livrable
              </button>
            </DialogTrigger>
          )}
        </div>
      </div>

      {/* Kanban Board */}
      <div className="flex-1 overflow-x-auto p-6">
        <div className="flex gap-4 h-full min-w-max">
          {data?.columns.map((column) => (
            <div
              key={column.status}
              className="w-80 flex flex-col bg-gray-50 rounded-xl"
              onDragOver={canWrite ? handleDragOver : undefined}
              onDrop={canWrite ? () => handleDrop(column.status) : undefined}
            >
              {/* Column Header */}
              <div className="p-4 border-b border-gray-200">
                <div className="flex items-center gap-2">
                  <div className={`w-3 h-3 rounded-full ${STATUS_COLORS[column.status]}`} />
                  <h3 className="font-semibold text-gray-900">{column.label}</h3>
                  <span className="text-sm text-gray-500 bg-gray-200 px-2 py-0.5 rounded-full">
                    {column.count}
                  </span>
                </div>
              </div>

              {/* Cards */}
              <div className="flex-1 p-3 space-y-3 overflow-y-auto max-h-[calc(100vh-280px)]">
                {column.items.map((item) => (
                  <div
                    key={item.id}
                    draggable={canWrite}
                    onDragStart={canWrite ? () => handleDragStart(item) : undefined}
                    onDragEnd={canWrite ? () => setDraggedItem(null) : undefined}
                    className={`bg-white rounded-lg shadow-sm border p-4 hover:shadow-md transition-shadow ${canWrite ? 'cursor-move' : ''} ${
                      item.is_urgent ? 'border-amber-300' : 'border-gray-100'
                    } ${draggedItem?.id === item.id ? 'opacity-50' : ''}`}
                  >
                    <div className="flex items-start justify-between mb-2">
                      <h4 className="font-medium text-gray-900 line-clamp-2">{item.name}</h4>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <button aria-label={`Actions pour ${item.name}`} className="grid h-8 w-8 shrink-0 place-items-center rounded hover:bg-gray-100">
                            <MoreHorizontal className="h-4 w-4 text-gray-400" />
                          </button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onClick={() => handleViewItem(item)}>
                            <Eye className="h-4 w-4 mr-2" />
                            Voir détails
                          </DropdownMenuItem>
                          {canWrite && (
                            <>
                              <DropdownMenuItem onClick={() => handleEditItem(item)}>
                                <Edit className="h-4 w-4 mr-2" />
                                Modifier
                              </DropdownMenuItem>
                              <DropdownMenuSub>
                                <DropdownMenuSubTrigger disabled={moving}>Changer le statut</DropdownMenuSubTrigger>
                                <DropdownMenuSubContent>
                                  {data.columns.filter((target) => target.status !== item.status).map((target) => (
                                    <DropdownMenuItem
                                      key={target.status}
                                      onSelect={() => void moveDeliverable(item, target.status)}
                                    >
                                      {target.label}
                                    </DropdownMenuItem>
                                  ))}
                                </DropdownMenuSubContent>
                              </DropdownMenuSub>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem className="text-red-600" onClick={() => handleDeleteItem(item)}>
                                <Trash2 className="h-4 w-4 mr-2" />
                                Supprimer
                              </DropdownMenuItem>
                            </>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                    
                    <p className="text-sm text-gray-600 mb-2">
                      {item.project_name}
                    </p>
                    
                    <p className="text-xs text-gray-400 mb-3">
                      {item.client_name}
                    </p>
                    
                    {item.type && (
                      <span className="text-xs px-2 py-0.5 bg-gray-100 text-gray-600 rounded mb-2 inline-block">
                        {item.type}
                      </span>
                    )}
                    
                    <div className="flex items-center justify-between mt-3 pt-3 border-t border-gray-100">
                      {item.days_until_due !== undefined && item.days_until_due !== null ? (
                        <span className={`text-xs flex items-center gap-1 ${
                          item.days_until_due < 0 ? 'text-red-500' :
                          item.days_until_due <= 3 ? 'text-amber-500' : 
                          'text-gray-500'
                        }`}>
                          <Clock className="h-3 w-3" />
                          {item.days_until_due < 0 
                            ? `${Math.abs(item.days_until_due)}j en retard`
                            : `${item.days_until_due}j restants`
                          }
                        </span>
                      ) : (
                        <span className="text-xs text-gray-400">—</span>
                      )}
                      
                      <div className="flex items-center gap-1">
                        {item.link && (
                          <a
                            href={item.link}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="p-1 hover:bg-gray-100 rounded text-gray-400 hover:text-gray-600"
                          >
                            <ExternalLink className="h-4 w-4" />
                          </a>
                        )}
                        
                        {item.has_pending_approval && (
                          <span className="text-xs px-2 py-0.5 bg-purple-100 text-purple-600 rounded flex items-center gap-1">
                            <Eye className="h-3 w-3" />
                            En attente
                          </span>
                        )}
                      </div>
                    </div>
                    
                    {/* Quick actions */}
                    {canWrite && column.status === 'draft' && !item.has_pending_approval && (
                      <button
                        onClick={() => requestApproval(item.id)}
                        className="mt-3 w-full text-sm py-1.5 bg-purple-50 text-purple-600 rounded hover:bg-purple-100 transition-colors"
                      >
                        Demander validation
                      </button>
                    )}
                  </div>
                ))}
                
                {column.items.length === 0 && (
                  <div className="text-center py-8 text-gray-400">
                    <FileText className="h-8 w-8 mx-auto mb-2 opacity-50" />
                    <p className="text-sm">Aucun livrable</p>
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

        <DialogContent closeLabel="Fermer" className="w-11/12 max-h-[90dvh] overflow-y-auto rounded-xl">
          <DialogTitle>Nouveau livrable</DialogTitle>
          <form onSubmit={handleCreateDeliverable} className="space-y-4">
              <div>
                <label htmlFor="deliverable-name" className="block text-sm font-medium mb-1">
                  Nom *
                </label>
                <input
                  id="deliverable-name"
                  type="text"
                  required
                  value={newDeliverable.name}
                  onChange={(e) => setNewDeliverable({ ...newDeliverable, name: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  placeholder="Ex: Vidéo teaser 30s"
                />
              </div>
              
              {scopedProject ? (
                <div>
                  <label htmlFor="deliverable-project" className="block text-sm font-medium mb-1">Projet *</label>
                  <select id="deliverable-project" value={scopedProject.id} disabled className="w-full rounded-lg border bg-background px-3 py-2">
                    <option value={scopedProject.id}>{scopedProject.name}</option>
                  </select>
                </div>
              ) : (
                <ProjectPicker id="deliverable-project" workspaceId={workspaceId} value={projectSelection} onChange={setProjectSelection} disabled={isCreating} />
              )}
              
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label htmlFor="deliverable-type" className="block text-sm font-medium mb-1">
                    Type
                  </label>
                  <select
                    id="deliverable-type"
                    value={newDeliverable.type}
                    onChange={(e) => setNewDeliverable({ ...newDeliverable, type: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  >
                    <option value="">Sélectionner</option>
                    <option value="video">Vidéo</option>
                    <option value="photo">Photo</option>
                    <option value="design">Design</option>
                    <option value="document">Document</option>
                    <option value="audio">Audio</option>
                    <option value="other">Autre</option>
                  </select>
                </div>
                
                <div>
                  <label htmlFor="deliverable-due" className="block text-sm font-medium mb-1">
                    Date limite
                  </label>
                  <input
                    id="deliverable-due"
                    type="date"
                    value={newDeliverable.due_date}
                    onChange={(e) => setNewDeliverable({ ...newDeliverable, due_date: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  />
                </div>
              </div>
              
              <div>
                <label htmlFor="deliverable-link" className="block text-sm font-medium mb-1">
                  Lien (Google Drive, Figma, etc.)
                </label>
                <input
                  id="deliverable-link"
                  type="url"
                  value={newDeliverable.link}
                  onChange={(e) => setNewDeliverable({ ...newDeliverable, link: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  placeholder="https://..."
                />
              </div>
              
              {createError && <p role="alert" className="text-sm text-destructive">{createError}</p>}
              <div className="flex flex-wrap justify-end gap-3 pt-4 border-t border-gray-200">
                <button
                  type="button"
                  disabled={isCreating}
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 text-gray-700 hover:bg-gray-100 rounded-lg"
                >
                  Annuler
                </button>
                <button
                  type="submit"
                  disabled={isCreating || !selectedProject}
                  className="px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90 disabled:opacity-50"
                >
                  {isCreating ? 'Création…' : 'Créer le livrable'}
                </button>
              </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* View Deliverable Modal */}
      {showViewModal && selectedItem && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4">
            <div className="flex items-center justify-between p-4 border-b border-gray-200">
              <h2 className="text-lg font-semibold">Détails du livrable</h2>
              <button
                aria-label="Fermer"
                onClick={() => { setShowViewModal(false); setSelectedItem(null); }}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-500">Nom</label>
                <p className="text-gray-900 font-medium">{selectedItem.name}</p>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-500">Projet</label>
                  <p className="text-gray-900">{selectedItem.project_name}</p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-500">Client</label>
                  <p className="text-gray-900">{selectedItem.client_name}</p>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-500">Type</label>
                  <p className="text-gray-900">{selectedItem.type || '-'}</p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-500">Statut</label>
                  <div className="flex items-center gap-2">
                    <div className={`w-3 h-3 rounded-full ${STATUS_COLORS[selectedItem.status]}`} />
                    <span className="text-gray-900">{selectedStatus?.label ?? "Statut inconnu"}</span>
                  </div>
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-500">Date limite</label>
                <p className="text-gray-900">
                  {selectedItem.due_date 
                    ? new Date(selectedItem.due_date).toLocaleDateString('fr-FR')
                    : 'Non définie'}
                </p>
              </div>
              {selectedItem.link && (
                <div>
                  <label className="block text-sm font-medium text-gray-500">Lien</label>
                  <a 
                    href={selectedItem.link} 
                    target="_blank" 
                    rel="noopener noreferrer"
                    className="text-purple-600 hover:underline flex items-center gap-1"
                  >
                    <ExternalLink className="h-4 w-4" />
                    Ouvrir le lien
                  </a>
                </div>
              )}
            </div>
            {canWrite && (
              <div className="flex justify-end gap-3 p-4 border-t border-gray-200">
                <button
                  onClick={() => { setShowViewModal(false); handleEditItem(selectedItem); }}
                  className="px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90"
                >
                  Modifier
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Edit Deliverable Modal */}
      {canWrite && showEditModal && selectedItem && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4">
            <div className="flex items-center justify-between p-4 border-b border-gray-200">
              <h2 className="text-lg font-semibold">Modifier le livrable</h2>
              <button
                onClick={() => { setShowEditModal(false); setSelectedItem(null); }}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Nom *</label>
                <input
                  type="text"
                  value={editItem.name}
                  onChange={(e) => setEditItem({ ...editItem, name: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Type</label>
                  <select
                    value={editItem.type}
                    onChange={(e) => setEditItem({ ...editItem, type: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  >
                    <option value="">Sélectionner</option>
                    <option value="video">Vidéo</option>
                    <option value="photo">Photo</option>
                    <option value="design">Design</option>
                    <option value="document">Document</option>
                    <option value="audio">Audio</option>
                    <option value="other">Autre</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="edit-deliverable-date" className="block text-sm font-medium text-gray-700 mb-1">Date limite</label>
                  <input
                    id="edit-deliverable-date"
                    type="date"
                    value={editItem.due_date}
                    onChange={(e) => setEditItem({ ...editItem, due_date: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  />
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Lien</label>
                <input
                  type="url"
                  value={editItem.link}
                  onChange={(e) => setEditItem({ ...editItem, link: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  placeholder="https://..."
                />
              </div>
            </div>
            <div className="flex justify-end gap-3 p-4 border-t border-gray-200">
              <button
                onClick={() => { setShowEditModal(false); setSelectedItem(null); }}
                className="px-4 py-2 text-gray-700 hover:bg-gray-100 rounded-lg"
              >
                Annuler
              </button>
              <button
                onClick={handleSaveEdit}
                className="px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90"
              >
                Enregistrer
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
