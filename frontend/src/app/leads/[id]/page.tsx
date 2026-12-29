"use client";

import { RadarSpinner } from '@/components/ui/radar-loader';
import { SafeHtml } from "@/components/ui/safe-html";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams, useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import {
  ArrowLeft,
  ExternalLink,
  Mail,
  Phone,
  Calendar,
  Euro,
  MapPin,
  Building,
  Clock,
  Tag,
  FileText,
  CheckCircle,
  Circle,
  Plus,
  Send,
} from "lucide-react";
import { AppLayout, ProtectedRoute } from "@/components/layout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  DialogFooter,
} from "@/components/ui/dialog";
import { opportunitiesApi } from "@/lib/api";
import { DossierPanel } from "@/components/dossier/DossierPanel";
import {
  formatCurrency,
  formatDate,
  formatDateTime,
  formatRelativeDate,
  getCategoryLabel,
  getScoreColor,
  getScoreBgColor,
  OPPORTUNITY_STATUSES,
} from "@/lib/utils";
import type { Opportunity, OpportunityNote, OpportunityTask } from "@/lib/types";

function LeadDetailContent() {
  const params = useParams();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [noteContent, setNoteContent] = useState("");
  const [taskDialogOpen, setTaskDialogOpen] = useState(false);

  const id = params.id as string;

  // Helper: vérifier si une date est valide (après 1900)
  const isValidDate = (dateStr: string | null | undefined): boolean => {
    if (!dateStr) return false;
    const date = new Date(dateStr);
    return date.getFullYear() > 1900;
  };

  // Helper: nettoyer le HTML pour l'affichage
  const stripHtml = (html: string): string => {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    return doc.body.textContent || '';
  };

  const { data: opportunity, isLoading } = useQuery<Opportunity>({
    queryKey: ["opportunity", id],
    queryFn: () => opportunitiesApi.getOne(id),
  });

  const { data: notes, isError: notesUnavailable } = useQuery<OpportunityNote[]>({
    queryKey: ["opportunity", id, "notes"],
    queryFn: () => opportunitiesApi.getNotes(id),
    enabled: !!opportunity,
  });

  const { data: tasks, isError: tasksUnavailable } = useQuery<OpportunityTask[]>({
    queryKey: ["opportunity", id, "tasks"],
    queryFn: () => opportunitiesApi.getTasks(id),
    enabled: !!opportunity,
  });

  // Update status mutation
  const updateMutation = useMutation({
    mutationFn: (data: Record<string, unknown>) =>
      opportunitiesApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["opportunity", id] });
      queryClient.invalidateQueries({ queryKey: ["leads"] });
    },
  });

  // Add note mutation
  const addNoteMutation = useMutation({
    mutationFn: (content: string) =>
      opportunitiesApi.addNote(id, { content }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["opportunity", id, "notes"] });
      setNoteContent("");
    },
  });

  // Add task mutation
  const addTaskMutation = useMutation({
    mutationFn: (data: Record<string, unknown>) =>
      opportunitiesApi.addTask(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["opportunity", id, "tasks"] });
      setTaskDialogOpen(false);
    },
  });

  // Toggle task mutation
  const toggleTaskMutation = useMutation({
    mutationFn: ({ taskId, status }: { taskId: number; status: "TODO" | "DONE" }) =>
      opportunitiesApi.updateTask(id, taskId, { status }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["opportunity", id, "tasks"] });
    },
  });

  const handleStatusChange = (status: string) => {
    updateMutation.mutate({ status });
  };

  const handleAddNote = () => {
    if (noteContent.trim() && !addNoteMutation.isPending) {
      addNoteMutation.mutate(noteContent.trim());
    }
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <RadarSpinner className="h-12 w-12 text-primary mx-auto" />
      </div>
    );
  }

  if (!opportunity) {
    return (
      <div className="text-center py-12">
        <p className="text-muted-foreground">Lead non trouvé</p>
        <Button className="mt-4" onClick={() => router.push("/leads")}>
          Retour à la liste
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Back button */}
      <Button variant="ghost" onClick={() => router.push("/leads")}>
        <ArrowLeft className="h-4 w-4 mr-2" />
        Retour
      </Button>

      {/* Header */}
      <div className="flex flex-col lg:flex-row gap-6">
        {/* Main info */}
        <div className="flex-1">
          <div className="flex items-start gap-4">
            {/* Score */}
            <div
              className={`flex-shrink-0 w-20 h-20 rounded-xl flex flex-col items-center justify-center ${getScoreBgColor(
                opportunity.score
              )}`}
            >
              <span className={`text-3xl font-bold ${getScoreColor(opportunity.score)}`}>
                {opportunity.score?.toFixed(0) || 0}
              </span>
              <span className="text-xs text-muted-foreground">score</span>
            </div>

            <div className="flex-1">
              <h1 className="text-2xl font-bold">{opportunity.title}</h1>
              
              <div className="flex flex-wrap items-center gap-2 mt-2">
                {/* Status dropdown */}
                <Select
                  value={opportunity.status}
                  onValueChange={handleStatusChange}
                  disabled={updateMutation.isPending}
                >
                  <SelectTrigger aria-label="Statut du lead" className="w-[150px]">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {OPPORTUNITY_STATUSES.map((option) => (
                      <SelectItem key={option.value} value={option.value}>
                        {option.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {updateMutation.isError && <p role="alert" className="text-sm text-destructive">Le statut n’a pas pu être enregistré.</p>}

                {opportunity.category && (
                  <Badge variant="outline">
                    <Tag className="h-3 w-3 mr-1" />
                    {getCategoryLabel(opportunity.category)}
                  </Badge>
                )}

                <Badge variant="secondary">
                  {opportunity.source_type.toUpperCase()}
                </Badge>

                {opportunity.url_primary && (
                  <Button variant="outline" size="sm" asChild>
                    <a
                      href={opportunity.url_primary}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <ExternalLink className="h-4 w-4 mr-1" />
                      Voir la source
                    </a>
                  </Button>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Quick info cards */}
        <div className="flex flex-wrap gap-4 lg:w-auto">
          {(opportunity.budget_amount || opportunity.budget_hint) && (
            <Card className="flex-1 min-w-[150px]">
              <CardContent className="p-4">
                <div className="flex items-center gap-2 text-muted-foreground text-sm">
                  <Euro className="h-4 w-4" />
                  Budget
                </div>
                <p className="text-xl font-bold text-green-600 mt-1">
                  {opportunity.budget_hint || formatCurrency(opportunity.budget_amount)}
                </p>
              </CardContent>
            </Card>
          )}

          {isValidDate(opportunity.deadline_at) && (
            <Card className="flex-1 min-w-[150px]">
              <CardContent className="p-4">
                <div className="flex items-center gap-2 text-muted-foreground text-sm">
                  <Clock className="h-4 w-4" />
                  Deadline
                </div>
                <p className="text-xl font-bold text-orange-600 mt-1">
                  {formatRelativeDate(opportunity.deadline_at)}
                </p>
                <p className="text-xs text-muted-foreground">
                  {formatDate(opportunity.deadline_at)}
                </p>
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      {/* Tabs */}
      <Tabs defaultValue="details" className="space-y-4">
        <TabsList>
          <TabsTrigger value="details">Détails</TabsTrigger>
          <TabsTrigger value="dossier">
            Dossier
          </TabsTrigger>
          <TabsTrigger value="notes">
            Notes ({notes?.length || 0})
          </TabsTrigger>
          <TabsTrigger value="tasks">
            Tâches ({tasks?.length || 0})
          </TabsTrigger>
          <TabsTrigger value="score">Score</TabsTrigger>
        </TabsList>

        {/* Details Tab */}
        <TabsContent value="details" className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Description */}
            <Card>
              <CardHeader>
                <CardTitle>Description</CardTitle>
              </CardHeader>
              <CardContent>
                {opportunity.description ? (
                  opportunity.description.includes('<') ? (
                    <SafeHtml className="text-sm leading-relaxed [&>p]:mb-4 [&>h2]:text-lg [&>h2]:font-bold [&>h2]:mt-6 [&>h2]:mb-3 [&>a]:text-primary [&>a]:underline [&_strong]:font-semibold [&_img]:max-w-full [&_img]:rounded-lg [&_figure]:my-4 [&_figcaption]:text-xs [&_figcaption]:text-muted-foreground [&_figcaption]:mt-2" html={opportunity.description} />
                  ) : (
                    <p className="whitespace-pre-wrap">{opportunity.description}</p>
                  )
                ) : (
                  <p className="text-muted-foreground">Aucune description</p>
                )}
              </CardContent>
            </Card>

            {/* Info */}
            <Card>
              <CardHeader>
                <CardTitle>Informations</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                {opportunity.organization_name && (
                  <div className="flex items-center gap-2">
                    <Building className="h-4 w-4 text-muted-foreground" />
                    <span>{opportunity.organization_name}</span>
                  </div>
                )}
                {opportunity.region && (
                  <div className="flex items-center gap-2">
                    <MapPin className="h-4 w-4 text-muted-foreground" />
                    <span>{opportunity.region}</span>
                  </div>
                )}
                {opportunity.event_date_start && (
                  <div className="flex items-center gap-2">
                    <Calendar className="h-4 w-4 text-muted-foreground" />
                    <span>
                      Événement: {formatDate(opportunity.event_date_start)}
                      {opportunity.event_date_end &&
                        ` - ${formatDate(opportunity.event_date_end)}`}
                    </span>
                  </div>
                )}
                {opportunity.contact_email && (
                  <div className="flex items-center gap-2">
                    <Mail className="h-4 w-4 text-muted-foreground" />
                    <a
                      href={`mailto:${opportunity.contact_email}`}
                      className="text-primary hover:underline"
                    >
                      {opportunity.contact_email}
                    </a>
                  </div>
                )}
                {opportunity.contact_phone && (
                  <div className="flex items-center gap-2">
                    <Phone className="h-4 w-4 text-muted-foreground" />
                    <a
                      href={`tel:${opportunity.contact_phone}`}
                      className="text-primary hover:underline"
                    >
                      {opportunity.contact_phone}
                    </a>
                  </div>
                )}
                {opportunity.contact_name && (
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground">Contact:</span>
                    <span>{opportunity.contact_name}</span>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {/* Raw content */}
          {opportunity.raw_content && (
            <Card>
              <CardHeader>
                <CardTitle>Contenu brut</CardTitle>
              </CardHeader>
              <CardContent>
                <ScrollArea className="h-[300px]">
                  <pre className="text-sm whitespace-pre-wrap font-mono">
                    {opportunity.raw_content}
                  </pre>
                </ScrollArea>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* Dossier Tab */}
        <TabsContent value="dossier" className="space-y-4">
          <DossierPanel
            opportunityId={id.toString()}
            opportunityTitle={opportunity.title}
          />
        </TabsContent>

        {/* Notes Tab */}
        <TabsContent value="notes" className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Ajouter une note</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex gap-2">
                <Input
                  placeholder="Votre note..."
                  value={noteContent}
                  onChange={(e) => setNoteContent(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleAddNote()}
                />
                <Button aria-label="Ajouter la note" onClick={handleAddNote} disabled={addNoteMutation.isPending || !noteContent.trim()}>
                  <Send className="h-4 w-4" />
                </Button>
              </div>
              {addNoteMutation.isError && <p role="alert" className="mt-2 text-sm text-destructive">La note n’a pas pu être enregistrée.</p>}
            </CardContent>
          </Card>

          <div className="space-y-3">
            {notesUnavailable && <p role="alert">Impossible de charger les notes.</p>}
            {notes?.length === 0 ? (
              <p className="text-center text-muted-foreground py-8">
                Aucune note pour le moment
              </p>
            ) : (
              notes?.map((note) => (
                <Card key={note.id}>
                  <CardContent className="p-4">
                    <p className="text-xs text-muted-foreground">{formatDateTime(note.created_at)}</p>
                    <p className="mt-2 whitespace-pre-wrap">{note.content}</p>
                  </CardContent>
                </Card>
              ))
            )}
          </div>
        </TabsContent>

        {/* Tasks Tab */}
        <TabsContent value="tasks" className="space-y-4">
          <div className="flex justify-end">
            <Dialog open={taskDialogOpen} onOpenChange={setTaskDialogOpen}>
              <DialogTrigger asChild>
                <Button>
                  <Plus className="h-4 w-4 mr-2" />
                  Nouvelle tâche
                </Button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Nouvelle tâche</DialogTitle>
                </DialogHeader>
                <TaskForm
                  onSubmit={(data) => addTaskMutation.mutate(data)}
                  isLoading={addTaskMutation.isPending}
                />
                {addTaskMutation.isError && <p role="alert" className="text-sm text-destructive">La tâche n’a pas pu être créée.</p>}
              </DialogContent>
            </Dialog>
          </div>

          <div className="space-y-3">
            {tasksUnavailable && <p role="alert">Impossible de charger les tâches.</p>}
            {toggleTaskMutation.isError && <p role="alert">La tâche n’a pas pu être mise à jour.</p>}
            {tasks?.length === 0 ? (
              <p className="text-center text-muted-foreground py-8">
                Aucune tâche pour le moment
              </p>
            ) : (
              tasks?.map((task) => (
                <Card key={task.id}>
                  <CardContent className="p-4">
                    <div className="flex items-start gap-3">
                      <button
                        type="button"
                        aria-label={task.status === "DONE" ? `Rouvrir ${task.title}` : `Terminer ${task.title}`}
                        disabled={toggleTaskMutation.isPending}
                        onClick={() =>
                          toggleTaskMutation.mutate({
                            taskId: task.id,
                            status: task.status === "DONE" ? "TODO" : "DONE",
                          })
                        }
                        className="mt-1"
                      >
                        {task.status === "DONE" ? (
                          <CheckCircle className="h-5 w-5 text-green-600" />
                        ) : (
                          <Circle className="h-5 w-5 text-muted-foreground" />
                        )}
                      </button>
                      <div className="flex-1">
                        <p
                          className={`font-medium ${
                            task.status === "DONE" ? "line-through text-muted-foreground" : ""
                          }`}
                        >
                          {task.title}
                        </p>
                        {task.description && (
                          <p className="text-sm text-muted-foreground mt-1">
                            {task.description}
                          </p>
                        )}
                        {task.due_date && (
                          <p className="text-xs text-orange-600 mt-1">
                            <Clock className="h-3 w-3 inline mr-1" />
                            <time dateTime={task.due_date} title={formatDateTime(task.due_date)}>
                              {formatRelativeDate(task.due_date)}
                            </time>
                          </p>
                        )}
                      </div>
                    </div>
                  </CardContent>
                </Card>
              ))
            )}
          </div>
        </TabsContent>

        {/* Score Tab */}
        <TabsContent value="score">
          <Card>
            <CardHeader>
              <CardTitle>Détail du score</CardTitle>
            </CardHeader>
            <CardContent>
              {opportunity.score_breakdown?.length ? (
                <div className="space-y-2">
                  {opportunity.score_breakdown.map((item, index) => (
                    <div
                      key={index}
                      className="flex items-center justify-between p-2 rounded bg-muted"
                    >
                      <span>{item.label}</span>
                      <span
                        className={`font-medium ${
                          item.points > 0 ? "text-green-600" : "text-red-600"
                        }`}
                      >
                        {item.points > 0 ? "+" : ""}
                        {item.points}
                      </span>
                    </div>
                  ))}
                  <div className="flex items-center justify-between p-2 rounded bg-primary/10 font-bold">
                    <span>Total</span>
                    <span className={getScoreColor(opportunity.score)}>
                      {opportunity.score?.toFixed(0) || 0}
                    </span>
                  </div>
                </div>
              ) : (
                <p className="text-muted-foreground">
                  Aucun détail de score disponible
                </p>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* Timeline */}
      <Card>
        <CardHeader>
          <CardTitle>Historique</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="space-y-4">
            <div className="flex gap-3">
              <div className="w-2 h-2 mt-2 rounded-full bg-primary" />
              <div>
                <p className="font-medium">Opportunité créée</p>
                <p className="text-sm text-muted-foreground">
                  {formatDateTime(opportunity.created_at)}
                </p>
              </div>
            </div>
            {opportunity.ingested_at !== opportunity.created_at && (
              <div className="flex gap-3">
                <div className="w-2 h-2 mt-2 rounded-full bg-blue-500" />
                <div>
                  <p className="font-medium">Ingérée</p>
                  <p className="text-sm text-muted-foreground">
                    {formatDateTime(opportunity.ingested_at)}
                  </p>
                </div>
              </div>
            )}
            {opportunity.updated_at && opportunity.updated_at !== opportunity.created_at && (
              <div className="flex gap-3">
                <div className="w-2 h-2 mt-2 rounded-full bg-yellow-500" />
                <div>
                  <p className="font-medium">Dernière mise à jour</p>
                  <p className="text-sm text-muted-foreground">
                    {formatDateTime(opportunity.updated_at)}
                  </p>
                </div>
              </div>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function TaskForm({
  onSubmit,
  isLoading,
}: {
  onSubmit: (data: Record<string, unknown>) => void;
  isLoading: boolean;
}) {
  const { register, handleSubmit } = useForm<{ title: string; description: string; due_date: string }>();

  return (
    <form onSubmit={handleSubmit(({ due_date, ...task }) => onSubmit({ ...task, due_date: due_date || null }))} className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor="title">Titre</Label>
        <Input id="title" required maxLength={255} {...register("title", { required: true })} />
      </div>
      <div className="space-y-2">
        <Label htmlFor="description">Description</Label>
        <Input id="description" {...register("description")} />
      </div>
      <div className="space-y-2">
        <Label htmlFor="due_date">Date limite</Label>
        <Input id="due_date" type="datetime-local" {...register("due_date")} />
      </div>
      <DialogFooter>
        <Button type="submit" disabled={isLoading}>
          {isLoading ? "Création..." : "Créer la tâche"}
        </Button>
      </DialogFooter>
    </form>
  );
}

export default function LeadDetailPage() {
  return (
    <ProtectedRoute>
      <AppLayout>
        <LeadDetailContent />
      </AppLayout>
    </ProtectedRoute>
  );
}
