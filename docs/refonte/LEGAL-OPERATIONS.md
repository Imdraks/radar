# Procédure préalable à l’ouverture commerciale B2B

Version du 13 novembre 2026. Responsable à désigner par l’éditeur ; aucune opération de production exécutée par cette documentation.

## Identité, contrats et infrastructure

1. Renseigner les informations publiques vérifiées dans `frontend/src/config/legal.json`. Ne pas copier une identité d’exemple, un RCS déduit de l’adresse ou un numéro de TVA calculé. Déclarer `publisherType` selon l’entreprise réelle ; capital applicable aux sociétés.
2. Faire valider CGV B2B, contrat/DPA article 28, annexes sécurité, sous-traitants ultérieurs, transferts, rétention et réversibilité. Les pages de validation du dépôt ne sont pas ces contrats signés. Conserver version et preuve d’accord avant activation ; une visite ou un dépôt de demande ne vaut pas achat.
3. Identifier hébergeur, email, analytics, IA, Google, stockage, collecteurs et sauvegardes réellement utilisés, leurs pays et garanties. Documenter qui est responsable ou sous-traitant pour chaque finalité, le registre, les bases légales et analyses nécessaires.
4. Définir les durées pour prospects/contact, comptes, contenus de workspace, logs, demandes de droits, preuves contractuelles, documents financiers et sauvegardes. Ne pas appliquer une durée comptable à toutes les données personnelles.
5. Appliquer la migration 064 et vérifier la réception des demandes dans le super-admin. Aucun e-mail ne part à la soumission ; configurer Resend ou SMTP pour l’accusé à la première ouverture. Recetter avec des comptes de test autorisés et appliquer la politique de conservation des demandes. Voir [CONTACT-INBOX.md](CONTACT-INBOX.md).
6. Vérifier TLS, secrets, habilitations, supervision, sauvegardes et restauration sur l’infrastructure retenue. Contrôler les traceurs réseau avant choix, après refus, après accord et après retrait.
7. Choisir la plateforme agréée et qualifier les besoins de facturation électronique des clients. Valider mentions, taxes, numérotation, archivage et rectifications avec le conseil comptable. Le PDF et un paiement manuel ne sont pas un reçu bancaire ou réglementaire.
8. Revoir le périmètre IA, accessibilité, Data Act et autres textes selon l’entreprise et les usages réels. Un nouveau public B2C exige une revue distincte.

## Demandes de droits et fin de service

- Désigner un opérateur et un suppléant. Surveiller quotidiennement `/admin/privacy-requests` et la boîte de contact publiée. Les personnes sans compte peuvent déposer une demande dans `/privacy#demande-sans-compte` et reçoivent un numéro à l’écran.
- Pour un dépôt sans compte, retrouver le dossier par son numéro. L’adresse indiquée est déclarative. En cas de doute raisonnable, vérifier l’identité de façon proportionnée avant de transmettre des données. Répondre par un canal adapté, puis consigner la suite donnée et sa référence dans le dossier. Radar n’envoie pas la réponse automatiquement et ne publie pas de suivi accessible par le numéro seul.
- Si la confirmation est perdue, un nouvel envoi inchangé depuis le formulaire encore ouvert redonne le numéro du dossier initial. L’échéance et la date de réception restent celles du premier enregistrement.
- La vue « À traiter » classe les dossiers ouverts par échéance de suivi et signale les échéances dépassées. Parcourir les pages suivantes si la file se prolonge. Les filtres « Réponses disponibles » et « Refus motivés » donnent accès aux dossiers clos.
- Les demandes `received` / `in_progress` sont prioritaires. Vérifier l’identité de façon proportionnée si nécessaire, distinguer demande personnelle et mandat d’un client responsable de traitement, et préserver les données d’autres personnes.
- L’échéance du portail est un repère d’un mois calendaire ; informer la personne des suites et, lorsque légalement justifiée, d’une extension dans les délais. Résiliation et changement de prestataire ont des règles et engagements distincts.
- Rechercher les données pertinentes, y compris systèmes externes, et expliquer les exceptions ou limites. Le téléchargement JSON du compte est partiel : ne jamais le présenter comme une réponse complète sans examen.
- Pour rectification/effacement/opposition, documenter les systèmes concernés et les obligations de conservation. Restreindre ou archiver si approprié ; ne pas supprimer des factures, des comptes tiers ou des sauvegardes sans procédure validée.
- Pour réversibilité, établir données et actifs exportables, formats, fichiers Drive et autres tiers, destination, vérification de restitution et fin de conservation ; appliquer les délais Data Act si le service y est soumis. Tester un export complet sur un workspace de recette avant tout engagement.
- Répondre via l’écran opérateur avec une référence de dossier et les actions réellement réalisées. `answered` est un état saisi, pas la preuve d’un effacement ou d’une livraison d’email. Conserver la preuve du canal de notification effectivement utilisé et limiter les informations sensibles dans le portail.
- Appliquer la durée de conservation des dossiers définie par l’éditeur ; auditer l’accès opérateur. Aucune purge automatique nouvelle n’est activée par cette livraison.

