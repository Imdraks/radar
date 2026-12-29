"""Keep Discovery's stored zero sentinel separate from an observed audience."""

from sqlalchemy.orm import Session

from app.db.models.discovery import DiscoverySnapshot


def monthly_listener_count(value: int | None, spotify_payload: dict) -> int | None:
    if spotify_payload.get("monthly_listeners_source") == "spotify_public":
        published = spotify_payload.get("monthly_listeners")
        if type(published) is int and published >= 0:
            return published
    return value if type(value) is int and value > 0 else None


def latest_spotify_payloads(db: Session, artist_ids: list) -> dict:
    if not artist_ids:
        return {}
    rows = (
        db.query(DiscoverySnapshot.artist_id, DiscoverySnapshot.raw_payload)
        .filter(
            DiscoverySnapshot.artist_id.in_(artist_ids),
            DiscoverySnapshot.source == "SPOTIFY",
        )
        .order_by(
            DiscoverySnapshot.artist_id,
            DiscoverySnapshot.fetched_at.desc(),
            DiscoverySnapshot.id.desc(),
        )
        .distinct(DiscoverySnapshot.artist_id)
        .all()
    )
    return {artist_id: payload or {} for artist_id, payload in rows}
