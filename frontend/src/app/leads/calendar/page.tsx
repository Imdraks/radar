"use client";

import { DeadlinesCalendar } from "@/components/leads";
import { AppLayout, ProtectedRoute } from "@/components/layout";

export default function CalendarPage() {
  return (
    <ProtectedRoute>
      <AppLayout>
        <div className="space-y-6">
          <div>
            <h1 className="text-3xl font-bold">Calendrier des échéances</h1>
            <p className="text-muted-foreground">
              Consultez les échéances Radar et vos événements Google Calendar.
            </p>
          </div>

          <DeadlinesCalendar />
        </div>
      </AppLayout>
    </ProtectedRoute>
  );
}
