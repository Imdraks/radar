'use client';
import { useToast } from "@/components/ui/toaster";
import { workspaceFetch } from "@/lib/workspace-fetch";

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  FolderOpen,
  Plus,
  Calendar,
  Users,
  MoreHorizontal,
  X,
  Search,
  ArrowUpRight,
  AlertTriangle,
  CheckCircle2,
  Clock,
  DollarSign,
  Trash2,
  Edit,
  Eye,
} from 'lucide-react';
import { RadarSpinner } from '@/components/ui/radar-loader';
import Link from 'next/link';
import { AppLayoutWithOnboarding, ProtectedRoute } from "@/components/layout";
import { useFeature, useSubscriptionStore, useWorkspaceWrite } from "@/store/subscriptionStore";
import { ClientPicker } from "@/components/clients/ClientPicker";
import type { ClientDirectoryEntry } from "@/lib/client-directory";
import { useDebounce } from "@/lib/performance";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

interface Project {
  id: number;
  name: string;
  status: string;
  client_id: number;
  client_name?: string;
  deadline?: string;
  days_until_deadline?: number;
  is_urgent: boolean;
  progress_percent: number;
  deliverables_count: number;
  deliverables_approved: number;
}

interface Deal {
  id: number;
  title: string;
  client_name?: string;
}

const STATUS_CONFIG: Record<string, { label: string; color: string; bgColor: string }> = {
  active: { label: 'Actif', color: 'text-green-600', bgColor: 'bg-green-50' },
  blocked: { label: 'Bloqué', color: 'text-red-600', bgColor: 'bg-red-50' },
  delivered: { label: 'Livré', color: 'text-blue-600', bgColor: 'bg-blue-50' },
  archived: { label: 'Archivé', color: 'text-gray-600', bgColor: 'bg-gray-50' },
};

const projectsPerPage = 24;

export default function ProjectsPage() {
  const workspaceId = useSubscriptionStore(state => state.subscription?.workspace_id);
  return (
    <ProtectedRoute>
      <AppLayoutWithOnboarding>
        {workspaceId !== undefined && <ProjectsContent key={workspaceId} workspaceId={workspaceId} />}
      </AppLayoutWithOnboarding>
    </ProtectedRoute>
  );
}

