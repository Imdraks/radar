"""Remove expired proofs after a short retention period; never touch active factors."""
from datetime import datetime, timedelta
from app.workers.celery_app import celery_app
from app.db.session import SessionLocal
from app.db.models.login_session import UserSession, TrustedDevice
from app.db.models.mfa import MFAChallenge
from app.db.models.passkey import PasskeyChallenge


def purge_challenges(db):
    cutoff = datetime.utcnow() - timedelta(hours=24)
    count = 0
    for model in (MFAChallenge, PasskeyChallenge, UserSession, TrustedDevice):
        count += (
            db.query(model)
            .filter(model.expires_at < cutoff)
            .delete(synchronize_session=False)
        )
    db.commit()
    return count


@celery_app.task(name='app.workers.mfa_tasks.purge_expired')
def purge_expired():
    with SessionLocal() as db:
        return {'deleted': purge_challenges(db)}
