# Faya

**Application PWA mobile-first de recherche et de réservation de bouteilles de gaz domestique** (Cameroun · `Africa/Douala` · FCFA · bilingue FR/EN).

Faya permet aux clients de repérer rapidement les dépôts ouverts autour d'eux (par géolocalisation, adresse ou quartier), de consulter les tarifs réels (recharge, échange multi-marques, première acquisition) ainsi que la disponibilité en stock, et de réserver leur bouteille pour un retrait direct au comptoir.

---

## Aperçu mobile

### Parcours client

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/screenshots/mobile-home-depots.png" width="230" alt="Accueil et recherche de dépôts ouverts" /><br />
      <sub><strong>1. Recherche &amp; filtres</strong><br />Dépôts ouverts, tarifs en FCFA et badges stock</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/mobile-order-sheet.png" width="230" alt="Panneau de réservation pour retrait au dépôt" /><br />
      <sub><strong>2. Réservation pour retrait</strong><br />Choix de l'opération, échange multi-marques &amp; total figé</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/mobile-order-tracking.png" width="230" alt="Suivi de commande active avec code retrait et compte à rebours" /><br />
      <sub><strong>3. Suivi en temps réel</strong><br />Code retrait, compte à rebours 15 min &amp; notifications</sub>
    </td>
  </tr>
</table>

### Portail responsable dépôt

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/mobile-portal-orders.png" width="230" alt="Portail responsable : file commandes et indicateurs d'activité" /><br />
      <sub><strong>4. Commandes &amp; indicateurs</strong><br />File d'attente, validation rapide et métriques 7j / 30j</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/mobile-portal-stocks.png" width="230" alt="Portail responsable : gestion des stocks par catégorie" /><br />
      <sub><strong>5. Stocks par catégorie</strong><br />Physique, réservé, disponible et mouvements immuables</sub>
    </td>
  </tr>
</table>

---

## Démarrage rapide pour tester (avec Docker — recommandé)

**Prérequis :** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (ou Docker + Compose v2 sous Linux).

### 1. Cloner et lancer la plateforme

```bash
git clone https://github.com/ThePerformer0/FAYA.git
cd FAYA
docker compose up --build
```

*(Aucune configuration `.env` n'est obligatoire pour le mode démo local : `docker-compose.yml` démarre PostgreSQL/PostGIS, l'API Django, le worker d'expiration et le frontend React sur le port `5173`.)*

### 2. Peupler des données de démonstration (Douala)

Dans un second terminal, une fois les conteneurs démarrés :

```bash
docker compose exec api python manage.py seed_demo
```

### 3. Ouvrir l'application

- **Application PWA :** http://localhost:5173
- **Administration Django :** http://localhost:5173/admin/
- **Documentation OpenAPI (Swagger) :** http://localhost:8000/api/v1/docs/

### Comptes de démonstration créés par `seed_demo`

| Rôle | Email | Mot de passe | Ce que vous pouvez tester |
|---|---|---|---|
| **Client** | `client@faya.demo` | `FayaDemo2026!` | Recherche, filtres, itinéraire, réservation, suivi avec compte à rebours, notifications |
| **Responsable dépôt (Akwa)** | `manager.akwa@faya.demo` | `FayaDemo2026!` | Portail `/depot` : stocks par catégorie, journal immuable, offres, file commandes, indicateurs |
| **Responsable dépôt (Bonapriso)** | `manager.bonapriso@faya.demo` | `FayaDemo2026!` | Isolation stricte multi-dépôts |
| **Administrateur** | `admin@faya.demo` | `FayaDemo2026!` | Django Admin (`/admin/`) : catalogue central, validation dépôts, suspensions, audit |

---

## Démarrage sans Docker (natif Windows / macOS / Linux)

**Prérequis :** Python 3.12+, Node.js 22+, PostgreSQL 16+ avec extension **PostGIS**.

### 1. Base de données PostgreSQL + PostGIS

Créer une base `faya` avec l'extension PostGIS (`CREATE EXTENSION postgis;`), puis copier `.env.example` vers `.env` et adapter `POSTGRES_HOST=127.0.0.1`, `POSTGRES_PORT`, `POSTGRES_PASSWORD`, `DJANGO_SETTINGS_MODULE=config.settings.dev`, `DJANGO_DEBUG=True`, `AUTH_COOKIE_SECURE=False`.

### 2. Backend Django

```bash
cd backend
python -m venv .venv
# Linux / macOS : source .venv/bin/activate
# Windows PowerShell : .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python manage.py migrate
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000
```

### 3. Frontend React / PWA

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

Pour tester le **Service Worker PWA et le mode hors-ligne** en production locale :

```bash
cd frontend
npm run build
npm run preview -- --host 127.0.0.1 --port 4173
```

---

## Fonctionnalités principales

- **Recherche & géolocalisation PostGIS :** tri par ouverture et distance réelle, filtres marque / capacité / opération / ouvert maintenant, carte interactive Leaflet à la demande, façade de géocodage d'adresse (`/api/v1/geo/geocode/`) avec cache et rate-limiting.
- **Stocks fiables & immuables :** suivi par catégorie (`FULL`, `EMPTY`, `NEW`, `DEPOSIT`), journal `StockMovement` protégé par trigger PostgreSQL `BEFORE UPDATE OR DELETE`, réservation atomique `select_for_update` sans survente.
- **Cycle de vie commandes à 6 états :** `PENDING → CONFIRMED → PICKED_UP` (ou `REFUSED` / `CANCELLED` / `EXPIRED`), prix figés en FCFA, compte à rebours 15 min (réponse dépôt) et échéance de retrait bornée à l'heure de fermeture.
- **Anti-abus & notifications :** expiration automatique idempotente + lazy check, suspension automatique 7 jours après 3 retraits non effectués sur 30 jours glissants (levée auditée en Admin), centre de notifications in-app + outbox Web Push VAPID.
- **PWA & mode hors-ligne consultatif :** manifeste installable, Service Worker Workbox + Web Push, persistance locale des consultations publiques, désactivation automatique des mutations hors-ligne.
- **Sécurité :** authentification JWT hybride (Access token en RAM, Refresh token rotatif en cookie `HttpOnly; SameSite=Lax`), hachage Argon2, throttling anti-spoofing, validation binaire/WebP des images produits, en-têtes HTTP défensifs (CSP, HSTS, `nosniff`, `Referrer-Policy`).

---

## Lancer les tests & contrôles qualité

```bash
# Backend (lint, schéma OpenAPI, ~2 717 tests unitaires, intégration, concurrence & sécurité)
cd backend
ruff check apps config
python manage.py spectacular --validate --fail-on-warn
pytest -q

# Frontend (lint, TypeScript strict, build PWA)
cd frontend
npm run lint
npm run typecheck
npm run build
```

---

## Licence

Ce projet est distribué sous licence **MIT**. Voir le fichier [LICENSE](LICENSE) pour plus de détails.

