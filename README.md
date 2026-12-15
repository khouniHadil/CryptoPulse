<div align="center">

# ⚡ CryptoPulse

### *From Raw Crypto Data to Intelligent Market Insights.*

**Plateforme Data Engineering & Machine Learning appliquée aux marchés cryptomonnaies**  
Pipeline Medallion automatisé (**Bronze → Silver → Gold**) sur **DuckDB / MotherDuck & dbt**, détection statistique et multivariée d'anomalies, et dashboard décisionnel **Streamlit** en lecture seule.

<p>
  <a href="https://github.com/khouniHadil/CryptoPulse/actions/workflows/ci.yml">
    <img src="https://github.com/khouniHadil/CryptoPulse/actions/workflows/ci.yml/badge.svg" alt="CI Status"/>
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-0EA5E9?style=flat-square" alt="License MIT"/>
  </a>
  <img src="https://img.shields.io/badge/Python-3.11-1E3A8A?style=flat-square&logo=python&logoColor=22D3EE" alt="Python 3.11"/>
  <img src="https://img.shields.io/badge/DuckDB-1.5.6-0B122B?style=flat-square&logo=duckdb&logoColor=22D3EE" alt="DuckDB"/>
  <img src="https://img.shields.io/badge/MotherDuck-Cloud_OLAP-0EA5E9?style=flat-square" alt="MotherDuck"/>
  <img src="https://img.shields.io/badge/dbt-1.8.7-8B5CF6?style=flat-square&logo=dbt&logoColor=white" alt="dbt"/>
  <img src="https://img.shields.io/badge/ML-scikit--learn_1.5.2-7C3AED?style=flat-square&logo=scikitlearn&logoColor=white" alt="Machine Learning"/>
  <img src="https://img.shields.io/badge/Streamlit-1.39.0-14B8A6?style=flat-square&logo=streamlit&logoColor=white" alt="Streamlit"/>
  <img src="https://img.shields.io/badge/CI%2FCD-GitHub_Actions-0F172A?style=flat-square&logo=githubactions&logoColor=38BDF8" alt="CI/CD"/>
</p>

<p>
  <a href="#-installation-et-ex%C3%A9cution"><strong>Lancer en local</strong></a> ·
  <a href="https://github.com/khouniHadil/CryptoPulse"><strong>Repository GitHub</strong></a> ·
  <a href="PROJECT_SPEC.md"><strong>Spécification Architecture</strong></a> ·
  <a href="#-captures-d%C3%A9cran-du-dashboard"><strong>Captures réelles</strong></a>
</p>

> **Dashboard en ligne :** *En cours de déploiement sur Streamlit Community Cloud — entièrement exécutable en local sur `dev.duckdb` en 5 commandes (ou via Docker Compose).*

</div>

---

> **English Executive Summary:** **CryptoPulse** is an end-to-end financial data platform following the Medallion architecture (**Bronze → Silver → Gold**) on **DuckDB / MotherDuck** and **dbt**, combined with two non-lookahead anomaly detectors (**Robust Z-score MAD** and **Isolation Forest**), **81 dbt data quality tests**, **76 pytest checks**, and a **read-only 4-page Streamlit & Plotly dashboard**. Since October 30, 2026, automated workflows have ingested **161,104 raw market snapshots** across 50 tracked cryptocurrencies.

---

## 🎯 Problème métier & En 30 secondes

> **"Quelles cryptomonnaies présentent un comportement statistiquement anormal en ce moment, et le sentiment global du marché (Fear & Greed) l'explique-t-il ?"**

Les marchés cryptomonnaies opèrent 24h/24 avec de fortes asymétries de volatilité entre actifs majeurs, altcoins et stablecoins. **CryptoPulse** transforme ces flux bruts en signaux auditables :

1. **Collecte continue** des 50 premières cryptomonnaies (CoinGecko) toutes les ~15 min et du sentiment quotidien (Alternative.me).
2. **Normalisation & modélisation dimensionnelle** sous dbt avec contrôle strict des trous temporels, des fuseaux UTC et des `NaN`.
3. **Détection d'anomalies** par deux approches complémentaires (`zscore_v2` robuste et `iforest_v2`), agrégées en événements systémiques par créneaux de 15 minutes (`mart_anomaly_events`).
4. **Restitution BI sécurisée** exposant explicitement la fraîcheur réelle de chaque couche (`Bronze`, `Gold`, `ML`) sans jamais masquer un retard ni remplacer un `NULL` par `0`.

