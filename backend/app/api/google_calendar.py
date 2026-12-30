"""
Google Calendar Integration API
OAuth flow and calendar sync for deadlines
"""
from datetime import date, datetime, timedelta, timezone
from time import time
from typing import List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.orm import Session
from pydantic import AwareDatetime, BaseModel
import httpx
from redis.exceptions import RedisError

from app.db import get_db
from app.db.models.user import User
from app.db.models.opportunity import Opportunity, OpportunityStatus
from app.api.deps import get_current_user, get_current_workspace
from app.core import integration_oauth
from app.core.config import settings
from app.core.cache import cache_get
from app.services.google_workspace import get_google_workspace_service, TokenExpiredError

router = APIRouter(prefix="/calendar/google", tags=["google-calendar"])

callback_router = APIRouter(prefix="/calendar/google", tags=["google-calendar"])
personal_router = APIRouter(prefix="/calendar/google", tags=["google-calendar"])
CALENDAR_SETTINGS = "/workspace/settings?tab=calendar"

# Google Calendar API constants
GOOGLE_CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
]


class CalendarConnectionStatus(BaseModel):
    connected: bool
    email: Optional[str] = None
    calendar_id: Optional[str] = None
    last_sync: Optional[str] = None


class CalendarEvent(BaseModel):
    id: Optional[str] = None
    summary: str
    description: Optional[str] = None
    start_date: str
    end_date: Optional[str] = None
    all_day: bool = True
    reminder_minutes: int = 60


class SyncResult(BaseModel):
    success: bool
    events_created: int
    events_updated: int
    errors: List[str]


# ============================================================================
# OAUTH FLOW
# ============================================================================

@router.get("/init")
async def init_google_calendar_oauth(
    request: Request,
    db: Session = Depends(get_db),
    workspace=Depends(get_current_workspace),
    current_user: User = Depends(get_current_user),
):
    """
    Initialize Google Calendar OAuth flow.
    Returns the authorization URL to redirect the user to.
    """
    if not integration_oauth.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured"
        )
    
    state = integration_oauth.issue(db, current_user, workspace, request, 'calendar', CALENDAR_SETTINGS)

    # Use different redirect URI for calendar (vs login)
    redirect_uri = f"{settings.backend_url}/api/v1/calendar/google/callback"
    
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_CALENDAR_SCOPES),
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
    }
    
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    
    return {"auth_url": auth_url, "state": state}


@callback_router.get("/callback")
async def google_calendar_callback(
    state: str,
    code: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """
    Handle Google Calendar OAuth callback.
    Exchanges code for tokens and stores them for the user.
    """
    stored_state = integration_oauth.consume(db, state, 'calendar')
    user_id = stored_state['user_id']
    if error or not code:
        return integration_oauth.return_to_settings(
            CALENDAR_SETTINGS, calendar_error="access_denied" if error == "access_denied" else "connection_failed"
        )
    redirect_uri = f"{settings.backend_url}/api/v1/calendar/google/callback"
    
    try:
        # Exchange code for tokens
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                }
            )
            
            if response.status_code != 200:
                raise ValueError(f"Token exchange failed: {response.text}")
            
            tokens = response.json()
            if not isinstance(tokens.get("access_token"), str) or not tokens["access_token"].strip():
                raise ValueError("Google access token missing")
        
        # Get user email from Google
        async with httpx.AsyncClient() as client:
            user_info_response = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {tokens['access_token']}"}
            )
            user_info = user_info_response.json()
        
        # Revalidate the originating account, session and workspace after Google
        # responds, and report success only if the server-side cache write works.
        integration_oauth.save_tokens(
            db, stored_state, f"google_calendar_tokens:{user_id}",
            {
                "access_token": tokens.get("access_token"),
                "refresh_token": tokens.get("refresh_token"),
                "expires_at": time() + tokens.get("expires_in", 3600),
                "email": user_info.get("email"),
            },
        )

        # Redirect to frontend settings page with success
        return integration_oauth.return_to_settings(CALENDAR_SETTINGS, calendar_connected="true")
        
    except Exception as e:
        # Redirect to frontend with error
        return integration_oauth.return_to_settings(CALENDAR_SETTINGS, calendar_error="connection_failed")


