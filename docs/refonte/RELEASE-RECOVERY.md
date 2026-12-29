# Livraison et restauration de Radar

Ces procédures ne constituent pas une restauration de l’ancien serveur, dont ni disque ni sauvegarde n’ont été fournis. Conserver ses disques et exports avant toute réinstallation. Ne jamais exécuter un restore ou un stamp Alembic aveugle sur une base client.

## Préparation

1. Déployer une copie isolée avec PostgreSQL, Redis et configurations privées propres. Définir les secrets forts, `APP_ENV=production`, `DEBUG=false`, ne jamais activer `TESTING` sur un service client. Le compose de production fixe ces trois variables.
2. Compléter `frontend/src/config/legal.json` avec les vraies informations publiques de l’éditeur et les références HTTPS des documents contractuels. Le flag `commercialReleaseEnabled` reste faux dans le dépôt tant que ces éléments ne sont pas fournis. `python scripts/check_release.py` bloque une publication commerciale incomplète ; `--check-template` ne valide que la structure.
3. Initialiser le premier administrateur hors ligne : `docker compose -f docker-compose.prod.yml run --rm backend python -m app.cli.create_admin --email EMAIL --name NOM`. Le mot de passe est demandé sans être affiché ni placé dans les arguments. L’API publique de setup est désactivée par défaut ; un opérateur peut exceptionnellement configurer un `BOOTSTRAP_TOKEN` et le transmettre via `X-Radar-Bootstrap-Token`. Le vider après usage. Une serrure PostgreSQL sérialise les créations.
4. Préparer TLS et le proxy pour le domaine réellement choisi ; le manifeste livré référence encore radarapp.fr. Vérifier la configuration réseau et les obligations de localisation ; aucune localisation d’hébergement n’est déduite du code.

## Livraison

`RADAR_DEPLOY_DIR`, `RADAR_BACKUP_DIR`, `RADAR_DEPLOY_LOG` et `RADAR_DEPLOY_REF` permettent de choisir les chemins et la référence Git approuvée ; les défauts restent `/opt/radar`, `/opt/backups/radar` et `main`. Le script ne pousse jamais de code. Utiliser une référence revue, pas une branche mouvante non contrôlée.

`deploy.sh --full` et `--quick` contrôlent la configuration et récupèrent le commit demandé. Le script exécute le contrôle commercial et lit la configuration légale de ce commit avant de démarrer PostgreSQL et Redis, de créer une sauvegarde ou de changer le checkout. Après un contrôle réussi, il sauvegarde la base si elle contient des données, puis reconstruit les images du même commit, exécute les migrations et vérifie l’état des services. Il interrompt la livraison si le checkout contient des modifications locales. Les ports internes sont vérifiés dans les conteneurs.

La readiness contrôle base, révision Alembic, historique artiste, Redis, frontend et consommateurs de toutes les files routées. Elle ne prouve pas qu’un fournisseur externe répond correctement. Configurer également une vérification HTTPS extérieure et des alertes d’exploitation.

### Installation OVH radarapp.fr

Le profil `RADAR_DEPLOY_PROFILE=ovh` réutilise le projet Compose `radar` avec `compose.server.yml`, `compose.mcp.yml` et `ops/security/compose.security.yml`. Il conserve les services et volumes existants de PostgreSQL, Redis et MCP et ne reconstruit que les images backend et frontend. Le build du frontend récupère l’identifiant Analytics facultatif dans le `.env` du projet.

Le profil accepte les fichiers locaux attendus `.env.mcp`, `compose.server.yml`, `compose.mcp.yml`, `.public-pages-backups/` et `chatgpt-connector/` lorsqu’ils sont non suivis. Une modification suivie ou un autre fichier non suivi bloque la livraison. Le checkout préserve aussi les fichiers ignorés.

Depuis le VPS, avec le SHA approuvé dans `RADAR_RELEASE_SHA` et l’accès en lecture au dépôt GitHub :

```bash
set -o pipefail
radar_sha="${RADAR_RELEASE_SHA:?SHA approuvé requis}"
sudo git -C /opt/radar fetch --no-tags --no-write-fetch-head origin "$radar_sha"
sudo git -C /opt/radar show "$radar_sha:deploy.sh" |
  sudo env RADAR_DEPLOY_PROFILE=ovh RADAR_DEPLOY_REF="$radar_sha" bash -s -- --check
```

`--check` vérifie la configuration Compose, le checkout et le contrôle de publication du commit candidat avant toute action sur les services. Après succès, relancer le même pipeline avec `--full`. Contrôler ensuite le SHA de `/opt/radar`, les sept conteneurs du projet et la réponse HTTPS de `/login`.

## Sauvegarde et restauration

`deploy.sh --backup` produit une archive PostgreSQL custom temporaire, refuse un dump échoué/invalide, puis crée archive finale, SHA-256, commit et révisions de schéma. Répertoire 0700 et fichiers privés. Les anciens exports ne sont jamais purgés automatiquement : définir une rétention, une copie hors machine et le chiffrement de stockage/transfert avec l’hébergeur. Le script n’est pas une solution de sauvegarde hors site.

Avant de toucher une base existante :

1. Arrêter ou maîtriser les écritures selon la procédure d’exploitation ; produire l’archive et vérifier son SHA-256 et `pg_restore --list`.
2. Créer **une nouvelle base isolée** avec une version PostgreSQL compatible ; restaurer avec `pg_restore --exit-on-error --no-owner` sous un compte adapté. Ne pas utiliser `--clean` contre une base client.
3. Comparer comptes, workspaces/membres, références/totaux des documents, projets, événements, artistes et révisions. Vérifier les fichiers/objets externes séparément : `pg_dump` ne sauvegarde pas Google Drive ni le stockage tiers.
4. Tester les migrations sur cette restauration, conserver un rapprochement écrit et vérifier les accès entre agences. Fixer RPO/RTO et rejouer périodiquement cet exercice.
5. Choisir les images du commit compatible avec le schéma restauré, effectuer une recette puis une bascule contrôlée. Éviter d’avoir deux serveurs qui écrivent et exécutent les mêmes jobs.