---

## 🔄 Workflow Data Engineering & ML (Architecture animée)

<div align="center">
  <img src="docs/assets/cryptopulse_workflow.gif" alt="CryptoPulse Data Engineering and ML Workflow" width="100%"/>
</div>

<p align="center">
  <a href="docs/assets/cryptopulse_workflow.svg">📄 Version statique haute résolution (SVG)</a> ·
  <a href="#diagramme-mermaid-statique">📐 Diagramme Mermaid</a>
</p>

<details id="diagramme-mermaid-statique">
<summary>Afficher la version texte / Mermaid du pipeline</summary>

```mermaid
flowchart TB
    API["CoinGecko API (/coins/markets Top 50, ~15 min) + Alternative.me API (Fear & Greed, 24h)"]
    ING["Data Ingestion (Python · Requests · Tenacity · GitHub Actions + cron-job.org)"]
    BRZ["Bronze Layer (raw_markets / raw_fear_greed · MotherDuck Append-Only)"]
    SLV["Silver Layer (Cleaning / Deduplication / Naive UTC · dbt Views)"]
    GLD["Gold Layer (Dimensions / Facts / Marts · 81 dbt Tests)"]
    ML["Machine Learning (Robust Z-score MAD v2 & Isolation Forest v2)"]
    SC["Anomaly Scores (ml.anomaly_scores & 15-min Systemic Buckets)"]
    BI["Streamlit Dashboard (4 Interactive Pages · Plotly · Read-Only)"]
    INS["Market Insights (Volatility · BTC Correlations · Sentiment · Systemic Shocks)"]

    API --> ING --> BRZ --> SLV --> GLD --> ML --> SC --> BI --> INS
    GLD --> BI
```

</details>

---

## 📊 Métriques & Résultats mesurés

Toutes les valeurs ci-dessous sont mesurées directement sur la base de production `md:cryptopulse` (requête `read_only=True` du `2026-12-15`) ou lors des builds CI locaux :

| Indicateur | Valeur vérifiée | Périmètre & Source de mesure |
|---|---|---|
| **Volume Bronze ingéré** | **161 104 lignes** (`raw_markets`) · **53 lignes** (`raw_fear_greed`) | `md:cryptopulse` (`2026-10-30` → `2026-12-15`) |
| **Volume Gold & ML** | **159 669 lignes** (`fact_prices`) · **310 680 scores** (`anomaly_scores`) | `md:cryptopulse` (`read_only=True`) |
| **Cryptomonnaies suivies** | **50 coins** au dernier relevé (`59` distincts cumulés) | `gold.fact_prices` (rotations Top 50 CoinGecko) |
| **Cadence d'ingestion mesurée** | **4.07 relevés / heure** en moyenne (sur `784` heures) | `bronze.raw_markets` depuis le `2026-11-11` |
| **Tests qualité dbt** | **81 data tests** (`12` modèles, `3` seeds, `3` sources) | `dbt build --target local` (`PASS=96`, `0` warning) |
| **Tests Python (`pytest`)** | **76 tests** (`extract`, `load`, `dbt_gold`, `ml`, `dashboard`, `smoke`) | [`tests/`](tests/) (`76 passed`) |
| **Temps d'exécution mesurés** | **`5.67 s`** dbt build (`14.08 s` total) · **`37.07 s`** suite `pytest` | Mesure locale Windows / DuckDB `1.5.6` |

---

## 📸 Captures d'écran du Dashboard

Captures authentiques réalisées par navigateur headless sur les données réelles de CryptoPulse (bandeau d'observabilité Bronze / Gold / ML visible sur chaque page, sans masquage des retards d'orchestration).

### 1. Dashboard Home — KPIs Macro, Fraîcheur & Insights Factuels
<p align="center">
  <img src="docs/screenshots/home.png" alt="CryptoPulse Dashboard Home" width="95%"/>
</p>

### 2. Market Overview — Dominance BTC, Top 10 & Courbes Normalisées (Base 100)
<p align="center">
  <img src="docs/screenshots/market_overview.png" alt="CryptoPulse Market Overview" width="95%"/>
</p>

