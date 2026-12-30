'use client';
import { workspaceFetch } from "@/lib/workspace-fetch";

import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Calendar as CalendarIcon,
  Plus,
  ChevronLeft,
  ChevronRight,
  X,
  MapPin,
  Clock,
} from 'lucide-react';
import { RadarSpinner } from '@/components/ui/radar-loader';
import { AppLayoutWithOnboarding, ProtectedRoute } from "@/components/layout";
import { ProjectPicker } from "@/components/projects/ProjectPicker";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import type { ProjectDirectoryEntry } from "@/lib/project-directory";
import { useSubscriptionStore, useWorkspaceWrite } from "@/store/subscriptionStore";

interface CalendarEvent {
  id: number;
  project_id?: number;
  title: string;
  type: string;
  start: string;
  end?: string;
  all_day: boolean;
  location?: string;
  notes?: string;
  project_name?: string;
  client_name?: string;
}

const EVENT_COLORS: Record<string, string> = {
  shoot: 'bg-red-500',
  delivery: 'bg-green-500',
  meeting: 'bg-blue-500',
  deadline: 'bg-amber-500',
  other: 'bg-purple-500',
};

const EVENT_LABELS: Record<string, string> = {
  shoot: 'Tournage',
  delivery: 'Livraison',
  meeting: 'Réunion',
  deadline: 'Deadline',
  other: 'Autre',
};
const calendarEndpoint = '/api/v1/agency/calendar';

export default function CalendarPage() {
  const workspaceId = useSubscriptionStore(state => state.subscription?.workspace_id);
  return (
    <ProtectedRoute>
      <AppLayoutWithOnboarding>
        {workspaceId !== undefined && <CalendarContent key={workspaceId} workspaceId={workspaceId} />}
      </AppLayoutWithOnboarding>
    </ProtectedRoute>
  );
}

function localCalendarDate(date: Date) {
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}