@router.get("/status", response_model=CalendarConnectionStatus)
async def get_calendar_status(
    current_user: User = Depends(get_current_user),
):
    """Check if user has connected Google Calendar"""
    try:
        await calendar_access_token(current_user.id)
    except HTTPException as error:
        if error.status_code == 403:
            return CalendarConnectionStatus(connected=False)
        raise
    tokens = cache_get(f"google_calendar_tokens:{current_user.id}")
    if not tokens:
        return CalendarConnectionStatus(connected=False)
    
    return CalendarConnectionStatus(
        connected=True,
        email=tokens.get("email"),
        calendar_id="primary",
        last_sync=None  # TODO: Track last sync time
    )


@personal_router.delete("/disconnect")
async def disconnect_calendar(
    current_user: User = Depends(get_current_user),
):
    """Disconnect Google Calendar integration"""
    return integration_oauth.disconnect(f"google_calendar_tokens:{current_user.id}")


# ============================================================================
# CALENDAR EVENTS - List and manage events
# ============================================================================

class CalendarEventItem(BaseModel):
    id: str
    summary: str
    description: Optional[str] = None
    start: str
    end: str
    all_day: bool = False
    html_link: Optional[str] = None
    status: Optional[str] = None
    location: Optional[str] = None


async def calendar_access_token(user_id: int) -> str:
    try:
        return await get_google_workspace_service(user_id).get_access_token(calendar=True)
    except TokenExpiredError:
        raise HTTPException(403, "Autorisez Google Calendar dans les paramètres de Radar.") from None
    except (RedisError, httpx.RequestError, ValueError):
        raise HTTPException(503, "La connexion à Google Calendar est temporairement indisponible.") from None


async def list_google_calendar_items(path: str, user_id: int, params: dict) -> list[dict]:
    access_token = await calendar_access_token(user_id)
    items = []
    seen_tokens = set()
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            page_params = dict(params)
            while True:
                response = await client.get(
                    f"https://www.googleapis.com/calendar/v3/{path}",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params=page_params,
                )
                if response.status_code in (401, 403):
                    raise HTTPException(403, "Google Calendar a refusé cet accès. Vérifiez la connexion.")
                if not response.is_success:
                    raise HTTPException(502, "Google Calendar est temporairement indisponible.")
                data = response.json()
                page_items = data.get("items", []) if isinstance(data, dict) else None
                if not isinstance(page_items, list):
                    raise ValueError("Invalid calendar page")
                items.extend(page_items)
                next_token = data.get("nextPageToken")
                if next_token is None or next_token == "":
                    return items
                if not isinstance(next_token, str) or next_token in seen_tokens:
                    raise ValueError("Invalid calendar page token")
                seen_tokens.add(next_token)
                page_params["pageToken"] = next_token
    except (httpx.RequestError, ValueError):
        raise HTTPException(502, "Impossible de lire la réponse de Google Calendar.") from None


@router.get("/events", response_model=List[CalendarEventItem])
async def list_calendar_events(
    start_date: Optional[date] = Query(None, description="Start date in UTC, YYYY-MM-DD"),
    end_date: Optional[date] = Query(None, description="Inclusive end date in UTC, YYYY-MM-DD"),
    start_at: Optional[AwareDatetime] = Query(None, description="Start time with offset, takes precedence over start_date"),
    end_before: Optional[AwareDatetime] = Query(None, description="Exclusive end time with offset, takes precedence over end_date"),
    current_user: User = Depends(get_current_user),
):
    """
    List Google Calendar events within a date range.
    If no dates provided, returns events for the current month + next month.
    """
    start_day = start_date or datetime.now(timezone.utc).date().replace(day=1)
    time_min = start_at or datetime.combine(start_day, datetime.min.time(), timezone.utc)
    year_offset, month_index = divmod(time_min.month + 1, 12)
    default_end = date(time_min.year + year_offset, month_index + 1, 1)
    end_day = end_date + timedelta(days=1) if end_date else default_end
    time_max = end_before or datetime.combine(end_day, datetime.min.time(), timezone.utc)
    if time_min >= time_max:
        raise HTTPException(422, "La fin de la période doit être postérieure au début.")

    params = {
        "timeMin": time_min.isoformat(),
        "timeMax": time_max.isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": 250,
    }
    
    items = await list_google_calendar_items("calendars/primary/events", current_user.id, params)
    events = []
    seen_ids = set()
    for item in items:
        if item["id"] in seen_ids:
            continue
        seen_ids.add(item["id"])
        start = item.get("start", {})
        end = item.get("end", {})
        events.append(CalendarEventItem(
            id=item["id"],
            summary=item.get("summary", "Sans titre"),
            description=item.get("description"),
            start=start.get("dateTime") or start.get("date", ""),
            end=end.get("dateTime") or end.get("date", ""),
            all_day="date" in start,
            html_link=item.get("htmlLink"),
            status=item.get("status"),
            location=item.get("location"),
        ))
    return events