### 3. Correlation & Volatility — Volatilité 24 h / 7 j & Corrélations Bitcoin
*Lorsque le jour UTC en cours compte moins de 48 relevés (ici relevé de `05:58 UTC`), `vol_24h` affiche explicitement `"Données insuffisantes (< 48 obs)"` plutôt qu'un `0` trompeur.*
<p align="center">
  <img src="docs/screenshots/volatility.png" alt="CryptoPulse Volatility and BTC Correlation" width="95%"/>
</p>

### 4. Fear & Greed — Sentiment Historique & Rendements par Zone
<p align="center">
  <img src="docs/screenshots/sentiment.png" alt="CryptoPulse Fear and Greed Sentiment" width="95%"/>
</p>

### 5. Anomaly Detection — Alertes ML (`zscore_v2` / `iforest_v2`) & Chocs Systémiques
<p align="center">
  <img src="docs/screenshots/anomalies.png" alt="CryptoPulse ML Anomaly Detection" width="95%"/>
</p>

---

## 🛠️ Architecture Technique & Stack

| Couche | Technologies | Rôle dans le pipeline |
|---|---|---|
| **Data Sources** | CoinGecko API (`/coins/markets`), Alternative.me API | Prix, volumes, market caps Top 50 (~15 min) & indice Fear & Greed (24 h) |
| **Ingestion** | Python `3.11`, `requests==2.32.3`, `tenacity==8.5.0`, GitHub Actions, `cron-job.org` | Retries exponentiels, déclenchement externe `workflow_dispatch`, insertion idempotente |
| **Storage** | DuckDB `1.5.6` (`dev.duckdb`), MotherDuck (`md:cryptopulse`) | OLAP embarqué en dev local/CI ; base cloud serverless partagée en production |
| **Transformation** | `dbt-core==1.8.7`, `dbt-duckdb==1.8.3`, SQL Medallion | Silver (`view`, déduplication, UTC naïf) → Gold (`table` & `view` en lecture ML) |
| **Machine Learning** | `scikit-learn==1.5.2`, `numpy==1.26.4`, `pandas==2.2.3` | Détecteurs fenêtrés sans fuite temporelle (`zscore_v2` MAD & `iforest_v2`) |
| **Visualization** | `streamlit==1.39.0`, `plotly==5.24.1` | 4 pages analytiques + accueil, connexion `read_only=True`, `SELECT` paramétrés |
| **Quality & CI/CD** | `pytest==8.3.3`, `ruff==0.7.1`, dbt tests, GitHub Actions (`@v7`) | 81 tests dbt, 76 tests Python, lint/format, `dbt source freshness` |

### Preuves vérifiables par compétence

| Compétence | Implémentation & Preuve dans le dépôt |
|---|---|
| **Ingestion idempotente & résilience** | [`ingestion/extract.py`](ingestion/extract.py) (`tenacity`), [`ingestion/load.py`](ingestion/load.py) (`PRIMARY KEY (coin_id, last_updated)`, `ON CONFLICT DO NOTHING`) et tests [`test_extract.py`](tests/test_extract.py) / [`test_load.py`](tests/test_load.py). |
| **Modélisation dimensionnelle** | Clé naturelle conservée dans [`dim_coin.sql`](dbt_project/models/gold/dim_coin.sql), calendrier ISO [`dim_date.sql`](dbt_project/models/gold/dim_date.sql) (`date_key`), clé MD5 `price_sk` et `LAG()` contrôlé dans [`fact_prices.sql`](dbt_project/models/gold/fact_prices.sql). |
| **Qualité dbt & contrats de données** | 81 `data_tests` dans [`silver/schema.yml`](dbt_project/models/silver/schema.yml) et [`gold/schema.yml`](dbt_project/models/gold/schema.yml), 5 tests SQL singuliers ([`assert_gap_returns_null.sql`](dbt_project/tests/assert_gap_returns_null.sql), [`assert_no_nan_or_inf_in_marts.sql`](dbt_project/tests/assert_no_nan_or_inf_in_marts.sql)) et [`sources.yml`](dbt_project/models/sources.yml). |
| **CI/CD & Orchestration concurrente** | [`ci.yml`](.github/workflows/ci.yml) sans secret, sérialisation `group: motherduck-prod` sur [`ingest.yml`](.github/workflows/ingest.yml), [`dbt_prod.yml`](.github/workflows/dbt_prod.yml) et [`ml_scoring.yml`](.github/workflows/ml_scoring.yml), sonde [`check_freshness.py`](scripts/check_freshness.py). |
| **Dashboard BI sécurisé** | [`app/db.py`](app/db.py) (`read_only=True`, zéro `SELECT *` sur `fact_prices`), [`app/components.py`](app/components.py), garde-fou pytest anti-DDL/DML et anti-repli silencieux dans [`tests/test_dashboard.py`](tests/test_dashboard.py). |
| **Gestion stricte des secrets** | [`profiles.ci.yml`](dbt_project/profiles.ci.yml), assainissement `sed`/`.strip()` des tokens avec `\n`, [`.gitignore`](.gitignore) complet et tests unitaires dans [`tests/test_dbt_gold.py`](tests/test_dbt_gold.py). |

