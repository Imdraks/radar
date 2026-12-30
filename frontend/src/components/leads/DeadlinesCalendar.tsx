"use client";

import { useState, useMemo, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  format,
  startOfMonth,
  endOfMonth,
  startOfWeek,
  endOfWeek,
  startOfDay,
  eachDayOfInterval,
  isSameMonth,
  isToday,
  isValid,
  addDays,
  addMonths,
  subMonths,
  parseISO,
} from "date-fns";
import { fr } from "date-fns/locale";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { opportunitiesApi, googleCalendarApi, GoogleCalendarEvent } from "@/lib/api";
import { useAuthStore } from "@/store/auth";
import { useSubscriptionStore } from "@/store/subscriptionStore";
import { formatCurrency, getScoreColor } from "@/lib/utils";
import {
  ChevronLeft,
  ChevronRight,
  Calendar as CalendarIcon,
  Building2,
  ExternalLink,
} from 'lucide-react';
import { RadarSpinner } from '@/components/ui/radar-loader';
import Link from "next/link";

interface CalendarDeadline {
  id: number;
  title: string;
  deadline_at: string;
  organization: string | null;
  budget_amount: string | number | null;
  budget_currency: string;
  score: number;
}

interface CalendarItem {
  id: string;
  title: string;
  type: "deadline" | "google";
  opportunity?: CalendarDeadline;
  googleEvent?: GoogleCalendarEvent;
  score?: number;
}

interface CalendarDayProps {
  date: Date;
  items: CalendarItem[];
  isCurrentMonth: boolean;
  onDayClick: (date: Date, trigger: HTMLButtonElement) => void;
}

function getItemColor(item: CalendarItem): string {
  if (item.type === "google") {
    return "bg-blue-500";
  }
  return getScoreColor(item.score);
}

function CalendarDay({
  date,
  items,
  isCurrentMonth,
  onDayClick,
}: CalendarDayProps) {
  const hasItems = items.length > 0;
  const isCurrentDay = isToday(date);
  const urgentCount = items.filter((i) => i.type === "deadline" && (i.score ?? 0) >= 10).length;
  const googleCount = items.filter((i) => i.type === "google").length;
  const dateLabel = format(date, "EEEE d MMMM yyyy", { locale: fr });

  return (
    <button
      type="button"
      aria-label={`${dateLabel}, ${items.length} ${items.length === 1 ? "élément" : "éléments"}`}
      aria-current={isCurrentDay ? "date" : undefined}
      onClick={event => onDayClick(date, event.currentTarget)}
      disabled={!hasItems}
      className={`
        min-h-11 min-w-0 overflow-hidden rounded-lg border border-border p-1 text-center transition-colors md:min-h-[100px] md:p-2 md:text-left
        ${!isCurrentMonth ? "bg-muted/30 text-muted-foreground" : "bg-card hover:bg-accent"}
        ${isCurrentDay ? "ring-2 ring-primary" : ""}
        ${hasItems ? "cursor-pointer" : "cursor-default"}
      `}
    >
      <div className="flex items-center justify-center md:mb-1 md:justify-between">
        <span
          className={`text-sm font-medium ${
            isCurrentDay
              ? "bg-primary text-primary-foreground rounded-full w-6 h-6 flex items-center justify-center"
              : ""
          }`}
        >
          {format(date, "d")}
        </span>
        {hasItems && (
          <div className="hidden flex-wrap justify-end gap-1 md:flex">
            {googleCount > 0 && (
              <Badge variant="outline" className="text-xs bg-blue-100 text-blue-700 border-blue-300">
                {googleCount}
              </Badge>
            )}
            {urgentCount > 0 && (
              <Badge variant="destructive" className="text-xs">
                {urgentCount}
              </Badge>
            )}
            {items.length - googleCount - urgentCount > 0 && (
              <Badge variant="secondary" className="text-xs">
                {items.length - googleCount - urgentCount}
              </Badge>
            )}
          </div>
        )}
      </div>
      
      {hasItems && (
        <span className="block text-xs tabular-nums text-muted-foreground md:hidden" aria-hidden="true">
          {items.length}
        </span>
      )}
      {hasItems && (
        <div className="hidden space-y-1 md:block">
          {items.slice(0, 3).map((item) => (
            <div
              key={item.id}
              className={`text-xs p-1 rounded truncate ${getItemColor(item)} text-white`}
            >
              {item.title}
            </div>
          ))}
          {items.length > 3 && (
            <div className="text-xs text-muted-foreground">
              +{items.length - 3} autres
            </div>
          )}
        </div>
      )}
    </button>
  );
}