`--rollback` refuse désormais un retour automatique fondé sur un simple checkout : celui-ci ne restaure ni le schéma ni les images. Les downgrades destructeurs sont explicitement refusés ou conservateurs ; voir MIGRATIONS.md.

## Intégrations et offre

Les quatre files `celery,dossier_builder_gpt,web_enrichment,ingestion_standard` ont des consommateurs explicites. CI exécute des échanges réels avec un broker jetable ; ce ne sont pas des appels aux API clients.

YouTube/OAuth/messagerie et autres intégrations nécessitent vrais comptes et clés de recette dans le gestionnaire de secrets. Aucun paiement ni succès fournisseur n’est simulé en production. L’enregistrement de paiements reste une déclaration humaine. Le connecteur de facturation électronique est une interface de transport non configurée, sans transmission réelle ; ne pas annoncer une conformité réglementaire à partir d’un PDF.

Le suivi navigateur reste désactivé tant que `NEXT_PUBLIC_GA_ID` n’est pas configuré à la construction. Radar charge la balise après accord sur l’accueil public et la page des offres, puis envoie des vues sans paramètres d’URL. Avant d’activer l’identifiant de production, désactiver la mesure améliorée et la détection des changements d’historique dans la propriété GA4, vérifier ses réglages de conservation et de partage, puis contrôler le réseau avant choix, après refus, après accord, lors du passage dans l’espace connecté et après retrait dans plusieurs onglets. Les tests navigateur utilisent un identifiant fictif et interceptent la balise.

Une fois la propriété validée, renseigner son identifiant public dans `NEXT_PUBLIC_GA_ID` dans le fichier `.env` du checkout de livraison. Avec `docker-compose.prod.yml`, `deploy.sh` transmet cet identifiant à la construction du frontend. Une valeur vide désactive la mesure. Si l’instance utilise un autre manifeste Compose, vérifier que le service `frontend` reprend le même argument de construction.

Les tokens SSE passent par Authorization et les WebSockets par sous-protocoles, jamais dans la query string ; le proxy ne journalise plus les arguments ni les referers.

## Recette de la bêta publique B2B

Pour le premier lancement, ouvrir la vitrine et les demandes de participation,
puis créer les espaces sur invitation depuis le super-admin. Utiliser un espace
et des comptes de recette identifiés. Valider ces points avant d’inviter des agences :

- **Identité et confidentialité.** Compléter `frontend/src/config/legal.json`
  avec les coordonnées réelles de l’éditeur, de l’hébergeur et le contact
  confidentialité. Publier les durées applicables et les documents requis pour
  les participants. Exécuter `python3 scripts/check_release.py` avant toute
  vente. `--check-template` valide seulement la forme du fichier.
- **Disponibilité.** Vérifier `/login` depuis deux réseaux et confirmer par
  HTTPS que le catalogue répond. Sur le VPS, `/health/ready` renvoie 503 quand
  PostgreSQL ou Redis est indisponible. Le contrôle local des conteneurs et du
  worker reste distinct. `sudo nginx -t` valide la syntaxe du proxy actif.
  Vérifier la remontée des alertes hors VPS, ainsi que l’IP client et les
  protections Cloudflare/Nginx depuis la configuration réellement en service.
- **Restauration.** `sudo bash scripts/install-operations.sh` exécute une vraie
  restauration dans une base jetable avant d’activer les timers. Consulter
  `sudo journalctl -u radar-drill -n 25 --no-pager` et vérifier la paire de
  fichiers `*.dump.cms` et `*.dump.json` avec
  `sudo python3 scripts/operations.py verify-archive CHEMIN.dump.cms`.
  Le drill du VPS restaure le dump de travail avant chiffrement. La commande
  `verify-archive` contrôle la taille et l’empreinte du fichier chiffré.
  Copier le fichier chiffré et son manifeste hors serveur, puis déchiffrer et
  restaurer cette copie sur un poste ou serveur isolé. Conserver la clé privée
  de sauvegarde hors du VPS. Tester aussi le déchiffrement de la configuration
  exportée, qui contient les clés applicatives nécessaires après restauration.
- **Accès.** Invitation et activation, connexion et A2F, révocation de session
  et collaborateurs avec deux espaces. Vérifier qu’un projet et ses documents
  restent dans le bon espace après chaque bascule.
- **Parcours métier.** Réaliser un envoi Drive, une sélection artistique vers
  un événement et un cycle devis/facture de recette. Confirmer l’arrivée des
  e-mails de test. Vérifier date, source et absence de valeur inventée pour
  Spotify, YouTube, Instagram et TikTok. Un jeton renseigné ne constitue pas
  une preuve de collecte réussie. Limiter la communication de lancement aux
  parcours vérifiés.

La configuration Nginx du dépôt sert de modèle. Les déploiements sur le VPS
ne remplacent pas ses règles actives. Les en-têtes HTML de base sont aussi
servis par Next.js en production. Maintenir le réglage de l’IP réelle du proxy
avec les seules plages de confiance configurées, et vérifier les limites de
connexion avec le trajet Cloudflare → Nginx → FastAPI. Les budgets des POST
sensibles d’authentification sont partagés dans Redis. Une panne Redis rend ces
opérations temporairement indisponibles avec HTTP 503.