## Incident de données personnelles

Contenir, préserver les preuves sans divulguer de secrets, établir périmètre/personnes/conséquences et mesures, informer le responsable désigné. En qualité de sous-traitant, notifier le responsable de traitement sans retard indu ; en qualité de responsable, évaluer la notification à l’autorité sous 72 heures après connaissance lorsque requise, et l’information des personnes en cas de risque élevé. Documenter aussi les incidents non notifiés et la justification. Vérifier les engagements contractuels, canaux, sauvegardes et procédures avant ouverture ; ne pas promettre que le logiciel réalise automatiquement ces notifications.

## Contrôle final

Exécuter `python scripts/check_release.py` après validation réelle de tous les éléments. Faire une recette sur l’instance de production préparée avec comptes autorisés, contrôler les documents publics et la preuve d’acceptation des contrats. La réussite du script ou de la CI ne donne pas, à elle seule, une autorisation juridique de vente. Maintenir une revue lors d’un changement de prestataire, finalité ou réglementation.

## Finalisation contractuelle et restitution ajoutées

Consulter [LEGAL-COMPLETION.md](LEGAL-COMPLETION.md). Compléter les six projets de `backend/app/resources/legal_templates` et les inventaires de `docs/refonte/legal` avec des faits validés. `prepare_legal_bundle.py` écrit un projet hors ligne et n'autorise pas sa publication. Ne jamais remplacer les champs manquants par des données d'exemple ou supprimer la déclaration de projet avant revue réelle.

Après vérification de l'identité publique et normalisation des champs du dossier, calculer l'empreinte de l'objet `publisher` (JSON UTF-8, clés triées, sans espaces, SHA-256 ; les champs optionnels absents du modèle API prennent une chaîne vide). La configurer dans `LEGAL_PUBLISHER_FINGERPRINT`. La publication opérateur refuse une identité incohérente ou non configurée. Vérifier notamment la normalisation de l'email par le schéma API ; une empreinte sur une variante différente doit être corrigée, pas contournée. Conserver la référence et les preuves de revue, publier une version unique, puis recetter consultation, téléchargement et acceptation depuis un compte d'agence. Une approbation de plan doit rattacher sa preuve d'acceptation ; une simple référence saisie par le client ne prouve pas l'accord commercial ou le paiement.

L'archive métier et l'inventaire de conservation sont désormais accessibles dans Données et droits. Vérifier les empreintes de l'archive et récupérer séparément les fichiers référencés ; rapprocher les données historiques non attribuées et les éléments exclus. Les statuts de demandes et inventaires ne déclenchent toujours aucune purge automatique.

Les avoirs totaux peuvent être émis sur les factures ayant les preuves nécessaires. Relire motif, fiscalité et montant avant émission. Conserver et transmettre original + avoir, puis rapprocher réellement paiements et remboursements. Les avoirs partiels, factures historiques insuffisamment documentées et situations particulières nécessitent un traitement adapté avec le conseil comptable. Ne pas supprimer un avoir erroné ou considérer un paiement historique comme remboursé.