function ProjectsContent({ workspaceId }: { workspaceId: number }) {
  const canWrite = useWorkspaceWrite();
  const hasClients = useFeature('clients');
  const queryClient = useQueryClient();
  const projectsKey = ['project-directory', workspaceId];
  const { addToast } = useToast();
  const router = useRouter();
  const [showAddModal, setShowAddModal] = useState(false);
  const [filterStatus, setFilterStatus] = useState<string>('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  
  // View/Edit/Delete states
  const [selectedProject, setSelectedProject] = useState<Project | null>(null);
  const [showViewModal, setShowViewModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [editProject, setEditProject] = useState<{
    name: string;
    status: string;
    client: ClientDirectoryEntry | null;
    deadline: string;
  }>({ name: '', status: '', client: null, deadline: '' });

  // Form state
  const [newProject, setNewProject] = useState({
    name: '',
    client: null as ClientDirectoryEntry | null,
    deal_id: '',
    deadline: '',
    budget: '',
    description: '',
  });

  const term = useDebounce(search.trim());
  const waitingForSearch = term !== search.trim();
  const directory = useQuery<{ items: Project[]; total: number }>({
    queryKey: [...projectsKey, filterStatus, term, page],
    enabled: !waitingForSearch,
    queryFn: async ({ signal }) => {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`/api/v1/agency/projects/search?workspace_id=${workspaceId}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ search: term, status: filterStatus || null, skip: page * projectsPerPage, limit: projectsPerPage }),
        signal,
      });
      if (!response.ok) throw new Error('Impossible de charger les projets.');
      return response.json();
    },
  });
  const { data: deals = [] } = useQuery<Deal[]>({
    queryKey: ['project-won-deals', workspaceId],
    enabled: showAddModal && canWrite && hasClients,
    queryFn: async ({ signal }) => {
      const response = await workspaceFetch(`/api/v1/agency/deals?status=won&workspace_id=${workspaceId}`, {
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
        signal,
      });
      if (!response.ok) throw new Error('Impossible de charger les dossiers gagnés.');
      return response.json();
    },
  });
  const projects = waitingForSearch ? [] : directory.data?.items ?? [];
  const total = waitingForSearch ? undefined : directory.data?.total;
  const hasMore = total !== undefined && (page + 1) * projectsPerPage < total;
  const loading = waitingForSearch || directory.isPending;

  useEffect(() => {
    if (!waitingForSearch && page > 0 && directory.data?.items.length === 0) setPage(page - 1);
  }, [page, directory.data, waitingForSearch]);

  const refreshProjects = () => queryClient.invalidateQueries({ queryKey: projectsKey });

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    const { client, ...fields } = newProject;
    
    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch('/api/v1/agency/projects', {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...fields,
          client_id: client?.id ?? null,
          deal_id: newProject.deal_id ? parseInt(newProject.deal_id) : null,
          budget: newProject.budget ? parseFloat(newProject.budget) : null,
          deadline: newProject.deadline || null,
        }),
      });
      
      if (response.ok) {
        addToast({ type: 'success', title: 'Projet créé' });
        setShowAddModal(false);
        setNewProject({ name: '', client: null, deal_id: '', deadline: '', budget: '', description: '' });
        await refreshProjects();
      } else {
        addToast({ type: 'error', title: 'Le projet n’a pas pu être créé', description: 'Vérifiez les champs et vos droits, puis réessayez.' });
      }
    } catch (err) {
      addToast({ type: 'error', title: 'Connexion impossible', description: 'Le projet n’a pas été confirmé. Réessayez lorsque la connexion est rétablie.' });
      console.error('Failed to create project:', err);
    }
  };

  const handleViewProject = (project: Project) => {
    setSelectedProject(project);
    setShowViewModal(true);
  };

  const handleEditProject = (project: Project) => {
    setSelectedProject(project);
    setEditProject({
      name: project.name,
      status: project.status,
      client: project.client_id ? { id: project.client_id, name: project.client_name ?? 'Client lié' } : null,
      deadline: project.deadline || '',
    });
    setShowEditModal(true);
  };

  const handleSaveEdit = async () => {
    if (!selectedProject) return;
    const { client, ...fields } = editProject;
    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`/api/v1/agency/projects/${selectedProject.id}`, {
        method: 'PUT',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...fields,
          client_id: client?.id,
          deadline: editProject.deadline || null,
        }),
      });
      if (response.ok) {
        addToast({ type: 'success', title: 'Projet mis à jour' });
        setShowEditModal(false);
        setSelectedProject(null);
        await refreshProjects();
      } else {
        addToast({ type: 'error', title: 'Le projet n’a pas pu être enregistré' });
      }
    } catch (err) {
      addToast({ type: 'error', title: 'Connexion impossible', description: 'Les modifications n’ont pas été confirmées.' });
      console.error('Failed to update project:', err);
    }
  };

  const handleDeleteProject = async (project: Project) => {
    if (!confirm(`Supprimer le projet "${project.name}" ?`)) return;
    try {
      const token = localStorage.getItem('access_token');
      await workspaceFetch(`/api/v1/agency/projects/${project.id}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` },
      });
      await refreshProjects();
    } catch (err) {
      console.error('Failed to delete project:', err);
    }
  };

  const formatCurrency = (value: number) => {
    return new Intl.NumberFormat('fr-FR', {
      style: 'currency',
      currency: 'EUR',
      minimumFractionDigits: 0,
    }).format(value);
  };

  return (
    <div className="space-y-7">
      {/* Header */}
      <div className="radar-screen-header radar-screen-intro">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Projets</h1>
          {total !== undefined && <p className="text-gray-600">{total} {total > 1 ? 'projets' : 'projet'}</p>}
        </div>
        {canWrite && (
          <button
            onClick={() => setShowAddModal(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90"
          >
            <Plus className="h-4 w-4" />
            Nouveau projet
          </button>
        )}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-4 rounded-2xl border bg-card p-4">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(0); }}
            maxLength={255}
            aria-label="Rechercher un projet"
            placeholder="Rechercher un projet..."
            className="w-full pl-10 pr-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
          />
        </div>
        
        <select
          value={filterStatus}
          onChange={(e) => { setFilterStatus(e.target.value); setPage(0); }}
          aria-label="Statut du projet"
          className="px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
        >
          <option value="">Tous les statuts</option>
          <option value="active">Actifs</option>
          <option value="blocked">Bloqués</option>
          <option value="delivered">Livrés</option>
          <option value="archived">Archivés</option>
        </select>
      </div>

      {/* Projects Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4" aria-busy={loading}>
        {loading && (
          <div className="col-span-full flex justify-center py-12" role="status" aria-label="Chargement des projets">
            <RadarSpinner className="h-8 w-8 animate-spin text-primary" />
          </div>
        )}
        {!loading && directory.isError && (
          <div className="col-span-full flex flex-wrap items-center gap-3 text-sm" role="alert">
            Impossible de charger les projets.
            <button type="button" className="underline" onClick={() => void directory.refetch()}>Réessayer</button>
          </div>
        )}
        {projects.map((project) => {
          const statusConfig = STATUS_CONFIG[project.status] || STATUS_CONFIG.active;
          
          return (
            <div
              key={project.id}
              onClick={() => router.push(`/projects/${project.id}`)}
              className={`bg-white rounded-xl border p-5 hover:shadow-md transition-shadow cursor-pointer ${
                project.is_urgent ? 'border-amber-300' : 'border-gray-100'
              }`}
            >
              <div className="flex items-start justify-between mb-3">
                <div className="flex items-center gap-2">
                  <span className={`text-xs px-2 py-1 rounded-full ${statusConfig.bgColor} ${statusConfig.color}`}>
                    {statusConfig.label}
                  </span>
                  {project.is_urgent && (
                    <AlertTriangle className="h-4 w-4 text-amber-500" />
                  )}
                </div>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button 
                      className="p-1 hover:bg-gray-100 rounded"
                      aria-label={`Actions pour ${project.name}`}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <MoreHorizontal className="h-4 w-4 text-gray-400" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" onClick={(e) => e.stopPropagation()}>
                    <DropdownMenuItem onClick={() => handleViewProject(project)}>
                      <Eye className="h-4 w-4 mr-2" />
                      Voir détails
                    </DropdownMenuItem>
                    {canWrite && (
                      <>
                        <DropdownMenuItem onClick={() => handleEditProject(project)}>
                          <Edit className="h-4 w-4 mr-2" />
                          Modifier
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem className="text-red-600" onClick={() => handleDeleteProject(project)}>
                          <Trash2 className="h-4 w-4 mr-2" />
                          Supprimer
                        </DropdownMenuItem>
                      </>
                    )}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              
              <h3 className="font-semibold text-gray-900 mb-1">{project.name}</h3>
              
              {project.client_name && (
                <p className="text-sm text-gray-500 mb-3 flex items-center gap-1">
                  <Users className="h-3 w-3" />
                  {project.client_name}
                </p>
              )}
              
              {/* Progress Bar */}
              <div className="mb-4">
                {project.deliverables_count === 0 ? (
                  <>
                    <div className="text-sm text-gray-500 mb-1">Aucun livrable défini</div>
                    <div className="h-2 bg-gray-200 rounded-full opacity-50" />
                  </>
                ) : (
                  <>
                    <div className="flex items-center justify-between text-sm mb-1">
                      <span className="text-gray-600">Progression</span>
                      <span className={`font-medium ${
                        project.progress_percent === 100 ? 'text-green-600' :
                        project.progress_percent >= 70 ? 'text-orange-500' :
                        project.progress_percent >= 30 ? 'text-blue-600' :
                        'text-gray-600'
                      }`}>
                        {project.progress_percent}%
                      </span>
                    </div>
                    <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all ${
                          project.progress_percent === 100 ? 'bg-green-500' :
                          project.progress_percent >= 70 ? 'bg-orange-500' :
                          project.progress_percent >= 30 ? 'bg-blue-500' :
                          'bg-gray-400'
                        }`}
                        style={{ width: `${project.progress_percent}%` }}
                      />
                    </div>
                    <p className="text-xs text-gray-500 mt-1">
                      {project.deliverables_approved} / {project.deliverables_count} livrables validés
                    </p>
                  </>
                )}
              </div>
              
              <div className="flex items-center justify-between pt-3 border-t border-gray-100">
                {project.days_until_deadline !== undefined && project.days_until_deadline !== null ? (
                  <span className={`text-xs flex items-center gap-1 ${
                    project.days_until_deadline < 0 ? 'text-red-500' :
                    project.days_until_deadline <= 3 ? 'text-amber-500' : 
                    'text-gray-500'
                  }`}>
                    <Calendar className="h-3 w-3" />
                    {project.days_until_deadline < 0 
                      ? `${Math.abs(project.days_until_deadline)}j en retard`
                      : `${project.days_until_deadline}j restants`
                    }
                  </span>
                ) : (
                  <span className="text-xs text-gray-400">Pas de deadline</span>
                )}
                
                <Link
                  href={`/production?project_id=${project.id}`}
                  aria-label={`Production de ${project.name}`}
                  onClick={event => event.stopPropagation()}
                  className="text-sm text-purple-600 hover:text-purple-700 flex items-center gap-1"
                >
                  Production <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>
            </div>
          );
        })}
        
        {!loading && !directory.isError && projects.length === 0 && (
          <div className="col-span-full text-center py-12 text-gray-500">
            <FolderOpen className="h-12 w-12 mx-auto mb-4 text-gray-300" />
            <p>Aucun projet trouvé</p>
          </div>
        )}
      </div>
      {(page > 0 || hasMore) && !directory.isError && (
        <nav className="flex flex-wrap items-center justify-between gap-3 text-sm" aria-label="Pagination projets">
          <button type="button" className="rounded-lg border px-3 py-2 disabled:opacity-50"
            disabled={page === 0 || loading || directory.isFetching} onClick={() => setPage(page - 1)}>
            Page précédente
          </button>
          <span aria-live="polite">Page {page + 1}</span>
          <button type="button" className="rounded-lg border px-3 py-2 disabled:opacity-50"
            disabled={!hasMore || loading || directory.isFetching} onClick={() => setPage(page + 1)}>
            Page suivante
          </button>
        </nav>
      )}

      {/* Add Project Modal */}
      {canWrite && showAddModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div role="dialog" aria-labelledby="create-project-title"
            className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 max-h-[90dvh] overflow-y-auto">
            <div className="flex items-center justify-between p-4 border-b border-gray-200">
              <h2 id="create-project-title" className="text-lg font-semibold">Nouveau projet</h2>
              <button
                aria-label="Fermer"
                onClick={() => setShowAddModal(false)}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            
            <form onSubmit={handleCreateProject} className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Nom du projet *
                </label>
                <input
                  type="text"
                  required
                  value={newProject.name}
                  onChange={(e) => setNewProject({ ...newProject, name: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  placeholder="Ex: Campagne Summer 2025"
                />
              </div>
              
              <ClientPicker id="create-project-client" allowInternal value={newProject.client}
                onChange={client => setNewProject(previous => ({ ...previous, client }))} />
              
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Deal associé (optionnel)
                </label>
                <select
                  value={newProject.deal_id}
                  onChange={(e) => setNewProject({ ...newProject, deal_id: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                >
                  <option value="">Aucun deal</option>
                  {deals.map((deal) => (
                    <option key={deal.id} value={deal.id}>
                      {deal.title} {deal.client_name && `- ${deal.client_name}`}
                    </option>
                  ))}
                </select>
              </div>
              
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">
                    Deadline
                  </label>
                  <input
                    type="date"
                    value={newProject.deadline}
                    onChange={(e) => setNewProject({ ...newProject, deadline: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  />
                </div>
                
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">
                    Budget (€)
                  </label>
                  <input
                    type="number"
                    value={newProject.budget}
                    onChange={(e) => setNewProject({ ...newProject, budget: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                    placeholder="5000"
                  />
                </div>
              </div>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Description
                </label>
                <textarea
                  value={newProject.description}
                  onChange={(e) => setNewProject({ ...newProject, description: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  rows={3}
                  placeholder="Description du projet..."
                />
              </div>
              
              <div className="flex justify-end gap-3 pt-4 border-t border-gray-200">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 text-gray-700 hover:bg-gray-100 rounded-lg"
                >
                  Annuler
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90"
                >
                  Créer le projet
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* View Project Modal */}
      {showViewModal && selectedProject && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4">
            <div className="flex items-center justify-between p-4 border-b border-gray-200">
              <h2 className="text-lg font-semibold">Détails du projet</h2>
              <button
                onClick={() => { setShowViewModal(false); setSelectedProject(null); }}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-500">Nom</label>
                <p className="text-gray-900 font-medium">{selectedProject.name}</p>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-500">Client</label>
                  <p className="text-gray-900">{selectedProject.client_name || '-'}</p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-500">Statut</label>
                  <span className={`text-xs px-2 py-1 rounded-full ${
                    STATUS_CONFIG[selectedProject.status]?.bgColor || 'bg-gray-100'
                  } ${STATUS_CONFIG[selectedProject.status]?.color || 'text-gray-600'}`}>
                    {STATUS_CONFIG[selectedProject.status]?.label || selectedProject.status}
                  </span>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-500">Deadline</label>
                  <p className="text-gray-900">
                    {selectedProject.deadline 
                      ? new Date(selectedProject.deadline).toLocaleDateString('fr-FR')
                      : 'Non définie'}
                  </p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-500">Progression</label>
                  {selectedProject.deliverables_count === 0 ? (
                    <p className="text-gray-500 italic">Aucun livrable</p>
                  ) : (
                    <p className={`font-medium ${
                      selectedProject.progress_percent === 100 ? 'text-green-600' :
                      selectedProject.progress_percent >= 70 ? 'text-orange-500' :
                      selectedProject.progress_percent >= 30 ? 'text-blue-600' :
                      'text-gray-600'
                    }`}>
                      {selectedProject.progress_percent}%
                    </p>
                  )}
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-500">Livrables</label>
                {selectedProject.deliverables_count === 0 ? (
                  <p className="text-gray-500 italic">Aucun livrable défini</p>
                ) : (
                  <p className="text-gray-900">
                    {selectedProject.deliverables_approved} / {selectedProject.deliverables_count} validés
                  </p>
                )}
              </div>
            </div>
            {canWrite && (
              <div className="flex justify-end gap-3 p-4 border-t border-gray-200">
                <button
                  onClick={() => { setShowViewModal(false); handleEditProject(selectedProject); }}
                  className="px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90"
                >
                  Modifier
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Edit Project Modal */}
      {canWrite && showEditModal && selectedProject && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div role="dialog" aria-labelledby="edit-project-title"
            className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 max-h-[90dvh] overflow-y-auto">
            <div className="flex items-center justify-between p-4 border-b border-gray-200">
              <h2 id="edit-project-title" className="text-lg font-semibold">Modifier le projet</h2>
              <button
                aria-label="Fermer"
                onClick={() => { setShowEditModal(false); setSelectedProject(null); }}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-4 space-y-4">
              <div>
                <label htmlFor="edit-project-name" className="block text-sm font-medium text-gray-700 mb-1">Nom *</label>
                <input
                  id="edit-project-name"
                  type="text"
                  value={editProject.name}
                  onChange={(e) => setEditProject({ ...editProject, name: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Statut</label>
                  <select
                    value={editProject.status}
                    onChange={(e) => setEditProject({ ...editProject, status: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  >
                    <option value="active">Actif</option>
                    <option value="blocked">Bloqué</option>
                    <option value="delivered">Livré</option>
                    <option value="archived">Archivé</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Deadline</label>
                  <input
                    type="date"
                    value={editProject.deadline}
                    onChange={(e) => setEditProject({ ...editProject, deadline: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  />
                </div>
              </div>
              <ClientPicker id="edit-project-client" value={editProject.client}
                onChange={client => setEditProject(previous => ({ ...previous, client }))} />
            </div>
            <div className="flex justify-end gap-3 p-4 border-t border-gray-200">
              <button
                onClick={() => { setShowEditModal(false); setSelectedProject(null); }}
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
