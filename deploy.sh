#!/usr/bin/env bash
# Radar release tooling. No database is restored or downgraded automatically.
set -Eeuo pipefail
umask 077
DEPLOY_DIR="${RADAR_DEPLOY_DIR:-/opt/radar}"
BACKUP_DIR="${RADAR_BACKUP_DIR:-/opt/backups/radar}"
COMPOSE_FILE="${RADAR_COMPOSE_FILE:-docker-compose.prod.yml}"
DEPLOY_PROFILE="${RADAR_DEPLOY_PROFILE:-standard}"
LOG_FILE="${RADAR_DEPLOY_LOG:-/var/log/radar-deploy.log}"

compose() {
    case "$DEPLOY_PROFILE" in
        standard)
            docker compose --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/$COMPOSE_FILE" "$@"
            ;;
        ovh)
            docker compose --project-directory "$DEPLOY_DIR" --project-name radar \
                -f "$DEPLOY_DIR/compose.server.yml" \
                -f "$DEPLOY_DIR/compose.mcp.yml" \
                -f "$DEPLOY_DIR/ops/security/compose.security.yml" "$@"
            ;;
        *)
            echo 'Profil de déploiement inconnu.' >&2
            return 2
            ;;
    esac
}
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG_FILE"; }
spinner() {
    local pid=$1 message=$2 result=0
    if wait "$pid"; then
        printf '%s ✓\n' "$message"
    else
        result=$?
        printf '%s : échec (code %s)\n' "$message" "$result" >&2
        return "$result"
    fi
}
pre_flight_check() {
    command -v docker >/dev/null || return
    docker compose version >/dev/null || return
    test -d "$DEPLOY_DIR/.git" || return
    test -f "$DEPLOY_DIR/.env" || { echo 'Configuration .env requise ; aucun exemple ne sera activé automatiquement.' >&2; return 1; }
    compose config --quiet || return
    if [[ "$DEPLOY_PROFILE" == ovh ]]; then
        local services service
        services=$(compose config --services) || return
        for service in postgres redis backend frontend worker scheduler mcp; do
            if ! grep -Fxq -- "$service" <<< "$services"; then
                printf 'Service manquant dans la configuration OVH : %s\n' "$service" >&2
                return 1
            fi
        done
    fi
}
start_database() {
    if [[ "$DEPLOY_PROFILE" == ovh ]]; then
        compose up -d --no-recreate --wait --wait-timeout 90 postgres redis
    else
        compose up -d --wait --wait-timeout 90 postgres redis
    fi
}
create_backup() {
    local backup_certificate="${RADAR_BACKUP_CERTIFICATE:-/etc/radar/backup-recipient.pem}"
    test -f "$backup_certificate" || { echo 'Certificat public de sauvegarde requis ; aucune sauvegarde non chiffrée ne sera conservée.' >&2; return 1; }
    openssl x509 -in "$backup_certificate" -noout >/dev/null
    mkdir -p "$BACKUP_DIR"
    chmod 700 "$BACKUP_DIR"
    local archive temporary
    archive="$BACKUP_DIR/radar_$(date -u +%Y%m%dT%H%M%S)_${RANDOM}.dump.cms"
    temporary="$archive.partial"
    if ! compose exec -T postgres sh -ec 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$temporary"; then
        rm -f "$temporary"
        echo 'Échec de sauvegarde : déploiement interrompu.' >&2
        return 1
    fi
    if ! test -s "$temporary" || ! compose exec -T postgres pg_restore --list < "$temporary" > /dev/null; then
        rm -f "$temporary"
        echo 'Archive PostgreSQL invalide : déploiement interrompu.' >&2
        return 1
    fi
    if ! openssl cms -encrypt -binary -aes-256-gcm -outform DER -in "$temporary" -out "$archive" "$backup_certificate"; then
        rm -f "$temporary" "$archive"
        return 1
    fi
    rm -f "$temporary"
    sha256sum "$archive" > "$archive.sha256"
    git -C "$DEPLOY_DIR" rev-parse HEAD > "$archive.commit"
    compose exec -T postgres sh -ec 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version ORDER BY version_num"' > "$archive.revisions" || {
        echo 'Révision de schéma inconnue : vérifier la base avant migration.' >&2; return 1;
    }
    # Never prune the only recoverable data automatically. Offsite retention is an operator policy.
    log "Sauvegarde vérifiée : $archive. Une restauration isolée reste requise."
}
check_clean_checkout() {
    local changes change
    changes=$(git -C "$DEPLOY_DIR" status --porcelain --untracked-files=normal) || return
    while IFS= read -r change; do
        case "$DEPLOY_PROFILE:$change" in
            standard:|ovh:) ;;
            'ovh:?? .env.mcp'|'ovh:?? .public-pages-backups/'|'ovh:?? chatgpt-connector/'|\
            'ovh:?? compose.mcp.yml'|'ovh:?? compose.server.yml') ;;
            *)
                echo 'Modifications locales : déploiement interrompu, aucun stash automatique.' >&2
                return 1
                ;;
        esac
    done <<< "$changes"
}
resolve_approved_release() (
    check_clean_checkout || return
    staging=$(mktemp -d) || return
    temporary_ref="refs/radar-release/${staging##*/}"

    cleanup_release_check() {
        git -C "$DEPLOY_DIR" update-ref -d "$temporary_ref" >/dev/null 2>&1 || true
        rm -f -- "$staging/scripts/check_release.py" "$staging/frontend/src/config/legal.json"
        rmdir -- "$staging/scripts" "$staging/frontend/src/config" "$staging/frontend/src" \
            "$staging/frontend" "$staging" 2>/dev/null || true
    }
    trap cleanup_release_check EXIT

    git -C "$DEPLOY_DIR" fetch --no-tags --no-write-fetch-head -- origin \
        "${RADAR_DEPLOY_REF:-main}:$temporary_ref" >&2 || return
    candidate=$(git -C "$DEPLOY_DIR" rev-parse --verify "$temporary_ref^{commit}") || return
    mkdir -p -- "$staging/scripts" "$staging/frontend/src/config" || return
    git -C "$DEPLOY_DIR" show "$candidate:scripts/check_release.py" \
        > "$staging/scripts/check_release.py" || return
    git -C "$DEPLOY_DIR" show "$candidate:frontend/src/config/legal.json" \
        > "$staging/frontend/src/config/legal.json" || return
    python3 "$staging/scripts/check_release.py" >&2 || return
    printf '%s\n' "$candidate"
)
build_images() {
    if [[ "$DEPLOY_PROFILE" == ovh ]]; then
        # Compose resolves the optional analytics ID from the same project .env.
        printf '%s\n' 'services:' '  frontend:' '    build:' '      args:' \
            '        NEXT_PUBLIC_GA_ID: "${NEXT_PUBLIC_GA_ID:-}"' \
            | compose -f - build backend frontend
    else
        compose build
    fi
}
run_migrations() {
    # Uses the newly built image, never the old running backend image.
    compose run --rm --no-deps backend alembic upgrade head
}
deploy_services() {
    if [[ "$DEPLOY_PROFILE" == ovh ]]; then
        compose up -d --no-build --no-deps backend worker scheduler frontend
    else
        compose up -d --remove-orphans
    fi
}
health_check() {
    # All checks are internal: the production stack does not publish 8000/3000.
    compose exec -T backend python -m app.cli.check_runtime || return
    compose exec -T frontend node -e 'fetch("http://127.0.0.1:3000/login").then(r=>{if(!r.ok)process.exit(1)}).catch(()=>process.exit(1))' || return
    # Verify workers really consume all declared queues, without logging payloads.
    compose exec -T worker python -m app.cli.check_queues
}
rollback() {
    echo 'Retour automatique refusé : le code, les images et le schéma doivent correspondre.' >&2
    echo 'Suivre docs/refonte/RELEASE-RECOVERY.md avec une archive restaurée et validée en environnement isolé.' >&2
    return 1
}
release() {
    pre_flight_check
    local candidate existing
    candidate=$(resolve_approved_release) || return
    start_database
    # An empty installation has no customer history to back up. Existing schema must be backed up.
    existing=$(compose exec -T postgres sh -ec 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema = '\''public'\'' AND table_type = '\''BASE TABLE'\''"')
    if [ "$existing" != '0' ]; then create_backup; fi
    check_clean_checkout || return
    git -C "$DEPLOY_DIR" checkout --no-overwrite-ignore --detach "$candidate" || return
    build_images
    run_migrations
    deploy_services
    local ready=false
    for attempt in {1..15}; do
        if health_check; then ready=true; break; fi
        sleep 2
    done
    [ "$ready" = true ] || { log 'Échec de readiness : livraison non validée.'; return 1; }
    log "Livraison validée : $(git -C "$DEPLOY_DIR" rev-parse HEAD)"
}
main() {
    case "${1:---help}" in
        --full|--quick) release ;;
        --check) pre_flight_check && resolve_approved_release ;;
        --backup) pre_flight_check; create_backup ;;
        --rollback) rollback ;;
        --status) compose ps ;;
        --logs) compose logs --tail 100 -f ;;
        --help|-h) printf '%s\n' 'Usage: deploy.sh --check|--full|--quick|--backup|--status|--logs|--rollback' 'Les deux modes de livraison reconstruisent et migrent ; aucun raccourci de sécurité.' ;;
        *) echo 'Option inconnue' >&2; return 2 ;;
    esac
}
if [[ "${BASH_SOURCE[0]:-$0}" == "$0" ]]; then main "$@"; fi