---

## 🤖 Machine Learning : Détection d'Anomalies (`zscore_v2` & `iforest_v2`)

Deux approches complémentaires évaluent chaque relevé sans fuite temporelle future et écrivent de manière idempotente sur `(coin_id, last_updated, model_name)` ([`ml/run.py`](ml/run.py)) :

| Caractéristique | A. Robust Z-score (`zscore_v2`, MAD) | B. Isolation Forest (`iforest_v2`) |
|---|---|---|
| **Code source** | [`ml/anomaly_zscore.py`](ml/anomaly_zscore.py) | [`ml/anomaly_iforest.py`](ml/anomaly_iforest.py) |
| **Méthode** | Statistique univariée robuste : **Médiane + MAD normalisée** ($1.4826 \times \text{MAD}$) sur fenêtre $[t - 24\text{h}, t)$ | Modèle non supervisé multivarié entraîné **par coin** sur les 7 jours antérieurs $[D-7\text{j}, D\text{ 00:00})$ |
| **Variables** | `return_pct` et log-ratio instantané du volume $\Delta \ln(V_t)$ | `return_pct`, `spread_1h_pct`, `vol_log_ratio` (features locales stationnaires) |
| **Gestion du bruit & stablecoins** | Plancher $\sigma_{\text{floor}} = 0.20\%$ neutralisant la micro-variance stablecoins ; seuil $\|z\| > 4.0$ | Contamination fixée à `0.015` (1.5 %) ; exclusion de `spread_24h_pct` pour éviter les dérives |
| **Support minimal** | `min_obs = 20` relevés valides (sinon `NULL`, jamais `0`) | `min_train_obs = 70` relevés sur 7 jours (sinon `NULL`) |

### Évaluation comparative (`python -m ml.evaluate`, anomalies synthétiques `seed=42`)

Résultats mesurés sur jeu synthétique contrôlé (10 jours à 15 min, 7 j d'entraînement, 3 j d'évaluation, 11 anomalies injectées — version **`v2`**) :

| Modèle (`v2`, calibrage non indépendant 12–13/11) | Amplitude choc | Injectées | TP | FP | Précision | Rappel | F1-Score |
|---|---|---|---|---|---|---|---|
| `zscore_v2 (threshold=4.0)` | $\times 2$ | 11 | 2 | 1 | **66.7 %** | 18.2 % | **28.6 %** |
| `iforest_v2 (contam=0.015)` | $\times 2$ | 11 | 2 | 12 | 14.3 % | 18.2 % | 16.0 % |
| `zscore_v2 (threshold=4.0)` | $\times 3$ | 11 | 6 | 3 | **66.7 %** | **54.5 %** | **60.0 %** |
| `iforest_v2 (contam=0.015)` | $\times 3$ | 11 | 3 | 15 | 16.7 % | 27.3 % | 20.7 % |
| `zscore_v2 (threshold=4.0)` | $\times 5$ | 11 | 10 | 4 | **71.4 %** | **90.9 %** | **80.0 %** |
| `iforest_v2 (contam=0.015)` | $\times 5$ | 11 | 7 | 23 | 23.3 % | 63.6 % | 34.1 % |

> [!WARNING]
> **Précautions méthodologiques obligatoires :**
> 1. Ces scores proviennent d'anomalies **synthétiques** (chocs gaussiens/multiplicatifs injectés) et **ne constituent pas des performances validées en production**.
> 2. Les hyperparamètres de `zscore_v2` et `iforest_v2` sont issus d'un **calibrage non indépendant sur les journées des 12 et 13 novembre 2026**.
> 3. Ces modèles détectent des atypicités statistiques (sans démontrer de lien de causalité entre sentiment et prix).