export function DeadlinesCalendar() {
  const workspaceId = useSubscriptionStore(state => state.subscription?.workspace_id);
  const userId = useAuthStore(state => state.user?.id);

  if (workspaceId === undefined || userId === undefined) return null;
  return <WorkspaceDeadlines key={`${userId}:${workspaceId}`} userId={userId} workspaceId={workspaceId} />;
}

function WorkspaceDeadlines({ userId, workspaceId }: { userId: number; workspaceId: number }) {
  const [currentDate, setCurrentDate] = useState(() => startOfMonth(new Date()));
  const [selectedDate, setSelectedDate] = useState<Date | null>(null);
  const dayTrigger = useRef<HTMLButtonElement | null>(null);
  const { rangeStart, rangeEnd, days } = useMemo(() => {
    const rangeStart = startOfWeek(currentDate, { weekStartsOn: 0 });
    const rangeEnd = endOfWeek(endOfMonth(currentDate), { weekStartsOn: 0 });
    return { rangeStart, rangeEnd, days: eachDayOfInterval({ start: rangeStart, end: rangeEnd }) };
  }, [currentDate]);
  const firstDay = format(rangeStart, "yyyy-MM-dd");
  const lastDay = format(rangeEnd, "yyyy-MM-dd");

  const deadlines = useQuery({
    queryKey: ["opportunities", "calendar", userId, workspaceId, firstDay, lastDay],
    queryFn: async ({ signal }) => {
      const byId = new Map<number, CalendarDeadline>();
      let page = 1;
      while (true) {
        const params = new URLSearchParams({
          workspace_id: String(workspaceId),
          deadline_after: `${firstDay}T00:00:00`,
          deadline_before: `${lastDay}T23:59:59.999999`,
          sort_by: "deadline_at",
          sort_order: "asc",
          size: "100",
          page: String(page),
        });
        const result: { items: CalendarDeadline[]; pages: number } = await opportunitiesApi.getAll(params, signal);
        for (const item of result.items) {
          byId.set(item.id, item);
        }
        if (page >= result.pages) return [...byId.values()];
        page += 1;
      }
    },
    retry: false,
  });

  // Check Google Calendar connection status
  const calendarStatus = useQuery({
    queryKey: ["google-calendar-status", userId, workspaceId],
    queryFn: () => googleCalendarApi.getStatus(workspaceId),
    retry: false,
  });

  const calendarEvents = useQuery({
    queryKey: ["google-calendar-events", userId, workspaceId, firstDay, lastDay],
    queryFn: ({ signal }) => googleCalendarApi.listEvents(
      undefined,
      undefined,
      { workspaceId, signal, startAt: rangeStart.toISOString(), endBefore: addDays(startOfDay(rangeEnd), 1).toISOString() },
    ),
    enabled: calendarStatus.data?.connected === true && !calendarStatus.isError,
    retry: false,
  });
  const googleEvents = calendarStatus.data?.connected && !calendarStatus.isError && !calendarEvents.isError
    ? calendarEvents.data : undefined;

  const opportunities = deadlines.isError ? undefined : deadlines.data;
  const itemsByDate = useMemo(() => {
    const map = new Map<string, CalendarItem[]>();
    const addItem = (date: Date, item: CalendarItem) => {
      const key = format(date, "yyyy-MM-dd");
      const items = map.get(key);
      if (items) items.push(item);
      else map.set(key, [item]);
    };

    for (const opportunity of opportunities ?? []) {
      const deadline = parseISO(opportunity.deadline_at);
      if (!isValid(deadline)) continue;
      addItem(deadline, {
        id: `opp-${opportunity.id}`, title: opportunity.title, type: "deadline",
        opportunity, score: opportunity.score,
      });
    }

    for (const event of googleEvents ?? []) {
      const startsAt = parseISO(event.start);
      if (!isValid(startsAt)) continue;
      const endsAt = parseISO(event.end);
      // Google uses an exclusive end for both timed and all-day events.
      const lastEventDay = isValid(endsAt) && endsAt > startsAt
        ? startOfDay(new Date(endsAt.getTime() - 1))
        : startOfDay(startsAt);
      const start = new Date(Math.max(startOfDay(startsAt).getTime(), rangeStart.getTime()));
      const end = new Date(Math.min(lastEventDay.getTime(), rangeEnd.getTime()));
      if (start > end) continue;
      const item: CalendarItem = {
        id: `google-${event.id}`, title: event.summary || "Sans titre", type: "google", googleEvent: event,
      };
      for (const day of eachDayOfInterval({ start, end })) addItem(day, item);
    }

    return map;
  }, [opportunities, googleEvents, rangeStart, rangeEnd]);

  const getItemsForDate = (date: Date) => {
    const dateKey = format(date, "yyyy-MM-dd");
    return itemsByDate.get(dateKey) || [];
  };

  const handleDayClick = (date: Date, trigger: HTMLButtonElement) => {
    dayTrigger.current = trigger;
    setSelectedDate(date);
  };

  const selectedItems = selectedDate ? getItemsForDate(selectedDate) : [];
  const goToPreviousMonth = () => setCurrentDate(subMonths(currentDate, 1));
  const goToNextMonth = () => setCurrentDate(addMonths(currentDate, 1));
  const goToToday = () => setCurrentDate(startOfMonth(new Date()));

  return (
    <>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <CardTitle className="flex items-center gap-2">
              <CalendarIcon className="h-5 w-5" />
              Vue mensuelle
            </CardTitle>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" size="sm" onClick={goToToday}>
                Aujourd'hui
              </Button>
              <Button variant="outline" size="icon" aria-label="Mois précédent" onClick={goToPreviousMonth}>
                <ChevronLeft className="h-4 w-4" />
              </Button>
              <span aria-live="polite" className="font-medium text-center">
                {format(currentDate, "MMMM yyyy", { locale: fr })}
              </span>
              <Button variant="outline" size="icon" aria-label="Mois suivant" onClick={goToNextMonth}>
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {deadlines.isPending && (
            <p role="status" className="mb-4 flex items-center gap-2 text-sm text-muted-foreground">
              <RadarSpinner className="h-4 w-4 animate-spin" />
              Chargement des échéances Radar…
            </p>
          )}
          {deadlines.isError && (
            <p role="alert" className="mb-4 flex flex-wrap items-center gap-2 text-sm text-destructive">
              Impossible de charger les échéances Radar de cette période.
              <Button type="button" size="sm" variant="outline" onClick={() => void deadlines.refetch()}>
                Réessayer
              </Button>
            </p>
          )}
          {/* Google Calendar loading indicator */}
          {calendarEvents.isLoading && calendarStatus.data?.connected && (
            <div className="flex items-center gap-2 mb-4 text-sm text-muted-foreground">
              <RadarSpinner className="h-4 w-4 animate-spin" />
              Chargement des événements Google Calendar...
            </div>
          )}
          {calendarStatus.isError || calendarEvents.isError ? (
            <p role="alert" className="mb-4 text-sm">
              Impossible de charger les événements Google.{" "}
              <Link href="/workspace/settings?tab=calendar" className="text-primary underline">
                Vérifier la connexion Google Calendar
              </Link>
            </p>
          ) : calendarStatus.data?.connected === false && (
            <Link href="/workspace/settings?tab=calendar" className="mb-4 inline-block text-sm text-primary underline">
              Connecter Google Calendar
            </Link>
          )}

          {/* Weekday headers */}
          <div className="mb-2 grid grid-cols-7 gap-1 md:gap-2">
            {["Dim", "Lun", "Mar", "Mer", "Jeu", "Ven", "Sam"].map((day) => (
              <div
                key={day}
                className="py-2 text-center text-xs font-medium text-muted-foreground md:text-sm"
              >
                {day}
              </div>
            ))}
          </div>

          {/* Calendar grid */}
          <div className="grid grid-cols-7 gap-1 md:gap-2">
            {days.map(date => (
              <CalendarDay
                key={format(date, "yyyy-MM-dd")}
                date={date}
                items={getItemsForDate(date)}
                isCurrentMonth={isSameMonth(date, currentDate)}
                onDayClick={handleDayClick}
              />
            ))}
          </div>

          {/* Legend */}
          <div className="flex flex-wrap items-center gap-4 mt-4 text-sm">
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded bg-blue-500"></div>
              <span>Google Calendar</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded bg-green-500"></div>
              <span>Score élevé (≥10)</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded bg-yellow-500"></div>
              <span>Score moyen (5-9)</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded bg-gray-500"></div>
              <span>Score faible (&lt;5)</span>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Day detail dialog */}
      <Dialog open={selectedDate !== null} onOpenChange={open => { if (!open) setSelectedDate(null); }}>
        <DialogContent
          closeLabel="Fermer"
          className="w-11/12 max-w-2xl max-h-[90dvh] rounded-xl"
          onCloseAutoFocus={event => {
            event.preventDefault();
            dayTrigger.current?.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle>
              Événements du{" "}
              {selectedDate && format(selectedDate, "d MMMM yyyy", { locale: fr })}
            </DialogTitle>
          </DialogHeader>
          <div className="max-h-[65dvh] min-w-0 overflow-y-auto overscroll-contain">
            <div className="space-y-3">
              {/* Google Calendar Events */}
              {selectedItems.filter(i => i.type === "google").map((item) => (
                <Card key={item.id} className="border-blue-200 bg-blue-50/50">
                  <CardContent className="p-4">
                    <div className="flex items-start justify-between gap-4">
                      <div className="flex-1 min-w-0">
                        {item.googleEvent?.html_link ? (
                          <a
                            href={item.googleEvent.html_link}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center gap-1 break-words font-medium text-blue-700 hover:underline"
                          >
                            {item.title}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ) : (
                          <span className="font-medium text-blue-700">{item.title}</span>
                        )}
                        
                        {item.googleEvent?.location && (
                          <div className="text-sm text-muted-foreground mt-1">
                            {item.googleEvent.location}
                          </div>
                        )}
                        
                        {item.googleEvent?.description && (
                          <div className="text-sm text-muted-foreground mt-1 line-clamp-2">
                            {item.googleEvent.description}
                          </div>
                        )}
                        
                        {item.googleEvent?.start && !item.googleEvent.all_day && (
                          <div className="text-sm text-muted-foreground mt-1">
                            🕐 {item.googleEvent.start.includes("T") 
                              ? format(parseISO(item.googleEvent.start), "HH:mm", { locale: fr })
                              : "Journée entière"
                            }
                            {item.googleEvent?.end && item.googleEvent.end.includes("T") && (
                              <> - {format(parseISO(item.googleEvent.end), "HH:mm", { locale: fr })}</>
                            )}
                          </div>
                        )}
                      </div>
                      
                      <Badge variant="outline" className="bg-blue-100 text-blue-700 border-blue-300">
                        Google
                      </Badge>
                    </div>
                  </CardContent>
                </Card>
              ))}

              {/* Opportunity Deadlines */}
              {selectedItems.filter(i => i.opportunity).map((item) => (
                <Card key={item.id}>
                  <CardContent className="p-4">
                    <div className="flex items-start justify-between gap-4">
                      <div className="flex-1 min-w-0">
                        <Link
                          href={`/leads/${item.opportunity?.id}`}
                          className="flex items-center gap-1 break-words font-medium hover:underline"
                        >
                          {item.title}
                          <ExternalLink className="h-3 w-3" />
                        </Link>
                        
                        {item.opportunity?.organization && (
                          <div className="flex items-center gap-1 text-sm text-muted-foreground mt-1">
                            <Building2 className="h-4 w-4" />
                            {item.opportunity.organization}
                          </div>
                        )}
                        
                        {item.opportunity && item.opportunity.budget_amount !== null && (
                          <div className="mt-1 text-sm">
                            {formatCurrency(Number(item.opportunity.budget_amount), item.opportunity.budget_currency)}
                          </div>
                        )}
                      </div>
                      
                      <Badge className={`${getScoreColor(item.score)} text-white`}>
                        Score: {item.score}
                      </Badge>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
