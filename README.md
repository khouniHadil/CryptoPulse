# CryptoPulse

[![CI – Lint & Tests](https://github.com/khouniHadil/CryptoPulse/actions/workflows/ci.yml/badge.svg)](https://github.com/khouniHadil/CryptoPulse/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB.svg)](pyproject.toml)
[![dbt 1.8.7](https://img.shields.io/badge/dbt--duckdb-1.8.3-FF694B.svg)](dbt_project/dbt_project.yml)
[![DuckDB 1.5.6](https://img.shields.io/badge/DuckDB%20%2F%20MotherDuck-1.5.6-FFF000.svg)](requirements.txt)
[![Streamlit 1.39](https://img.shields.io/badge/Streamlit-1.39.0-FF4B4B.svg)](app/requirements.txt)

> **English summary:** CryptoPulse is an end-to-end crypto market data pipeline (Bronze → Silver → Gold Medallion architecture on DuckDB/MotherDuck + dbt) paired with causal anomaly detection (`zscore_v2` MAD and `iforest_v2`), automated quality gates (81 dbt tests, 76 pytest tests), and a read-only 4-page Streamlit dashboard.

Pipeline Data & Analytics Engineer sur le marché des cryptomonnaies : ingestion continue, modélisation dimensionnelle dbt sur DuckDB/MotherDuck, détection statistique d'anomalies et dashboard décisionnel en lecture seule.

- **Dashboard en ligne** : `https://<votre-app>.streamlit.app` *(placeholder à remplacer après déploiement sur Streamlit Community Cloud)*
- **Captures d'écran** *(placeholders dans `docs/screenshots/`, à ajouter après déploiement)* :
  - Accueil & fraîcheur : `docs/screenshots/home.png`
  - Volatilité & corrélations : `docs/screenshots/volatility.png`
  - Anomalies & chocs systémiques : `docs/screenshots/anomalies.png`

---

## En 30 secondes

- **Problème métier** : *"Quelles cryptomonnaies présentent un comportement statistiquement anormal en ce moment, et le sentiment global du marché (Fear & Greed) l'explique-t-il ?"*
- **Ce que fait le pipeline** : collecte toutes les 15 minutes les 50 premières cryptomonnaies par capitalisation via CoinGecko et quotidiennement l'indice Fear & Greed via Alternative.me, stocke l'historique brut en Bronze (*append-only*), déduplique et normalise en Silver, construit les dimensions, faits et marts Gold sous dbt, calcule deux modèles de détection d'anomalies (`zscore_v2` et `iforest_v2`), et expose les résultats dans un dashboard Streamlit de 4 pages.
- **Ce qui tourne en continu** : ingestion planifiée toutes les 15 minutes en production sur MotherDuck depuis le `2026-10-30` (mesuré au `2026-12-15`).

| Indicateur mesuré | Valeur réelle | Source / Commande de mesure |
|---|---|---|
| Volume Bronze ingéré | **161 104 lignes** (`raw_markets`) + **53 lignes** (`raw_fear_greed`) | Requête `read_only=True` sur `md:cryptopulse` (`2026-10-30` → `2026-12-15`) |
| Cryptomonnaies suivies | **50 coins** au dernier relevé (`59` distincts cumulés sur la période) | `gold.fact_prices` (`md:cryptopulse`) |
| Tests qualité dbt | **81 data tests** (`12` modèles, `3` seeds, `3` sources) | [`dbt_project/models/`](dbt_project/models/gold/schema.yml) (`PASS=96`) |
| Suite de tests Python | **76 tests** (`extract`, `load`, `dbt_gold`, `ml`, `dashboard`, `smoke`) | `pytest` sur [`tests/`](tests/test_dashboard.py) |
| Durée du dernier run mesuré | **`5.67 s`** côté dbt (`14.08 s` process complet) · **`58.07 s`** (`pytest`) | `scripts/dbt_run.py build --target local` et `pytest` |

---

## Architecture

```mermaid
flowchart LR
    CG["CoinGecko API (/coins/markets - Top 50, 15 min)"] --> ING["GitHub Actions: ingest.yml"]
    FG["Alternative.me API (Fear & Greed, 1x/jour)"] --> ING
    CJ["cron-job.org (workflow_dispatch 15 min)"] --> ING
    ING -->|"Append-only (MotherDuck)"| BRZ["Bronze: raw_markets, raw_fear_greed"]
    BRZ -->|"dbt views (dedup, UTC)"| SLV["Silver: stg_markets, stg_fear_greed"]
    SLV -->|"dbt_prod.yml (tables + tests)"| GLD["Gold: dim_coin, dim_date, fact_prices, agg_hourly, agg_daily, mart_volatility, mart_correlation, mart_sentiment, mart_anomaly_events"]
    GLD -->|"ml_scoring.yml (zscore_v2 & iforest_v2)"| ML["ML: ml.anomaly_scores"]
    ML -->|"Vue Gold sans DDL"| GLD_ANOM["Gold: mart_anomalies"]
    GLD -->|"Lecture seule applicative"| APP["Dashboard Streamlit (4 pages + Plotly)"]
    GLD_ANOM --> APP
    BRZ -->|"Fraicheur uniquement"| APP
```

- **Ingestion & Orchestration** ([`ingestion/`](ingestion/run.py), [`.github/workflows/`](.github/workflows/ingest.yml)) : `cron-job.org` déclenche `ingest.yml` toutes les 15 min via `workflow_dispatch` pour éviter les retards du cron GitHub. Les appels HTTP utilisent `tenacity` (backoff exponentiel) et écrivent directement dans MotherDuck sans disque persistant.
- **Bronze** ([`ingestion/load.py`](ingestion/load.py), [`dbt_project/models/sources.yml`](dbt_project/models/sources.yml)) : tables `raw_markets` et `raw_fear_greed` en mode *append-only* avec horodatage système `ingested_at` UTC et `source_url`. Aucune donnée brute n'est modifiée ni écrasée.
- **Silver** ([`dbt_project/models/silver/`](dbt_project/models/silver/stg_markets.sql)) : matérialisé en `view` (`stg_markets`, `stg_fear_greed`). Déduplique les relevés sur `(coin_id, last_updated)` en conservant l'`ingested_at` le plus récent et convertit tous les horodatages en `TIMESTAMP` naïfs UTC homogènes.
- **Gold** ([`dbt_project/models/gold/`](dbt_project/models/gold/fact_prices.sql)) : schéma en étoile (`dim_coin`, `dim_date`, `fact_prices`), agrégats horaires/journaliers (`agg_hourly`, `agg_daily`) et marts (`mart_volatility`, `mart_correlation`, `mart_sentiment`, `mart_anomalies`, `mart_anomaly_events`). Les seuils d'observation (`min_obs_vol_24h = 48`, `min_obs_vol_7d = 336`, `min_obs_corr = 84`) préservent la sémantique `NULL`.
- **ML (`ml.anomaly_scores`)** ([`ml/`](ml/run.py)) : calcule `zscore_v2` et `iforest_v2` en écriture incrémentale idempotente (`INSERT ... WHERE NOT EXISTS`) sur `(coin_id, last_updated, model_name)`, sans dépendance à `dbt build`.
- **Dashboard Streamlit** ([`app/`](app/streamlit_app.py)) : 4 pages Plotly + accueil macro en lecture seule applicative (`read_only=True`, `SELECT` paramétrés, bandeau de fraîcheur Bronze/Gold/ML sur chaque page, sans repli silencieux vers `dev.duckdb`).

---

## Compétences démontrées

| Compétence | Preuve vérifiable dans le dépôt |
|---|---|
| **Ingestion idempotente avec retries** | Retries HTTP `tenacity` et parsing strict dans [`ingestion/extract.py`](ingestion/extract.py) ; insertion DuckDB avec déduplication de lot et `INSERT ... RETURNING` dans [`ingestion/load.py`](ingestion/load.py) et tests [`tests/test_extract.py`](tests/test_extract.py), [`tests/test_load.py`](tests/test_load.py). |
| **Modélisation dimensionnelle** | Architecture Silver/Gold : clés surrogate MD5 dans [`dim_coin.sql`](dbt_project/models/gold/dim_coin.sql) et [`fact_prices.sql`](dbt_project/models/gold/fact_prices.sql), calendrier ISO [`dim_date.sql`](dbt_project/models/gold/dim_date.sql), agrégats `agg_hourly`/`agg_daily` et marts analytiques [`mart_anomaly_events.sql`](dbt_project/models/gold/mart_anomaly_events.sql). |
| **Tests de qualité dbt & `source freshness`** | 81 `data_tests` déclaratifs dans [`models/silver/schema.yml`](dbt_project/models/silver/schema.yml) et [`models/gold/schema.yml`](dbt_project/models/gold/schema.yml), 5 tests SQL singuliers ([`assert_gap_returns_null.sql`](dbt_project/tests/assert_gap_returns_null.sql), [`assert_no_nan_or_inf_in_marts.sql`](dbt_project/tests/assert_no_nan_or_inf_in_marts.sql), [`assert_agg_daily_count_equals_fact_prices.sql`](dbt_project/tests/assert_agg_daily_count_equals_fact_prices.sql)) et seuils de fraîcheur dans [`sources.yml`](dbt_project/models/sources.yml). |
| **CI/CD et orchestration** | Pipeline CI isolé sans secret ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), workflows prod sérialisés par concurrence partagée `motherduck-prod` ([`ingest.yml`](.github/workflows/ingest.yml), [`dbt_prod.yml`](.github/workflows/dbt_prod.yml), [`ml_scoring.yml`](.github/workflows/ml_scoring.yml)) et sonde de cadence [`scripts/check_freshness.py`](scripts/check_freshness.py). |
| **Détection d'anomalies & évaluation honnête** | Modèles causaux [`ml/anomaly_zscore.py`](ml/anomaly_zscore.py) (`zscore_v2`) et [`ml/anomaly_iforest.py`](ml/anomaly_iforest.py) (`iforest_v2`), script d'évaluation reproductible [`ml/evaluate.py`](ml/evaluate.py) explicitant les limites sur données synthétiques, tests dans [`tests/test_ml.py`](tests/test_ml.py). |
| **Dashboard BI sécurisé** | Connexion `read_only=True` et requêtes SQL paramétrées sans `SELECT *` dans [`app/db.py`](app/db.py), bandeau de fraîcheur partagé dans [`app/components.py`](app/components.py), garde-fou pytest interdisant tout DDL/DML dans `app/` et absence de repli silencieux dans [`tests/test_dashboard.py`](tests/test_dashboard.py). |
| **Gestion des secrets** | Profil dbt CI sans secret ([`dbt_project/profiles.ci.yml`](dbt_project/profiles.ci.yml)), nettoyage des retours ligne/guillemets (`sed` dans [`dbt_prod.yml`](.github/workflows/dbt_prod.yml) et [`scripts/dbt_run.py`](scripts/dbt_run.py)), exclusion stricte dans [`.gitignore`](.gitignore) et tests unitaires dédiés dans [`tests/test_dbt_gold.py`](tests/test_dbt_gold.py). |
| **Documentation technique** | Spécification d'architecture et choix datés dans [`PROJECT_SPEC.md`](PROJECT_SPEC.md), catalogue dbt générable localement (`dbt docs generate`), documentation de chaque colonne et modèle dans [`schema.yml`](dbt_project/models/gold/schema.yml). |

---

## Décisions de conception et compromis

1. **Grain de `fact_prices` & clé d'idempotence `(coin_id, last_updated)`** ([`fact_prices.sql`](dbt_project/models/gold/fact_prices.sql), [`stg_markets.sql`](dbt_project/models/silver/stg_markets.sql))
   - **Décision** : 1 ligne = 1 coin × 1 relevé CoinGecko (`price_sk` = MD5). En Silver, `ROW_NUMBER() OVER (PARTITION BY coin_id, last_updated ORDER BY ingested_at DESC)` conserve le dernier relevé ingéré ; en ML, `INSERT ... WHERE NOT EXISTS` garantit l'idempotence sur `(coin_id, last_updated, model_name)`.
   - **Compromis** : deux appels API espacés de 15 min peuvent renvoyer le même `last_updated` si CoinGecko n'a pas rafraîchi sa cote. Dédoublonner sur `last_updated` évite de comptabiliser deux fois le même point de marché, au prix d'une perte de la trace des appels intermédiaires côté Gold (trace conservée en Bronze).

2. **`view` vs `table` entre Silver, Gold et ML** ([`dbt_project.yml`](dbt_project/dbt_project.yml), [`mart_anomalies.sql`](dbt_project/models/gold/mart_anomalies.sql))
   - **Décision** : `stg_markets` et `stg_fear_greed` en `view`, `fact_prices` / agrégats / marts analytiques en `table` (rebuild complet), et `mart_anomalies` en `view` sur `ml.anomaly_scores`.
   - **Compromis** : `fact_prices` n'est pas en `incremental` car le rendement utilise `LAG()` sur `last_updated` (en incrémental pur, le premier point du lot perdrait son prédécesseur). À `159 669` lignes en Gold, le rebuild complet reste rapide tout en protégeant la justesse des rendements ; `mart_anomalies` reste en `view` pour qu'aucun `dbt build` ne réinitialise `ml.anomaly_scores`.

3. **Rendement close-to-close et gestion explicite des trous temporels** ([`fact_prices.sql`](dbt_project/models/gold/fact_prices.sql), [`assert_gap_returns_null.sql`](dbt_project/tests/assert_gap_returns_null.sql))
   - **Décision** : si `gap_minutes > max_gap_minutes` (`45` min), `return_pct` vaut strictement `NULL`.
   - **Compromis** : un `0` fausserait à la baisse la volatilité et les corrélations ; `NULL` réduit le nombre d'observations disponibles (`n_obs`) mais garantit que chaque rendement mesuré correspond bien à un pas de ~15 minutes.

4. **`zscore_v2` robuste (MAD) vs `iforest_v2` — évaluation sur anomalies synthétiques** ([`ml/evaluate.py`](ml/evaluate.py))
   - Sortie réelle mesurée via `python -m ml.evaluate` (`seed=42`, 10 jours à 15 min, 7 j d'entraînement, 3 j d'évaluation, 11 anomalies injectées — résultats propres à la version **`v2`**) :

| Modèle (`v2`) | Amplitude choc | Injectées | TP | FP | Précision | Rappel | F1-Score |
|---|---|---|---|---|---|---|---|
| `zscore_v2 (threshold=4.0)` | $\times 2$ | 11 | 2 | 1 | 66.7 % | 18.2 % | 28.6 % |
| `iforest_v2 (contam=0.015)` | $\times 2$ | 11 | 2 | 12 | 14.3 % | 18.2 % | 16.0 % |
| `zscore_v2 (threshold=4.0)` | $\times 3$ | 11 | 6 | 3 | 66.7 % | 54.5 % | 60.0 % |
| `iforest_v2 (contam=0.015)` | $\times 3$ | 11 | 3 | 15 | 16.7 % | 27.3 % | 20.7 % |
| `zscore_v2 (threshold=4.0)` | $\times 5$ | 11 | 10 | 4 | 71.4 % | 90.9 % | 80.0 % |
| `iforest_v2 (contam=0.015)` | $\times 5$ | 11 | 7 | 23 | 23.3 % | 63.6 % | 34.1 % |

   - **Analyse** : sur ces chocs synthétiques ponctuels, `zscore_v2` obtient un meilleur F1 (`80.0 %` vs `34.1 %` à $\times 5$) car les injections perturbent une variable marginale (`return_pct` ou `total_volume`), tandis qu'Isolation Forest consomme son budget fixe de contamination (`1.5 %`) dans un espace 3D (`return_pct`, `spread_1h_pct`, `vol_log_ratio`) et génère plus de faux positifs. **Attention** : ces métriques mesurent uniquement le comportement sur des chocs gaussiens/multiplicatifs injectés artificiellement, et ne représentent pas une performance sur les marchés réels.

5. **Plancher stablecoins & exclusion systémique** ([`ml/anomaly_zscore.py`](ml/anomaly_zscore.py), [`dbt_project/seeds/stablecoins.csv`](dbt_project/seeds/stablecoins.csv), [`mart_anomaly_events.sql`](dbt_project/models/gold/mart_anomaly_events.sql))
   - **Décision** : plancher d'échelle $\sigma_{\text{floor}} = 0.20\%$ dans `zscore_v2` + table de référence `reference.stablecoins` (12 stablecoins et tokens à rendement stable) chargée en prod avant `dbt build` pour les exclure du calcul des chocs systémiques (`>= 30 %` des coins non stables scorés avec au moins `20` coins, regroupés par `time_bucket` de 15 min).

6. **`NaN` / infinis vers `NULL`** ([`mart_correlation.sql`](dbt_project/models/gold/mart_correlation.sql), [`mart_volatility.sql`](dbt_project/models/gold/mart_volatility.sql))
   - **Décision** : conversion systématique `CASE WHEN isnan(x) OR isinf(x) THEN NULL`, bornage `GREATEST(-1.0, LEAST(1.0, x))` sur la corrélation, et libellé explicite côté dashboard (*"non défini (série constante / stablecoin)"* ou *"pas assez de données (X / Y obs requises)"*).

---

## Journal d'incidents

1. **Cron GitHub Actions irrégulier**
   - *Symptôme* : seulement 3 à 6 ingestions par jour au lieu des 96 attendues (trous de 4 à 8 heures entre relevés).
   - *Cause* : files d'attente et sauts de déclenchement sur l'ordonnanceur `schedule: */15 * * * *` des runners partagés GitHub.
   - *Détection* : échec `ERROR STALE` (> 90 min) de `dbt source freshness --target prod`.
   - *Correction* : déclenchement externe toutes les 15 min via `cron-job.org` appelant `workflow_dispatch`, cron GitHub conservé en secours, et ajout de [`scripts/check_freshness.py`](scripts/check_freshness.py).

2. **Secret `MOTHERDUCK_TOKEN` contenant `\n` ou guillemets**
   - *Symptôme* : échecs de connexion MotherDuck en CI/prod alors que le token était valide.
   - *Cause* : saut de ligne (`\n` / `\r\n`) ou guillemets englobants injectés lors du copier-coller du secret.
   - *Détection* : erreurs d'authentification DuckDB/MotherDuck sur les workflows prod et validation locale `.env`.
   - *Correction* : nettoyage systématique via `sed` dans [`dbt_prod.yml`](.github/workflows/dbt_prod.yml) et [`ml_scoring.yml`](.github/workflows/ml_scoring.yml), `.strip().strip("'\"")` dans [`scripts/dbt_run.py`](scripts/dbt_run.py), [`ml/run.py`](ml/run.py) et [`app/db.py`](app/db.py), couvert par tests unitaires dans [`tests/test_dbt_gold.py`](tests/test_dbt_gold.py).

3. **YAML invalide & config dbt dépréciée dans `schema.yml`**
   - *Symptôme* : avertissement dbt sur `tests:` et fragilité YAML autour des apostrophes dans les descriptions françaises de `mart_anomaly_events`.
   - *Cause* : ancienne syntaxe dbt `tests:` au lieu de `data_tests:` et descriptions encadrées par guillemets simples contenant des apostrophes.
   - *Détection* : logs de `dbt build` et revue du schéma Gold.
   - *Correction* : passage à `data_tests:` et guillemets doubles dans [`dbt_project/models/gold/schema.yml`](dbt_project/models/gold/schema.yml), validé par `dbt parse` sans avertissement.

4. **`NaN` de corrélation en production (`mart_correlation`)**
   - *Symptôme* : échec du test `dbt_utils.accepted_range [-1, 1]` sur 4 lignes (`hashnote-usyc`, `ondo-us-dollar-yield`, dates `2026-11-14` et `2026-11-15`, `n_obs` = `95` et `106`).
   - *Cause* : rendements constants sur des stablecoins à rendement générant un écart-type nul (`CORR = 0/0 = NaN`).
   - *Détection* : échec bloquant du run [`dbt_prod.yml`](.github/workflows/dbt_prod.yml).
   - *Correction* : conversion `isnan`/`isinf` → `NULL` et bornage `[-1, 1]` dans [`mart_correlation.sql`](dbt_project/models/gold/mart_correlation.sql) et [`mart_volatility.sql`](dbt_project/models/gold/mart_volatility.sql), plus test singulier [`assert_no_nan_or_inf_in_marts.sql`](dbt_project/tests/assert_no_nan_or_inf_in_marts.sql) et tests unitaires dans [`tests/test_dbt_gold.py`](tests/test_dbt_gold.py).

5. **Sur-alertes `zscore_v1` sur volume cumulé et stablecoins**
   - *Symptôme* : plus de 66 % des alertes `v1` provenaient du volume cumulé 24 h et Tether déclenchait 22 % d'alertes pour un bruit de 0.015 % ($\sigma \approx 0.004\%$).
   - *Cause* : autocorrélation intrinsèque du volume glissant 24 h CoinGecko ($\rho_1 \approx 0.95$) et division par une micro-variance sur stablecoins.
   - *Détection* : audit des taux d'alertes par coin et par feature lors de la revue Phase 5.
   - *Correction* : remplacement par `zscore_v2` (Médiane/MAD, $\sigma_{\text{floor}} = 0.20\%$ ramenant Tether/DAI à 0.0 % en régime nominal, variation de volume par log-ratio $\Delta \ln V$, seuil $|z| > 4.0$) et `iforest_v2` sur features locales stationnaires.

6. **Token réel commité par erreur dans `.env.example` et historique réécrit**
   - *Symptôme* : présence d'un vrai `MOTHERDUCK_TOKEN` (`eyJ...`) dans un fichier suivi par Git avant l'ouverture publique du dépôt.
   - *Cause* : copie d'un jeton actif dans le fichier modèle `.env.example` au lieu d'un placeholder.
   - *Détection* : audit `git log -p` des motifs `eyJ` / `github_pat` / `ghp_` / `motherduck_token=`.
   - *Correction* : révocation du jeton dans MotherDuck, remplacement par un placeholder dans [`.env.example`](.env.example), et réécriture complète de l'historique Git en un commit unique propre (`a922445615b9`), vérifié sans fuite par audit `git log -p --all`.

---

## Limites connues & Pistes d'amélioration

### Limites connues
1. **Absence de vérité terrain en production (ML)** : aucun label externe ne valide les anomalies sur les marchés réels ; le rappel réel n'est pas mesurable et les scores de [`ml/evaluate.py`](ml/evaluate.py) portent uniquement sur des chocs synthétiques.
2. **Calibrage `zscore_v2` / `iforest_v2` non indépendant** : les hyperparamètres ont été calés sur les journées des 12 et 13 novembre 2026 ; les taux d'alertes fluctuent selon les régimes de volatilité et les queues épaisses des rendements crypto.
3. **Événement systémique du 15/11 conclu par inférence sur nos seules données** : `mart_anomaly_events` relève sur le `2026-11-15` un pic de `22/42` coins en alerte (`52.4 %`) pour `zscore_v2` et `23/42` à `29/43` (`54.8 %`–`67.4 %`) pour `iforest_v2`, qualification uniquement interne au panier suivi sans croisement avec des sources d'actualités ni de carnets d'ordres.
4. **Plan gratuit MotherDuck sans lecture seule côté serveur** : faute de tokens *Read Scaling* serveur, la lecture seule du dashboard repose sur l'implémentation applicative (`read_only=True`, `SELECT` paramétrés, garde-fou pytest anti-DDL/DML dans [`tests/test_dashboard.py`](tests/test_dashboard.py)) avec un token dédié.
5. **Ordonnancement GitHub Actions *best effort*** : `dbt_prod.yml` et `ml_scoring.yml` reposent sur les files d'attente partagées GitHub et les workflows `schedule` sont mis en pause après 60 jours sans commit.

### Pistes d'amélioration
- Remplacer le token applicatif par un **MotherDuck Share** ou un token *Read Scaling* dès passage sur offre compatible.
- Ajouter une alerte webhook (Discord/Telegram) post-ML sur les chocs systémiques confirmés dans `gold.mart_anomaly_events`.
- Ajouter des tests UI automatisés (`playwright` ou `streamlit.testing.v1.AppTest`) sur les 4 pages de `app/` en CI.
- Enrichir l'ingestion avec une seconde source de marché (ex. flux Binance/Kraken) pour croiser les anomalies de prix et exclure les biais mono-API.

---

## Lancer le projet

### En local en 5 commandes (aucun token requis)

```bash
# 1. Créer l'environnement virtuel et installer les dépendances
python -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. Copier les fichiers de configuration locaux (sans token MotherDuck)
cp .env.example .env && cp dbt_project/profiles.ci.yml dbt_project/profiles.yml

# 3. Initialiser la table ML locale et installer les packages dbt
.venv/bin/python ml/init_tables.py && .venv/bin/python scripts/dbt_run.py deps

# 4. Charger les seeds de test et exécuter dbt build (Silver + Gold + 81 tests)
.venv/bin/python scripts/dbt_run.py seed --target local && .venv/bin/python scripts/dbt_run.py build --target local

# 5. Lancer le dashboard Streamlit en mode local explicite (bandeau rouge DONNÉES DE TEST)
APP_MODE=local .venv/bin/streamlit run app/streamlit_app.py
```

<details>
<summary>Équivalent Windows PowerShell</summary>

```powershell
python -m venv .venv; .venv\Scripts\pip.exe install -r requirements.txt
Copy-Item .env.example .env; Copy-Item dbt_project\profiles.ci.yml dbt_project\profiles.yml
.venv\Scripts\python.exe ml/init_tables.py; .venv\Scripts\python.exe scripts/dbt_run.py deps
.venv\Scripts\python.exe scripts/dbt_run.py seed --target local; .venv\Scripts\python.exe scripts/dbt_run.py build --target local
$env:APP_MODE = "local"; .venv\Scripts\streamlit.exe run app/streamlit_app.py
```

</details>

### Tests qualité & validation

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest -v --tb=short
python -m ml.evaluate
```

### Documentation dbt (`dbt docs`) & Capture du lineage

```bash
python scripts/dbt_run.py docs generate --target local
cd dbt_project && dbt docs serve --profiles-dir . --port 8080
```
Dans `http://localhost:8080`, cliquer sur **View Lineage Graph** en bas à droite, filtrer par `+mart_anomaly_events` ou `source:bronze+` pour isoler la chaîne Bronze → Silver → Gold, puis passer en plein écran avant capture.

### Docker Compose (dashboard local uniquement)

Une fois `data/duckdb/dev.duckdb` généré par les étapes 3-4, [`docker-compose.yml`](docker-compose.yml) démarre le conteneur du dashboard (`APP_MODE=local`, `./data` monté en `:ro`) :

```bash
docker compose up --build
```

---

## À propos de moi / Travaillons ensemble

Je suis **[Nom]**, **AI Engineer** — ce dépôt illustre ma pratique sur la couche données et analytique qui soutient les systèmes d'IA : ingestion fiable, modélisation dbt testée, observabilité et mise à disposition BI sécurisée.

- **GitHub** : `[GitHub]`
- **LinkedIn** : `[LinkedIn]`
- **E-mail** : `[e-mail]`

**Ce que je peux réaliser pour votre équipe :**
- Pipelines d'ingestion API/fichiers idempotents avec gestion des reprises et stockage analytique (DuckDB, MotherDuck).
- Modélisation et structuration dbt (Bronze / Silver / Gold) avec tests de contrat de données et contrôle de fraîcheur.
- Dashboards décisionnels (Streamlit, Plotly) connectés à vos entrepôts de données avec gestion stricte des accès et des cas manquants.
- Détection d'anomalies sur séries temporelles et évaluation méthodique des modèles avant mise en production.
- Audit qualité de données, détection d'anomalies silencieuses (`NaN`, `0` factices, ruptures de grain) et fiabilisation CI/CD.

---

## Licence

Distribué sous licence [MIT](LICENSE).