---

## 🧠 Décisions de conception & Compromis

- **Grain de `fact_prices` & clé `(coin_id, last_updated)`** : 1 ligne = 1 crypto × 1 relevé CoinGecko (`price_sk` MD5). Dédupliquer sur `last_updated` évite de surcompter les appels API redondants quand CoinGecko n'a pas rafraîchi sa cote.
- **`view` vs `table` (Silver, Gold, ML)** : Silver en `view` (légère, toujours à jour) ; `fact_prices`, agrégats et marts analytiques en `table` (rebuild complet pour fiabiliser `LAG()`) ; `mart_anomalies` et `mart_anomaly_events` en `view` pour qu'aucun `dbt build` n'écrase `ml.anomaly_scores`.
- **Trous temporels explicites (`max_gap_minutes = 45`)** : tout écart `> 45 min` produit un `return_pct = NULL` (jamais `0`) pour ne pas biaiser les écarts-types à la baisse.
- **Chocs systémiques (`mart_anomaly_events`)** : regroupement par créneau de 15 min (`time_bucket`), exclusion des 12 stablecoins/tokens à rendement de [`stablecoins.csv`](dbt_project/seeds/stablecoins.csv), et qualification `is_systemic = TRUE` si `>= 30 %` des coins non stables scorés alertent (minimum `20` coins, sinon `NULL`).
- **Conversion `NaN` / `inf` → `NULL`** : protection systématique dans [`mart_correlation.sql`](dbt_project/models/gold/mart_correlation.sql) et [`mart_volatility.sql`](dbt_project/models/gold/mart_volatility.sql) avec bornage `GREATEST(-1.0, LEAST(1.0, x))`.

---

## 🧯 Journal d'incidents (réels & résolus)

| Incident | Symptôme | Cause | Détection | Correction |
|---|---|---|---|---|
| **Cron GitHub irrégulier** | 3 à 6 ingestions/j au lieu de 96 (trous 4–8 h) | Files d'attente du `schedule` GitHub sur runners partagés | `dbt source freshness` en `ERROR STALE` (> 90 min) | Webhook `cron-job.org` (15 min) → `4.07` relevés/h depuis le 11/11 + [`check_freshness.py`](scripts/check_freshness.py) |
| **Secret avec `\n` ou guillemets** | Échec auth MotherDuck en CI/prod | Saut de ligne / guillemets dans le secret copié | Erreur de connexion workflow prod | Nettoyage `sed` + `.strip()` + tests unitaires dédiés |
| **YAML `tests:` déprécié & apostrophes** | Warning dbt 1.8 et fragilité YAML | Clé `tests:` sur `mart_anomaly_events` + apostrophes simples | Logs `dbt build` & revue schéma | Migration `data_tests:` + guillemets doubles + `dbt parse` vert |
| **`NaN` de corrélation en prod** | Échec `accepted_range [-1, 1]` sur 4 lignes (`hashnote-usyc`, `ondo-us-dollar-yield`, 14–15/11) | Rendements constants → écart-type nul (`CORR = 0/0 = NaN`) | Échec bloquant de `dbt_prod.yml` | `isnan`/`isinf` → `NULL` + bornage `[-1, 1]` + test singulier [`assert_no_nan_or_inf_in_marts.sql`](dbt_project/tests/assert_no_nan_or_inf_in_marts.sql) |
| **Sur-alertes `zscore_v1`** | > 66 % alertes dues au volume 24 h ; 22 % fausses alertes Tether | Volume cumulé autocorrélé ($\rho_1 \approx 0.95$) & $\sigma \approx 0.004\%$ | Audit Phase 5 par feature et actif | Passage à `zscore_v2` (Médiane/MAD, $\sigma_{\text{floor}}=0.20\%$, $\Delta \ln V$) — calibrage non indépendant 12–13/11 |
| **Secret réel dans `.env.example`** | Vrai `MOTHERDUCK_TOKEN` suivi par Git avant ouverture publique | Jeton actif copié dans `.env.example` | Audit `git log -p` (`eyJ`) | Jeton révoqué, placeholder rétabli, historique réécrit en un commit propre |

---

