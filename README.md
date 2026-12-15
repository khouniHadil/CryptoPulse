# CryptoPulse

[![CI – Lint & Tests](https://github.com/khouniHadil/CryptoPulse/actions/workflows/ci.yml/badge.svg)](https://github.com/khouniHadil/CryptoPulse/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> Pipeline Data & Analytics Engineer de bout en bout (architecture Medallion **Bronze → Silver → Gold** + détection d'anomalies ML + dashboard Streamlit) sur le marché des cryptomonnaies.

---

## Problématique métier

> **"Quelles cryptos ont un comportement anormal en ce moment, et le sentiment du marché (peur/avidité) l'explique-t-il ?"**

---

## Dashboard & Captures

- **Dashboard en ligne (placeholder)** : `https://<votre-app>.streamlit.app` *(à remplacer après déploiement sur Streamlit Community Cloud)*
- **Captures d'écran prévues** :
  - `docs/screenshots/home.png` — Accueil, bandeau de fraîcheur et insights factuels
  - `docs/screenshots/volatility.png` — Volatilité 24 h / 7 j et corrélations Bitcoin
  - `docs/screenshots/anomalies.png` — Alertes ML et regroupement des chocs systémiques

---

## Architecture globale

```mermaid
flowchart LR
    CG["CoinGecko API (/coins/markets - Top 50, 15 min)"] --> ING["GitHub Actions: ingest.yml"]
    FG["Alternative.me API (Fear & Greed, 1x/jour)"] --> ING
    CJ["cron-job.org (workflow_dispatch 15 min)"] --> ING
    ING -->|"Append-only (DuckDB / MotherDuck)"| BRZ["Bronze: raw_markets, raw_fear_greed"]
    BRZ -->|"dbt views (dedup, cast UTC)"| SLV["Silver: stg_markets, stg_fear_greed"]
    SLV -->|"dbt_prod.yml (tables + tests)"| GLD["Gold: dim_coin, dim_date, fact_prices, agg_hourly, agg_daily, mart_volatility, mart_correlation, mart_sentiment, mart_anomaly_events"]
    GLD -->|"ml_scoring.yml (zscore_v2 & iforest_v2)"| ML["ML: ml.anomaly_scores"]
    ML -->|"Vue Gold sans DDL"| GLD_ANOM["Gold: mart_anomalies"]
    GLD -->|"Lecture seule applicative"| APP["Dashboard Streamlit (4 pages + Plotly)"]
    GLD_ANOM --> APP
    BRZ -->|"Fraicheur uniquement"| APP
```

---

## Stack technique

| Couche | Outils & versions épinglées |
|---|---|
| Langage | Python `3.11` (`requests==2.32.3`, `tenacity==8.5.0`, `pandas==2.2.3`, `pyarrow==17.0.0`) |
| Stockage analytique | DuckDB `1.5.6` (local `dev.duckdb`) & MotherDuck (prod `md:cryptopulse`) |
| Transformation & Qualité | `dbt-core==1.8.7`, `dbt-duckdb==1.8.3`, `dbt_utils` (12 modèles, 81 data tests, 3 seeds, 3 sources) |
| Détection d'anomalies (ML) | `scikit-learn==1.5.2`, `numpy==1.26.4` (`zscore_v2` robuste MAD + `iforest_v2`) |
| Visualisation | `streamlit==1.39.0`, `plotly==5.24.1` |
| CI/CD & Orchestration | GitHub Actions (`ci.yml`, `ingest.yml`, `dbt_prod.yml`, `ml_scoring.yml`) + `cron-job.org` |
| Qualité & Tests | `ruff==0.7.1`, `pytest==8.3.3` (75 tests), Docker Compose (dashboard local) |

---

## Structure du dépôt

```text
CryptoPulse/
├── .github/workflows/          # ci.yml, ingest.yml, dbt_prod.yml, ml_scoring.yml
├── app/                        # Dashboard Streamlit (lecture seule, app/requirements.txt)
│   ├── pages/                  # 1_Market_Overview, 2_Volatility, 3_Sentiment, 4_Anomalies
│   ├── components.py           # Fonctions pures + bandeau de fraîcheur partagé
│   ├── db.py                   # Connexion read_only + requêtes SQL paramétrées
│   └── streamlit_app.py        # Page d'accueil + insights factuels
├── dbt_project/                # Projet dbt (Silver, Gold, seeds, macros, tests singuliers)
│   ├── models/silver/          # stg_markets.sql, stg_fear_greed.sql
│   ├── models/gold/            # dims, fact_prices, aggs, marts (dont mart_anomaly_events)
│   ├── seeds/                  # raw_markets.csv, raw_fear_greed.csv (local), stablecoins.csv (ref)
│   ├── tests/                  # Tests singuliers (trous temporels, NaN/inf, réconciliation)
│   └── profiles.ci.yml         # Profil sans secret (local DuckDB + env_var prod)
├── docker/                     # Image Docker du dashboard local
├── ingestion/                  # Extraction CoinGecko & Alternative.me + écriture Bronze DuckDB
├── ml/                         # init_tables.py, anomaly_zscore.py, anomaly_iforest.py, evaluate.py, run.py
├── scripts/                    # dbt_run.py, check_freshness.py, gen_gold_test_seed.py, etc.
├── tests/                      # 75 tests pytest (extract, load, dbt_gold, ml, dashboard, smoke)
├── docker-compose.yml          # Lancement local du dashboard Streamlit (APP_MODE=local)
├── LICENSE                     # Licence MIT
├── Makefile                    # Raccourcis cross-platform
├── PROJECT_SPEC.md             # Spécification d'architecture et décisions détaillées
└── pyproject.toml              # Configuration pytest & ruff
```

---

## Lancement en local (5 commandes)

Aucun secret MotherDuck n'est nécessaire pour tester le pipeline complet et le dashboard en local sur les fixtures synthétiques (`test_seeds`) :

```bash
# 1. Créer l'environnement virtuel et installer les dépendances
python -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. Initialiser les fichiers de configuration locaux (sans token)
cp .env.example .env && cp dbt_project/profiles.ci.yml dbt_project/profiles.yml

# 3. Initialiser la table ML locale et installer les packages dbt
.venv/bin/python ml/init_tables.py && .venv/bin/python scripts/dbt_run.py deps

# 4. Charger les seeds de test et exécuter dbt build (Silver + Gold + tests)
.venv/bin/python scripts/dbt_run.py seed --target local && .venv/bin/python scripts/dbt_run.py build --target local

# 5. Lancer le dashboard Streamlit en mode local explicite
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

### Option Docker Compose (dashboard local uniquement)

Une fois `data/duckdb/dev.duckdb` généré par les étapes 3-4, le dashboard peut être démarré isolément avec Docker Compose (volume `./data` monté en lecture seule, `APP_MODE=local`) :

```bash
docker compose up --build
```

Puis ouvrir [http://localhost:8501](http://localhost:8501).

---

## Documentation dbt (`dbt docs`) & Capture du lineage

Le catalogue complet (12 modèles, 81 tests, 3 seeds, 3 sources) se génère en local sans accès prod :

```bash
# Générer les artefacts manifest.json et catalog.json dans dbt_project/target/
python scripts/dbt_run.py docs generate --target local

# Lancer le serveur de documentation locale
cd dbt_project && dbt docs serve --profiles-dir . --port 8080
```

**Pour capturer le graphe de lineage :**
1. Ouvrir `http://localhost:8080` dans le navigateur.
2. Cliquer sur l'icône bleue **View Lineage Graph** en bas à droite.
3. Filtrer par exemple avec `+mart_anomaly_events` ou `source:bronze+` dans le champ **Select** pour afficher toute la chaîne Bronze → Silver → Gold → Marts.
4. Cliquer sur le bouton plein écran en haut à droite du graphe puis effectuer une capture d'écran.

---

## Choix de conception

1. **Architecture Medallion & clé de déduplication `(coin_id, last_updated)`**
   - **Bronze** est *append-only* (`ingested_at`, `source_url`) : aucun écrasement, rejouabilité garantie.
   - **Silver** déduplique sur `(coin_id, last_updated)` en conservant l'`ingested_at` le plus récent, car deux appels API espacés de 15 min peuvent renvoyer le même `last_updated` CoinGecko.
2. **Matérialisation Silver en `view`, Gold en `table` (et `mart_anomalies` en `view`)**
   - Silver reste en `view` (~4 800 lignes/jour max à 50 coins × 96 runs/j).
   - `fact_prices` est matérialisé en `table` (rebuild complet) pour fiabiliser `LAG()` sur le rendement close-to-close (qui passe à `NULL` si le trou temporel dépasse `max_gap_minutes = 45`).
   - `mart_anomalies` reste en `view` au-dessus de `ml.anomaly_scores` pour que `dbt build` ne détruise jamais les scores ML déjà calculés.
3. **Convention UTC explicite et politique `NULL` stricte**
   - Conversion explicite des `TIMESTAMPTZ` Bronze en `TIMESTAMP` naïfs UTC en Silver.
   - Aucun remplacement silencieux de `NULL` par `0` : seuils dbt explicites `min_obs_vol_24h = 48`, `min_obs_vol_7d = 336`, `min_obs_corr = 84`. En dessous (ou sur série constante), la métrique reste `NULL` et le dashboard affiche le motif réel.
4. **Séparation stricte des seeds de référence et de test**
   - `test_seeds` (`raw_markets`, `raw_fear_greed`) activé uniquement si `target.name == 'local'`.
   - `reference.stablecoins` (12 stablecoins et tokens à rendement stable) versionné et chargé en prod avant `dbt build` pour exclure les stablecoins du calcul de choc systémique (`mart_anomaly_events`).
5. **Regroupement des chocs systémiques (`mart_anomaly_events`)**
   - Les horodatages d'un même batch variant de quelques secondes, le modèle regroupe par créneau de 15 min (`time_bucket`), compte uniquement les cryptos non stables au score non `NULL`, et classe `is_systemic = TRUE` si le ratio atteint $\ge 30\%$ avec au moins 20 coins scorés (`NULL` en dessous de 20).
6. **Détection d'anomalies ML (`zscore_v2` & `iforest_v2`)**
   - `zscore_v2` : fenêtre causale $[t - 24\text{h}, t)$ excluant $t$, médiane + MAD normalisée ($1.4826 \times \text{MAD}$), plancher $\sigma_{\text{floor}} = 0.20\%$, log-ratio de volume, seuil $|z| > 4.0$.
   - `iforest_v2` : réentraînement quotidien par coin sur les 7 jours précédents sans fuite temporelle, features locales stationnaires (`return_pct`, `spread_1h_pct`, `vol_log_ratio`), contamination $0.015$.
   - Écriture idempotente par `INSERT ... WHERE NOT EXISTS` sur `(coin_id, last_updated, model_name)`.

### Benchmark comparatif ML (jeu synthétique `seed=42`, 10 jours à 15 min)

Mesuré via `python -m ml.evaluate` (7 jours d'entraînement, 3 jours d'évaluation, 11 anomalies injectées) :

| Modèle | Amplitude | Précision | Rappel | F1-Score |
|---|---|---|---|---|
| `zscore_v2 (threshold=4.0)` | $\times 2$ | 66.7 % | 18.2 % | 28.6 % |
| `iforest_v2 (contam=0.015)` | $\times 2$ | 14.3 % | 18.2 % | 16.0 % |
| `zscore_v2 (threshold=4.0)` | $\times 3$ | 66.7 % | 54.5 % | 60.0 % |
| `iforest_v2 (contam=0.015)` | $\times 3$ | 16.7 % | 27.3 % | 20.7 % |
| `zscore_v2 (threshold=4.0)` | $\times 5$ | 71.4 % | 90.9 % | 80.0 % |
| `iforest_v2 (contam=0.015)` | $\times 5$ | 23.3 % | 63.6 % | 34.1 % |

Sur anomalies synthétiques ponctuelles, `zscore_v2` surpasse `iforest_v2` car les chocs injectés affectent directement une variable marginale (`return_pct` ou `total_volume`), exactement ce que mesure un z-score univarié robuste, tandis qu'Isolation Forest répartit son budget de contamination fixe (1.5 %) dans un espace multivarié et génère davantage de faux positifs (12 à 23 FP contre 1 à 4 FP).

---

## Journal d'incidents

| Incident | Symptôme & Impact | Cause racine | Remédiation & prévention |
|---|---|---|---|
| **Cron GitHub Actions irrégulier** | Seuls 3 à 6 relevés/jour au lieu de 96 attendus (trous de 4 à 8 h) ; `dbt source freshness` en `ERROR STALE` (> 90 min). | Le déclencheur `schedule: */15 * * * *` sur runners partagés GitHub subit de fortes files d'attente et des sauts de déclenchement. | Ordonnancement externe toutes les 15 min via `cron-job.org` appelant `workflow_dispatch`, cron GitHub gardé en fallback, et monitoring via [`scripts/check_freshness.py`](scripts/check_freshness.py). |
| **Secret `MOTHERDUCK_TOKEN` avec `\n` ou guillemets** | Échecs d'authentification MotherDuck en CI/prod malgré un token valide. | Copier-coller de secrets injectant un retour ligne (`\n`/`\r\n`) ou des guillemets englobants. | Nettoyage systématique (`sed` dans `dbt_prod.yml` et `ml_scoring.yml`, `.strip().strip("'\"")` dans `scripts/dbt_run.py`, `ml/`, `app/db.py`) + tests unitaires dédiés dans `tests/test_dashboard.py` et `tests/test_dbt_gold.py`. |
| **YAML invalide & config dbt dépréciée** | Avertissement dbt sur `tests:` et risque de syntaxe YAML avec apostrophes non échappées dans `schema.yml`. | Ancienne clé dbt `tests:` utilisée sur `mart_anomaly_events` au lieu de `data_tests:` + descriptions françaises avec apostrophes simples. | Migration complète vers `data_tests:`, normalisation des descriptions YAML, et validation par `dbt parse` (0 warning). |
| **`NaN` de corrélation en prod (`mart_correlation`)** | Échec du test `accepted_range [-1, 1]` sur 4 lignes (`hashnote-usyc`, `ondo-us-dollar-yield`, les 2026-11-14 et 15, `n_obs` = 95 et 106). | Des stablecoins à rendement génèrent des rendements constants (écart-type nul) : `CORR(x, btc)` produit `0/0 = NaN`, hors intervalle `[-1, 1]`. | Conversion explicite `isnan(x) OR isinf(x) THEN NULL` + bornage `GREATEST(-1.0, LEAST(1.0, x))` dans `mart_correlation.sql` et `mart_volatility.sql`, ajout du test singulier `assert_no_nan_or_inf_in_marts.sql` et tests série constante / corrélation parfaite. |
| **Sur-alertes `zscore_v1` sur stablecoins & volume** | > 66 % des alertes v1 dues au volume cumulé 24 h ; 22 % d'alertes sur Tether pour un bruit normal de 0.015 % ($\sigma \approx 0.004\%$). | Autocorrélation du volume cumulé CoinGecko ($\rho_1 \approx 0.95$) et division par une micro-variance sur stablecoins. | Passage à `zscore_v2` : Médiane + MAD, plancher $\sigma_{\text{floor}} = 0.20\%$ (0.0 % d'alerte nominale sur Tether/DAI), log-ratio de volume ($\Delta \ln V$), seuil $|z| > 4.0$ (~1.97 %–2.03 % d'alertes sur jours complets 12–13/11). |
| **Repli silencieux vers `dev.duckdb` & `CatalogException` en local** | Risque d'afficher à tort les fixtures 2025 en l'absence de token prod ; bandeau affichant `Données temporairement indisponibles (CatalogException)` en local car `bronze.raw_markets` n'existe pas sous `bronze`. | Repli implicite sans garde-fou et requête de fraîcheur Bronze codée en dur sur `bronze.raw_markets`. | Repli local uniquement si `APP_MODE=local` (bandeau rouge `DONNÉES DE TEST`), lecture de `test_seeds.raw_markets` en mode local, et distinction claire `Table absente` vs `Données anciennes` sans nom d'exception brut. |

---

## Limites connues

1. **Absence de vérité terrain en production (ML)** : aucun label d'anomalie réelle n'existe sur les marchés ; impossible de mesurer le rappel réel. Les scores de `ml.evaluate` portent uniquement sur des chocs synthétiques.
2. **Calibrage non indépendant et non-stationnarité** : les paramètres `zscore_v2` et `iforest_v2` ont été ajustés sur les journées des 12 et 13 novembre 2026 ; les taux d'alertes varient selon les régimes de volatilité et les queues épaisses des rendements crypto.
3. **Plan gratuit MotherDuck sans lecture seule côté serveur** : l'offre gratuite ne fournissant pas de tokens *Read Scaling*, la garantie lecture seule du dashboard est assurée côté application (`read_only=True`, requêtes `SELECT` paramétrées, test pytest bloquant tout DDL/DML dans `app/`) avec un token dédié configuré dans les secrets.
4. **Ordonnancement GitHub Actions *best effort*** : file d'attente sur runners partagés et désactivation automatique des workflows `schedule` après 60 jours sans commit sur le dépôt.

---

## Ce que j'ai appris

- **Concevoir pour l'idempotence réelle** : sur un pipeline distribué avec retries et cron externe, chaque couche doit absorber les doublons et interruptions (`coin_id + last_updated`, `INSERT ... WHERE NOT EXISTS` en ML, concurrence `motherduck-prod` partagée).
- **Traiter `NULL`, `0` et `NaN` comme des contrats métier** : masquer un manque de données par `0` ou laisser passer un `NaN` SQL casse les métriques financières et la confiance utilisateur.
- **Séparer environnement de test et production sans ambiguïté** : `test_seeds` vs `reference.stablecoins`, `APP_MODE=local` explicite avec bandeau d'alerte, et tests automatisés sur les invariants (trous temporels, NaN, DDL interdit dans l'app).
- **Observer le pipeline autant que les données** : un dashboard fiable doit exposer la fraîcheur réelle de chaque couche (`Bronze`, `Gold`, `ML`) plutôt que de masquer les retards d'orchestration.

---

## Déploiement Dashboard (Streamlit Community Cloud)

1. Créer l'application sur Streamlit Community Cloud avec :
   - **Repository** : `khouniHadil/CryptoPulse`
   - **Branch** : `main`
   - **Main file path** : `app/streamlit_app.py`
   - **Python version** : `3.11`
   - **Requirements file** : `app/requirements.txt` (Streamlit Cloud lit `requirements.txt` dans le même dossier que le fichier principal ; `requirements-app.txt` à la racine est conservé pour référence/CI).
2. Configurer `Settings > Secrets` au format TOML avec le token dédié au dashboard :
   ```toml
   MOTHERDUCK_TOKEN = "votre_token_motherduck_dedie"
   ```

---

## Licence

Distribué sous licence [MIT](LICENSE).
