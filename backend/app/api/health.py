"""Process liveness and dependency readiness."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response
import redis
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_platform_admin
from app.core.config import settings
from app.db import get_db

router = APIRouter()


@router.get("/health")
def health_check(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


def dependency_checks(db: Session) -> dict[str, bool]:
    checks = {"database": False, "redis": False}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = True
    except SQLAlchemyError:
        db.rollback()
    try:
        with redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1) as cache:
            checks["redis"] = bool(cache.ping())
    except redis.RedisError:
        pass
    return checks


@router.get("/health/ready")
def readiness(response: Response, db: Session = Depends(get_db)):
    ready = all(dependency_checks(db).values())
    response.headers["Cache-Control"] = "no-store"
    response.status_code = 200 if ready else 503
    return {"status": "ready" if ready else "unavailable"}


@router.get("/health/detailed", dependencies=[Depends(get_current_platform_admin)])
def detailed_health_check(response: Response, db: Session = Depends(get_db)):
    checks = dependency_checks(db)
    response.headers["Cache-Control"] = "no-store"
    return {
        **checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "healthy" if all(checks.values()) else "degraded",
    }