## ⚠️ Limites connues & Pistes d'amélioration

### Limites connues
1. **Pas de vérité terrain en production** : le rappel réel du ML sur les marchés n'est pas mesurable ; les métriques de `ml.evaluate` portent uniquement sur des chocs synthétiques.
2. **Calibrage non indépendant (`12–13/11/2026`)** : les seuils `zscore_v2` et `iforest_v2` sont sensibles aux changements de régime de volatilité et aux queues épaisses.
3. **Événement systémique du `15/11` conclu par inférence interne** : `mart_anomaly_events` relève un pic de `52.4 %` (`zscore_v2`) à `67.4 %` (`iforest_v2`) sur nos seules données, sans croisement avec des flux d'actualités ni de carnets d'ordres.
4. **Plan gratuit MotherDuck sans lecture seule serveur** : faute de tokens *Read Scaling*, la lecture seule du dashboard est garantie côté applicatif (`read_only=True`, `SELECT` paramétrés, test pytest anti-DDL/DML) avec un token dédié.
5. **Ordonnanceur GitHub Actions *best effort*** : file d'attente sur runners partagés et pause automatique des crons après 60 jours sans commit.

### Pistes d'évolution
- Migration vers un **MotherDuck Share** ou token *Read Scaling* serveur.
- Alerting webhook (Discord / Telegram) sur franchissement systémique confirmé.
- Tests automatisés UI multi-pages (`AppTest` / Playwright) dans la CI.
- Ajout d'une seconde source de prix (ex. Binance/Kraken) pour croiser les anomalies mono-API et élargir `stablecoins.csv` (ex. `global-dollar`).

---

## 💻 Installation et Exécution

### Linux / macOS

```bash
# 1. Environnement virtuel et dépendances
python -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. Configuration locale (aucun token requis)
cp .env.example .env && cp dbt_project/profiles.ci.yml dbt_project/profiles.yml

# 3. Initialisation DuckDB (table ML) & packages dbt
.venv/bin/python ml/init_tables.py && .venv/bin/python scripts/dbt_run.py deps

# 4. Chargement des seeds de test & build dbt (Silver + Gold + 81 tests)
.venv/bin/python scripts/dbt_run.py seed --target local && .venv/bin/python scripts/dbt_run.py build --target local

# 5. Lancement du dashboard Streamlit (mode local explicite)
APP_MODE=local .venv/bin/python -m streamlit run app/streamlit_app.py
```

### Windows PowerShell

```powershell
# 1. Environnement virtuel et dépendances
python -m venv .venv; .venv\Scripts\pip.exe install -r requirements.txt

# 2. Configuration locale (aucun token requis)
Copy-Item .env.example .env; Copy-Item dbt_project\profiles.ci.yml dbt_project\profiles.yml

# 3. Initialisation DuckDB (table ML) & packages dbt
.venv\Scripts\python.exe ml/init_tables.py; .venv\Scripts\python.exe scripts/dbt_run.py deps

# 4. Chargement des seeds de test & build dbt (Silver + Gold + 81 tests)
.venv\Scripts\python.exe scripts/dbt_run.py seed --target local; .venv\Scripts\python.exe scripts/dbt_run.py build --target local

# 5. Lancement du dashboard Streamlit (mode local explicite)
$env:APP_MODE = "local"; .venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

### Tests, Documentation dbt & Docker (dashboard local)

```bash
# Qualité code & suite complète (76 tests)
.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check . && .venv/bin/python -m pytest -v --tb=short

# Catalogue dbt docs & graphe de lineage (http://localhost:8080)
.venv/bin/python scripts/dbt_run.py docs generate --target local
cd dbt_project && dbt docs serve --profiles-dir . --port 8080

# Docker Compose (dashboard en mode local uniquement, volume ./data monté en lecture seule)
docker compose up --build
```

---

## À propos de moi / Travaillons ensemble

Je suis **[Nom]**, **AI Engineer** — ce dépôt illustre ma pratique sur la couche données et analytique qui soutient les systèmes d'IA : ingestion fiable, modélisation dbt testée, observabilité et mise à disposition BI sécurisée.

- **GitHub** : `[GitHub]`
- **LinkedIn** : `[LinkedIn]`
- **E-mail** : `[e-mail]`

---

## 📄 Licence

Distribué sous licence [MIT](LICENSE).