@router.get("/calendars")
async def list_user_calendars(
    current_user: User = Depends(get_current_user),
):
    """List all calendars accessible by the user"""
    items = await list_google_calendar_items("users/me/calendarList", current_user.id, {"maxResults": 100})
    return [
        {
            "id": cal["id"],
            "summary": cal.get("summary", ""),
            "primary": cal.get("primary", False),
            "background_color": cal.get("backgroundColor"),
        }
        for cal in items
    ]


# ============================================================================
# CALENDAR SYNC
# ============================================================================

@router.post("/sync")
async def sync_deadlines_to_calendar(
    opportunity_ids: Optional[List[int]] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SyncResult:
    """
    Sync opportunity deadlines to Google Calendar.
    If no IDs provided, syncs all active opportunities with deadlines.
    """
    from app.core.cache import cache_get
    
    tokens = cache_get(f"google_calendar_tokens:{current_user.id}")
    if not tokens:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google Calendar not connected"
        )
    
    # Get opportunities to sync
    query = db.query(Opportunity).filter(
        Opportunity.deadline_at.isnot(None),
        Opportunity.status.notin_([
            OpportunityStatus.WON,
            OpportunityStatus.LOST,
            OpportunityStatus.CANCELLED
        ])
    )
    
    if opportunity_ids:
        query = query.filter(Opportunity.id.in_(opportunity_ids))
    
    opportunities = query.limit(50).all()
    
    created = 0
    updated = 0
    errors = []
    
    access_token = tokens.get("access_token")
    
    async with httpx.AsyncClient() as client:
        for opp in opportunities:
            try:
                event_data = {
                    "summary": f"[Deadline] {opp.title[:50] if opp.title else 'Opportunité'}",
                    "description": f"Organisation: {opp.organization or 'N/A'}\nBudget: {opp.budget_amount or 'N/A'}€\nScore: {opp.score or 'N/A'}\n\nVoir: {settings.frontend_url}/leads/{opp.id}",
                    "start": {
                        "date": opp.deadline_at.strftime("%Y-%m-%d"),
                    },
                    "end": {
                        "date": (opp.deadline_at + timedelta(days=1)).strftime("%Y-%m-%d"),
                    },
                    "reminders": {
                        "useDefault": False,
                        "overrides": [
                            {"method": "popup", "minutes": 1440},  # 1 day before
                            {"method": "popup", "minutes": 10080},  # 1 week before
                        ]
                    },
                    "transparency": "transparent",
                }
                
                # Check if event already exists (by searching)
                # For simplicity, we create new events each time
                # In production, store event IDs and update instead
                
                response = await client.post(
                    "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                    json=event_data,
                )
                
                if response.status_code in [200, 201]:
                    created += 1
                else:
                    errors.append(f"Failed to create event for {opp.id}: {response.text}")
                    
            except Exception as e:
                errors.append(f"Error syncing {opp.id}: {str(e)}")
    
    return SyncResult(
        success=len(errors) == 0,
        events_created=created,
        events_updated=updated,
        errors=errors[:5]  # Limit error messages
    )


@router.post("/sync-single/{opportunity_id}")
async def sync_single_deadline(
    opportunity_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Sync a single opportunity deadline to Google Calendar"""
    result = await sync_deadlines_to_calendar(
        opportunity_ids=[opportunity_id],
        db=db,
        current_user=current_user,
    )
    return result
