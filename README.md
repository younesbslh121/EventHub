# EventHub

**Une billetterie distribuée qui protège la dernière place**, du blocage du stock au contrôle du billet à l’entrée.

[Essayer le projet](#essayer-le-projet) · [Architecture](#architecture) · [Démo et vérifications](#démo-et-vérifications)

![Saga animée en quatre étapes : places bloquées, paiement validé, vente confirmée et billets émis](assets/eventhub-saga.gif)

| Concurrence | Résilience | Validation |
| --- | --- | --- |
| **12 demandes pour 5 places** → 5 ventes confirmées | **Panne du service Billets** → émission reprise au redémarrage | **36 tests réussis** lors de la validation locale |

## Démonstration de l’interface

![Démo animée d’EventHub : catalogue, réservation, tableau de bord et trace Jaeger](assets/eventhub-demo.gif)

*Captures de l’application locale, de la recherche d’un événement à la trace d’une réservation.*

## Essayer le projet

Avec Docker et Docker Compose, lancez depuis la racine du dépôt :

```sh
docker compose up -d --build --wait
```

Ouvrez [EventHub](http://localhost:8088). Les boutons de connexion rapide permettent de choisir un rôle de démonstration.

| Rôle | Compte local | Ce que vous pouvez essayer |
| --- | --- | --- |
| Participant | `attendee@eventhub.local` | Chercher un événement, réserver, télécharger un billet PDF avec QR code, annuler |
| Organisateur | `organizer@eventhub.local` | Créer un événement, suivre les ventes et contrôler un billet à l’entrée |
| Administrateur | `admin@eventhub.local` | Modérer les événements, bloquer un compte, reconstruire le tableau de bord |

Mot de passe des comptes de démonstration : `EventHub2026!`. Le paiement est simulé. Les ports publiés sont accessibles sur la machine locale.

## Architecture

```mermaid
flowchart LR
    UI["Interface web"] -->|REST| G["API Gateway"]
    G -->|REST| C["Catalogue"]
    G -->|REST| O["Commandes · Saga"]
    G -->|REST| T["Billets"]
    G -->|REST| R["Tableau de bord · CQRS"]
    G -->|REST| N["Notifications"]
    O <-->|Commandes et événements| B["RabbitMQ"]
    B <--> C
    B <--> P["Paiements"]
    P -->|HTTP| X["Prestataire simulé"]
    B <--> T
    B --> R
    B --> N
    B --> F["Fonction PDF / QR"]
    F --> S["Stockage privé"]
```

Chaque service métier possède ses données dans une base PostgreSQL dédiée. Le serveur PostgreSQL est partagé pour la démonstration locale. Les règles métier résident dans les modules de domaine, les cas d’utilisation dans la couche application, et les ports et adaptateurs relient le métier à HTTP, à la base ou aux fournisseurs externes.

## Ce qui se passe pendant un achat

1. **Bloquer les places.** Catalogue vérifie et met à jour la capacité sous verrou transactionnel.
2. **Traiter le paiement.** Commandes pilote la Saga. Une réponse perdue déclenche une réconciliation avec la même clé de paiement.
3. **Confirmer la vente et émettre les billets.** Chaque place donne un billet à usage unique. Une fonction déclenchée par événement génère ensuite le PDF et son QR code.
4. **Mettre à jour les vues.** Reporting et Notifications réagissent aux événements. Les commandes et billets utilisent l’Event Sourcing, et les ventes du tableau de bord CQRS peuvent être recalculées par replay.

En cas d’échec, la Saga peut révoquer les billets, libérer les places et rembourser un débit déjà effectué. L’outbox transactionnelle et les consommateurs idempotents permettent de reprendre après une panne et de traiter les doublons.

## Démo et vérifications

- **Paiement refusé.** Réservez avec ce scénario de paiement dans l’interface, puis suivez l’annulation et la libération des places.
- **Traçage.** Après un achat, cherchez `POST /api/orders` pour le service `gateway` dans [Jaeger](http://localhost:16688). La trace suit les appels et les messages jusqu’à la fonction PDF.
- **Métriques.** Dans [Prometheus](http://localhost:9098), lancez la requête `up` pour vérifier les cibles collectées.
- **Replay.** Depuis l’espace administrateur, déclenchez la reconstruction du tableau de bord. Elle recalcule les ventes sans relancer les effets métier.

Pour reproduire les vérifications locales, lancez la suite de tests avec Docker Compose.

```sh
./scripts/test.sh
```

[API du Gateway](http://localhost:8088/docs) · [Interface RabbitMQ](http://localhost:15688)

## Structure et configuration

| Dossier | Contenu |
| --- | --- |
| `services/` | Domaines métier, cas d’utilisation, ports et adaptateurs |
| `shared/` | Persistance, broker, sécurité et télémétrie |
| `functions/ticket_document/` | Génération de billets PDF et QR, adaptateurs de stockage |
| `web/` | Interface française |
| `observability/` | Configuration et règles Prometheus |
| `scripts/`, `tests/` | Démarrage, scénario de validation et tests |

Le projet démarre avec les modes locaux. Pour configurer les adaptateurs Supabase Auth, Supabase Storage et Resend, copiez `.env.example` vers `.env` et renseignez les paramètres de votre compte. Les adaptateurs ont été testés hors ligne. Le parcours avec des comptes hébergés reste à valider. La fonction PDF s’exécute dans un runner local.

Projet de **Younes Boussalah** pour le module Cloud Application Development.