function CalendarContent({ workspaceId }: { workspaceId: number }) {
  const canWrite = useWorkspaceWrite();
  const cache = useQueryClient();
  const calendarKey = ['agency-calendar', workspaceId];
  const createTrigger = useRef<HTMLButtonElement | null>(null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const [selectedDate, setSelectedDate] = useState<Date>(new Date());
  const [currentMonth, setCurrentMonth] = useState(new Date());
  const [selectedProject, setSelectedProject] = useState<ProjectDirectoryEntry | null>(null);

  // Form state
  const [newEvent, setNewEvent] = useState({
    title: '',
    type: 'other',
    start: '',
    end: '',
    all_day: false,
    location: '',
    notes: '',
  });

  const startDate = localCalendarDate(new Date(currentMonth.getFullYear(), currentMonth.getMonth() - 1, 1));
  const endDate = localCalendarDate(new Date(currentMonth.getFullYear(), currentMonth.getMonth() + 2, 0));
  const calendar = useQuery<CalendarEvent[]>({
    queryKey: [...calendarKey, startDate, endDate],
    queryFn: async ({ signal }) => {
      const token = localStorage.getItem('access_token');
      const params = new URLSearchParams({
        workspace_id: String(workspaceId),
        start_date: `${startDate}T00:00:00`,
        end_date: `${endDate}T23:59:59.999999`,
      });
      const response = await workspaceFetch(`${calendarEndpoint}?${params}`, {
        headers: { Authorization: `Bearer ${token}` },
        signal,
      });
      if (!response.ok) throw new Error('Impossible de charger le calendrier.');
      return response.json();
    },
  });
  const events = calendar.data ?? [];

  const openEventForm = (event: React.MouseEvent<HTMLButtonElement>) => {
    if (!canWrite) return;
    createTrigger.current = event.currentTarget;
    setCreateError('');
    setNewEvent((event) => ({ ...event, start: `${localCalendarDate(selectedDate)}T09:00` }));
    setShowAddModal(true);
  };

  const handleCreateEvent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWrite || creating) return;
    setCreating(true);
    setCreateError('');

    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`${calendarEndpoint}?workspace_id=${workspaceId}`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          ...newEvent,
          project_id: selectedProject?.id ?? null,
          end: newEvent.end || null,
        }),
      });
      
      if (!response.ok) throw new Error(`Calendar creation failed with HTTP ${response.status}`);

      chooseMonth(new Date(newEvent.start));
      setShowAddModal(false);
      setSelectedProject(null);
      setNewEvent({ title: '', type: 'other', start: '', end: '', all_day: false, location: '', notes: '' });
      await cache.invalidateQueries({ queryKey: calendarKey });
    } catch {
      setCreateError('Impossible de créer l’événement. Réessayez.');
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteEvent = async (eventId: number) => {
    if (!canWrite || deleting || !confirm('Supprimer cet événement ?')) return;
    setDeleting(true);
    setDeleteError('');
    try {
      const token = localStorage.getItem('access_token');
      const response = await workspaceFetch(`${calendarEndpoint}/${eventId}?workspace_id=${workspaceId}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` },
      });
      if (!response.ok) throw new Error('Calendar deletion failed');
      await cache.invalidateQueries({ queryKey: calendarKey });
    } catch {
      setDeleteError('Impossible de supprimer l’événement. Réessayez.');
    } finally {
      setDeleting(false);
    }
  };

  // Calendar helpers
  const getDaysInMonth = (date: Date) => {
    const year = date.getFullYear();
    const month = date.getMonth();
    const firstDay = new Date(year, month, 1);
    const lastDay = new Date(year, month + 1, 0);
    const days: Date[] = [];
    
    // Add padding days from previous month
    const startPadding = firstDay.getDay() === 0 ? 6 : firstDay.getDay() - 1;
    for (let i = startPadding - 1; i >= 0; i--) {
      days.push(new Date(year, month, -i));
    }
    
    // Add days of current month
    for (let i = 1; i <= lastDay.getDate(); i++) {
      days.push(new Date(year, month, i));
    }
    
    // Add padding days from next month
    const endPadding = 42 - days.length;
    for (let i = 1; i <= endPadding; i++) {
      days.push(new Date(year, month + 1, i));
    }
    
    return days;
  };

  const getEventsForDate = (date: Date) => {
    return events.filter((event) => {
      const eventDate = new Date(event.start);
      return (
        eventDate.getFullYear() === date.getFullYear() &&
        eventDate.getMonth() === date.getMonth() &&
        eventDate.getDate() === date.getDate()
      );
    });
  };

  const formatDate = (date: Date) => {
    return date.toLocaleDateString('fr-FR', {
      weekday: 'long',
      day: 'numeric',
      month: 'long',
      year: 'numeric',
    });
  };

  const formatTime = (dateString: string) => {
    return new Date(dateString).toLocaleTimeString('fr-FR', {
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const days = getDaysInMonth(currentMonth);
  const selectedDateEvents = getEventsForDate(selectedDate);

  const chooseMonth = (date: Date) => {
    setCurrentMonth(date);
    setSelectedDate(date);
    setDeleteError('');
  };

  const isToday = (date: Date) => {
    const today = new Date();
    return (
      date.getDate() === today.getDate() &&
      date.getMonth() === today.getMonth() &&
      date.getFullYear() === today.getFullYear()
    );
  };

  const isSelected = (date: Date) => {
    return (
      date.getDate() === selectedDate.getDate() &&
      date.getMonth() === selectedDate.getMonth() &&
      date.getFullYear() === selectedDate.getFullYear()
    );
  };

  const isCurrentMonth = (date: Date) => {
    return date.getMonth() === currentMonth.getMonth();
  };

  return (
    <div className="p-4 sm:p-6 flex flex-col">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Calendrier</h1>
          {calendar.data && <p className="text-gray-600">{events.filter((event) => isCurrentMonth(new Date(event.start))).length} événements ce mois</p>}
        </div>
        {canWrite && <button
          type="button"
          onClick={openEventForm}
          className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90"
        >
          <Plus className="h-4 w-4" />
          Nouvel événement
        </button>}
      </div>
      {calendar.isError && (
        <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm text-destructive">
          Impossible de charger le calendrier.
          <button type="button" className="underline" onClick={() => void calendar.refetch()}>Réessayer</button>
        </div>
      )}

      <div className="flex flex-col gap-6 lg:flex-row">
        {/* Calendar Grid */}
        <div className="min-w-0 flex-1 bg-white rounded-xl border border-gray-100 p-4">
          {/* Month Navigation */}
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold text-gray-900">
              {currentMonth.toLocaleDateString('fr-FR', { month: 'long', year: 'numeric' })}
            </h2>
            <div className="flex items-center gap-2">
              <button
                onClick={() => chooseMonth(new Date())}
                className="px-3 py-1 text-sm text-purple-600 hover:bg-purple-50 rounded"
              >
                Aujourd'hui
              </button>
              <button
                aria-label="Mois précédent"
                onClick={() => chooseMonth(new Date(currentMonth.getFullYear(), currentMonth.getMonth() - 1, 1))}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <ChevronLeft className="h-5 w-5" />
              </button>
              <button
                aria-label="Mois suivant"
                onClick={() => chooseMonth(new Date(currentMonth.getFullYear(), currentMonth.getMonth() + 1, 1))}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <ChevronRight className="h-5 w-5" />
              </button>
            </div>
          </div>

          {/* Days Header */}
          <div className="grid grid-cols-7 mb-2">
            {['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim'].map((day) => (
              <div key={day} className="text-center text-sm font-medium text-gray-500 py-2">
                {day}
              </div>
            ))}
          </div>

          {/* Days Grid */}
          <div className="grid grid-cols-7 gap-1">
            {days.map((date, i) => {
              const dayEvents = getEventsForDate(date);
              const hasEvents = dayEvents.length > 0;
              
              return (
                <button
                  key={i}
                  onClick={() => { setSelectedDate(date); setDeleteError(''); }}
                  aria-label={formatDate(date)}
                  aria-pressed={isSelected(date)}
                  className={`
                    aspect-square p-1 rounded-lg text-sm transition-colors relative
                    ${isCurrentMonth(date) ? 'text-gray-900' : 'text-gray-400'}
                    ${isSelected(date) ? 'bg-purple-100 text-purple-700' : 'hover:bg-gray-50'}
                    ${isToday(date) ? 'font-bold ring-2 ring-purple-500' : ''}
                  `}
                >
                  <span>{date.getDate()}</span>
                  {hasEvents && (
                    <div className="absolute bottom-1 left-1/2 -translate-x-1/2 flex gap-0.5">
                      {dayEvents.slice(0, 3).map((event, j) => (
                        <div
                          key={j}
                          className={`w-1.5 h-1.5 rounded-full ${EVENT_COLORS[event.type]}`}
                        />
                      ))}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Selected Day Events */}
        <div className="w-full lg:w-80 lg:shrink-0 bg-white rounded-xl border border-gray-100 p-4 flex flex-col">
          <h3 className="font-semibold text-gray-900 mb-4">
            {formatDate(selectedDate)}
          </h3>
          {deleteError && <p role="alert" className="mb-3 text-sm text-destructive">{deleteError}</p>}
          
          <div className="flex-1 overflow-y-auto space-y-3">
            {calendar.isPending ? (
              <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <RadarSpinner className="h-4 w-4 animate-spin" /> Chargement des événements…
              </p>
            ) : calendar.isError && !calendar.data ? null : selectedDateEvents.length === 0 ? (
              <div className="text-center py-8 text-gray-500">
                <CalendarIcon className="h-8 w-8 mx-auto mb-2 text-gray-300" />
                <p className="text-sm">Aucun événement</p>
              </div>
            ) : (
              selectedDateEvents.map((event) => (
                <div
                  key={event.id}
                  className="bg-gray-50 rounded-lg p-3 group"
                >
                  <div className="flex items-start justify-between">
                    <div className="flex items-center gap-2">
                      <div className={`w-3 h-3 rounded-full ${EVENT_COLORS[event.type]}`} />
                      <span className="text-xs text-gray-500">{EVENT_LABELS[event.type]}</span>
                    </div>
                    {canWrite && <button
                      type="button"
                      disabled={deleting}
                      onClick={() => handleDeleteEvent(event.id)}
                      aria-label={`Supprimer ${event.title}`}
                      className="inline-flex h-9 w-9 items-center justify-center rounded hover:bg-gray-200"
                    >
                      <X className="h-4 w-4 text-gray-600" />
                    </button>}
                  </div>
                  
                  <h4 className="font-medium text-gray-900 mt-1">{event.title}</h4>
                  
                  {event.project_name && (
                    <p className="text-sm text-gray-600 mt-1">{event.project_name}</p>
                  )}
                  
                  <div className="flex items-center gap-3 mt-2 text-xs text-gray-500">
                    {!event.all_day && (
                      <span className="flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        {formatTime(event.start)}
                      </span>
                    )}
                    {event.location && (
                      <span className="flex items-center gap-1">
                        <MapPin className="h-3 w-3" />
                        {event.location}
                      </span>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
          
          {canWrite && <button
            type="button"
            onClick={openEventForm}
            className="mt-4 w-full py-2 text-sm text-purple-600 bg-purple-50 rounded-lg hover:bg-purple-100 transition-colors flex items-center justify-center gap-1"
          >
            <Plus className="h-4 w-4" />
            Ajouter un événement
          </button>}
        </div>
      </div>

      <Dialog
        open={canWrite && showAddModal}
        onOpenChange={open => { if (!creating) setShowAddModal(open); }}
      >
        <DialogContent
          closeLabel="Fermer"
          className="w-11/12 max-h-[90dvh] overflow-y-auto rounded-xl"
          onCloseAutoFocus={event => {
            event.preventDefault();
            createTrigger.current?.focus();
          }}
        >
          <DialogTitle>Nouvel événement</DialogTitle>
          <form onSubmit={handleCreateEvent} className="space-y-4">
              <div>
                <label htmlFor="calendar-event-name" className="block text-sm font-medium mb-1">
                  Titre *
                </label>
                <input
                  id="calendar-event-name"
                  type="text"
                  required
                  value={newEvent.title}
                  onChange={(e) => setNewEvent({ ...newEvent, title: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  placeholder="Ex: Tournage clip"
                />
              </div>
              
              <div>
                  <label htmlFor="calendar-event-type" className="block text-sm font-medium mb-1">
                    Type
                  </label>
                  <select
                    id="calendar-event-type"
                    value={newEvent.type}
                    onChange={(e) => setNewEvent({ ...newEvent, type: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  >
                    <option value="shoot">Tournage</option>
                    <option value="delivery">Livraison</option>
                    <option value="meeting">Réunion</option>
                    <option value="deadline">Deadline</option>
                    <option value="other">Autre</option>
                  </select>
              </div>
              <ProjectPicker id="calendar-event-project" workspaceId={workspaceId} optional value={selectedProject} onChange={setSelectedProject} disabled={creating} />
              
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="calendar-event-start" className="block text-sm font-medium mb-1">
                    Date/heure début *
                  </label>
                  <input
                    id="calendar-event-start"
                    type="datetime-local"
                    required
                    value={newEvent.start}
                    onChange={(e) => setNewEvent({ ...newEvent, start: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  />
                </div>
                
                <div>
                  <label htmlFor="calendar-event-end" className="block text-sm font-medium mb-1">
                    Date/heure fin
                  </label>
                  <input
                    id="calendar-event-end"
                    type="datetime-local"
                    value={newEvent.end}
                    onChange={(e) => setNewEvent({ ...newEvent, end: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  />
                </div>
              </div>
              
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="all_day"
                  checked={newEvent.all_day}
                  onChange={(e) => setNewEvent({ ...newEvent, all_day: e.target.checked })}
                  className="rounded text-purple-600 focus:ring-purple-500"
                />
                <label htmlFor="all_day" className="text-sm text-gray-700">
                  Journée entière
                </label>
              </div>
              
              <div>
                <label htmlFor="calendar-event-location" className="block text-sm font-medium mb-1">
                  Lieu
                </label>
                <input
                  id="calendar-event-location"
                  type="text"
                  value={newEvent.location}
                  onChange={(e) => setNewEvent({ ...newEvent, location: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  placeholder="Ex: Studio Paris"
                />
              </div>
              
              <div>
                <label htmlFor="calendar-event-notes" className="block text-sm font-medium mb-1">
                  Notes
                </label>
                <textarea
                  id="calendar-event-notes"
                  value={newEvent.notes}
                  onChange={(e) => setNewEvent({ ...newEvent, notes: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-purple-500"
                  rows={2}
                  placeholder="Notes additionnelles..."
                />
              </div>
              
              {createError && <p role="alert" className="text-sm text-red-700">{createError}</p>}
              <div className="flex flex-wrap justify-end gap-3 pt-4 border-t border-gray-200">
                <button
                  type="button"
                  disabled={creating}
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 text-gray-700 hover:bg-gray-100 rounded-lg"
                >
                  Annuler
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="px-4 py-2 bg-primary text-primary-foreground rounded-xl hover:bg-primary/90 disabled:opacity-50"
                >
                  Créer l'événement
                </button>
              </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
