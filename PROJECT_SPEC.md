# CryptoPulse – Project Specification

## Objectif métier

Répondre à : **"Quelles cryptos ont un comportement anormal en ce moment, et le sentiment du marché (peur/avidité) l'explique-t-il ?"**

---

## Sources de données

| Source | Endpoint | Fréquence | Auth |
|---|---|---|---|
| CoinGecko | `/coins/markets` | Toutes les 15 min | Aucune |
| Alternative.me | Fear & Greed Index | 1 fois par jour | Aucune |

- **CoinGecko** : top 50 cryptos par market cap. Données : prix, volume 24h, market cap, variation 24h/7j, last_updated.
- **Alternative.me** : score 0-100 (Extreme Fear → Extreme Greed) + label + timestamp.

---

## Stack technique

- **Python 3.11** : requests, pandas, pyarrow, tenacity, pytest
- **DuckDB** local (`data/duckdb/dev.duckdb`, schémas `bronze` / `test_seeds` / `reference` / `silver` / `gold` / `ml`)
- **MotherDuck** en production (base `md:cryptopulse`, token via `MOTHERDUCK_TOKEN`)
- **dbt-duckdb** pour les couches Silver et Gold
- **GitHub Actions** : 4 workflows (`ingest.yml`, `dbt_prod.yml`, `ml_scoring.yml`, `ci.yml`)
- **Streamlit + Plotly** : dashboard 4 pages + accueil
- **scikit-learn** : détection d'anomalies (`zscore_v2`, `iforest_v2`)
- **Docker Compose** : lancement local du dashboard Streamlit (`APP_MODE=local`)

---

## Architecture Medallion

### Bronze (raw)
- Tables : `raw_markets`, `raw_fear_greed`
- Stratégie : **append-only**, données brutes jamais modifiées
- Colonnes système : `ingested_at` (timestamp UTC), `source_url`
- Idempotence : `INSERT INTO ... ON CONFLICT DO NOTHING` sur la clé primaire (`(coin_id, last_updated)` pour `raw_markets`, `fg_timestamp` pour `raw_fear_greed`)

### Silver (staging)
- Tables : `stg_markets`, `stg_fear_greed`
- Transformations : déduplication, cast des types, gestion des nulls, renommage
- Matérialisation dbt : **view** (légère, toujours fraîche)

### Gold (analytics)
- Dimensions + faits + agrégats + marts
- Matérialisation dbt : **`table`** pour `dim_coin`, `dim_date`, `fact_prices`, `agg_hourly`, `agg_daily`, `mart_volatility`, `mart_correlation`, `mart_sentiment` ; **`view`** pour `mart_anomalies` et `mart_anomaly_events` (lecture directe de `ml.anomaly_scores` sans écrasement lors de `dbt build`). Aucun modèle Gold n'est en `incremental`.

---

## Décisions de conception

### Grains et clés

| Table | Grain | Clé naturelle | Clé surrogate |
|---|---|---|---|
| `raw_markets` | 1 coin × 1 relevé (`last_updated`) | `coin_id + last_updated` (`PRIMARY KEY`) | — |
| `raw_fear_greed` | 1 relevé quotidien | `fg_timestamp` (`PRIMARY KEY`) | — |
| `stg_markets` | 1 coin × 1 relevé (`last_updated`) | `coin_id + last_updated` | — |
| `stg_fear_greed` | 1 jour | `value_date` (dédupliqué sur `fg_timestamp`) | — |
| `dim_coin` | 1 coin | `coin_id` | — *(clé surrogate `coin_sk` supprimée)* |
| `dim_date` | 1 jour | `date_key` | — |
| `fact_prices` | 1 coin × 1 relevé | `coin_id + last_updated` | `price_sk` (hash MD5) |
| `agg_hourly` | 1 coin × 1 heure UTC | `coin_id + hour_utc` | — |
| `agg_daily` | 1 coin × 1 jour UTC | `coin_id + date_key` | — |
| `mart_volatility` | 1 coin × 1 jour UTC | `coin_id + date_key` | — |
| `mart_correlation` | 1 coin (`≠ bitcoin`) × 1 jour UTC | `coin_id + date_key` | — |
| `mart_sentiment` | 1 jour UTC | `value_date` | — |
| `mart_anomalies` | 1 coin × 1 relevé × 1 modèle | `coin_id + last_updated + model_name` | — |
| `mart_anomaly_events` | 1 créneau 15 min × 1 modèle | `bucket_time + model_name` | — |

### Pourquoi `coin_id + last_updated` comme clé de déduplication ?
`last_updated` est le timestamp fourni par CoinGecko pour chaque relevé. Deux appels
successifs à l'API peuvent retourner la même valeur `last_updated` si CoinGecko n'a
pas mis à jour ses données. Utiliser cette paire garantit qu'on ne stocke qu'une
version par mise à jour réelle de la source, et non par appel de notre côté.

### Pourquoi append-only en Bronze ?
La couche Bronze est un **journal immuable** : elle permet de rejouer toute
transformation Silver/Gold à partir des données brutes. Aucune correction ne se fait
à ce niveau ; elle se fait en Silver (via déduplication) ou en Gold (via agrégation).

### Pourquoi DuckDB + MotherDuck ?
DuckDB est un moteur OLAP embarqué (pas de serveur), idéal pour un pipeline de taille
modeste (< 50 coins, relevés toutes les 15 min = ~50 000 lignes/jour max).
MotherDuck est le layer cloud natif de DuckDB : même API, même SQL, zéro friction.
Le switch local → prod ne nécessite qu'un changement de chaîne de connexion.

### Pourquoi dbt pour Silver et Gold ?
dbt apporte : tests déclaratifs (not_null, unique, accepted_values), lineage documenté,
idempotence native (CREATE OR REPLACE), et un workflow Git-friendly (PR = dbt build en CI).
Les modèles SQL sont versionnable et lisibles par n'importe quel analyste.

### Stratégie de détection d'anomalies (Phase 5)

Deux approches complémentaires comparées méthodiquement :

#### 1. Z-Score glissant (`zscore_v1`, baseline)
- **Fenêtre temporelle causale** : fenêtre $[t - 24\text{h}, t)$ excluant strictement le point évalué $t$ (`closed='left'`).
- **Support statistique strict** : `zscore_return`, `zscore_volume` et `is_anomaly` valent strictement `NULL` si le nombre d'observations valides est inférieur à `min_obs` (20 relevés) ; aucun zéro silencieux n'est injecté.
- **Gestion des discontinuités** : les rendements `NULL` (trous temporels $> 45$ min) sont exclus du calcul de la moyenne et de l'écart-type. Seuil d'alerte : $|z| > 3.0$.

#### 2. Isolation Forest (`iforest_v1`, non supervisé)
- **Entraînement par coin** : chaque crypto possédant son propre régime de volatilité et de volume, l'entraînement par coin évite de biaiser les anomalies vers les altcoins au détriment de Bitcoin.
- **Pas de fuite temporelle & Réentraînement quotidien** : le modèle est réentraîné une fois par jour sur la fenêtre des 7 jours précédents $[D - 7\text{j}, D\text{ 00:00:00})$, et appliqué aux relevés du jour $D$. Toutes les données d'entraînement vérifient $t_{\text{train}} < D \le t_{\text{eval}}$. Si l'historique est inférieur à 7 jours ou `min_train_obs` (70 obs), le score vaut `NULL`.
- **Budget de contamination à 2 %** : sur un rythme de 96 relevés/jour, 2 % correspond à $\approx 1.9$ alerte par coin et par jour, évitant la fatigue cognitive d'un analyste face aux faux positifs.
- **Features hybrides macro / micro** :
  - `spread_24h_pct` : amplitude CoinGecko $(high_{24h} - low_{24h}) / P$, glissante et autocorrélée, caractérisant le régime macro de la journée.
  - `spread_1h_pct` : amplitude calculée sur nos propres relevés $(\max(P) - \min(P)) / P \times 100$ sur $[t - 1\text{h}, t]$, captant les micro-chocs immédiats.
  - `return_pct` (rendement close-to-close) et `volume_zscore` (volume normalisé).

#### 3. Idempotence & Gestion des versions
- **Clé naturelle** : `(coin_id, last_updated, model_name)`.
- **Écriture incrémentale** : `INSERT ... WHERE NOT EXISTS`, sans `DELETE` de masse. Un second run ajoute 0 ligne ; l'introduction d'un modèle `v2` insère ses propres lignes sans collision.

#### 4. Proposition d'alerte optionnelle (Discord / Telegram)
- Un job post-run peut être ajouté dans GitHub Actions : extraction des anomalies des 60 dernières minutes depuis `gold.mart_anomalies` et envoi d'un payload JSON webhook formaté vers Discord ou Telegram (nom du coin, prix, z-score return, z-score volume, modèle déclencheur).

### Phase 2 – Décisions Silver (dbt)

#### Matérialisation Silver : view
Les modèles `stg_markets` et `stg_fear_greed` sont des **views**.
Justification : le volume Bronze est ~4 800 lignes/jour (50 coins × 96 runs).
Une view recalcule à la demande en quelques secondes sur MotherDuck et reste
toujours fraîche après chaque ingestion, sans stockage redondant.
**Seuil de migration** : si le volume dépasse ~100 000 lignes/jour ou si le coût
de requête MotherDuck devient perceptible, passer à `incremental` sur `(coin_id, last_updated)`.

#### Convention TIMESTAMP UTC explicite
Bronze stocke `last_updated` en `TIMESTAMPTZ` (UTC interne, affichage local).
Silver le convertit en `TIMESTAMP` naïf via `AT TIME ZONE 'UTC'` (pour `raw_markets`)
et `to_timestamp(fg_timestamp) AT TIME ZONE 'UTC'` (pour `raw_fear_greed`).
Convention documentée : **tout `TIMESTAMP` sans fuseau dans ce projet = UTC**.
Raison : les fonctions de fenêtrage DuckDB (`DATE_TRUNC`, `DATE_DIFF`) opèrent
plus predictivement sur des `TIMESTAMP` naïfs homogènes que sur des `TIMESTAMPTZ`
dont l'interprétation dépend du `TimeZone` de la session.

#### Déduplication Silver sur (coin_id, last_updated)
CoinGecko peut retourner le même `last_updated` sur plusieurs appels successifs
quand ses données n'ont pas encore été rafraîchies côté API.
`ROW_NUMBER() OVER (PARTITION BY coin_id, last_updated ORDER BY ingested_at DESC)`
conserve la ligne la plus récemment ingérée, garantissant 1 ligne par relevé réel.

#### Politique NULL en Silver
Aucune valeur numérique NULL n'est remplacée silencieusement par 0.
- `current_price NULL` = token sans cotation visible (nouveau token, délisting).
  Testé `accepted_range > 0 severity:error` sur les non-NULL uniquement.
- Les autres colonnes numériques : NULL permis, testé `accepted_range ≥ 0`.
- Un 0 serait une donnée invalide (prix de marché ne peut pas être exactement 0).

#### CI dbt build sans token
Les seeds de test (`raw_markets.csv` : `859` lignes ; `raw_fear_greed.csv` : `6` lignes) et le seed de référence `stablecoins.csv` alimentent `data/duckdb/dev.duckdb` en CI (`--target local`, via `profiles.ci.yml`). Aucun secret MotherDuck requis.

---

## Règles de qualité des données

| Règle | Implémentation |
|---|---|
| Prix > 0 | dbt `accepted_range` sur `fact_prices.current_price` |
| Volume ≥ 0 | dbt `accepted_range` sur `fact_prices.total_volume` |
| `coin_id` non null | dbt `not_null` |
| Pas de doublons sur la clé naturelle | dbt `unique` |
| Fraîcheur `raw_markets` : warn 45 min / error 90 min | dbt `source freshness` |
| Fraîcheur `raw_fear_greed` : warn 25 h / error 48 h | dbt `source freshness` |
| Score Fear & Greed ∈ [0, 100] | dbt `accepted_range` |

### Pourquoi ces seuils de fraîcheur ?

Le cron GitHub Actions `*/15 * * * *` **ne garantit pas une exécution à l'heure pile** :
- Sur les runners partagés (ubuntu-latest gratuit), le job peut rester en queue
  **10 à 30 minutes** avant de démarrer, selon la charge globale de la plateforme.
- S'y ajoutent le temps de setup Python (~45 s) et le temps réseau de l'ingestion.

Conséquence : un seuil `error_after: 30 min` générerait des faux positifs réguliers
en CI alors que le pipeline fonctionne correctement.

Choix retenus :
| Source | Fréquence cible | warn_after | error_after | Raisonnement |
|---|---|---|---|---|
| `raw_markets` | 15 min | 45 min | 90 min | 3 × période cible + marge runner |
| `raw_fear_greed` | 24 h (quotidien) | 25 h | 48 h | 1 jour + 1 h de tolérance ; error = 2 jours manqués |

---

## Limites connues

### 1. Cron GitHub Actions — sous-fréquence et retards importants
Le cron `*/15 * * * *` de GitHub Actions ne garantit pas une périodicité stricte sur les runners partagés :
- En pratique sur dépôts publics/gratuits, l'ordonnanceur interne peut ne déclencher que **3 à 6 runs par jour** (intervalles observés de 4 à 8 heures entre relevés consécutifs dans `bronze.raw_markets`), sautant la majorité des déclenchements programmés.
- Même lorsqu'un run est planifié, une mise en file d'attente de 5 à 30 minutes est courante.

**Décision d'architecture :**
- **Déclencheur externe principal** : Utilisation d'un ordonnanceur externe dédié (ex. `cron-job.org`) qui appelle l'API GitHub (`POST /repos/{owner}/{repo}/actions/workflows/ingest.yml/dispatches`) toutes les 15 minutes via `workflow_dispatch`. En production, cette bascule a permis d'observer **4 relevés par heure depuis le 11/11** (moyenne mesurée de `4.07` relevés/heure sur `784` heures dans `bronze.raw_markets`), contre 3 à 6 relevés par jour avec le cron GitHub seul.
- **Cron GitHub Actions gardé en secours** : La directive `schedule: - cron: "*/15 * * * *"` est maintenue dans `ingest.yml` comme solution de secours (fallback) si le service externe rencontre une indisponibilité.
- **Surveillance de fraîcheur** : Les seuils dbt (`warn_after: 45 min`, `error_after: 90 min`) et le script `scripts/check_freshness.py` permettent d'alerter rapidement sur toute rupture de cadence.

### 2. Désactivation automatique après 60 jours sans activité
GitHub désactive les workflows planifiés (`schedule`) si le dépôt n'a reçu
aucun commit ni aucune activité depuis **60 jours**. Pour réactiver : pousser
un commit ou déclencher le workflow manuellement via `workflow_dispatch`.

### 3. Compteur `inserted` faux avant correctif RETURNING (historique)
Avant le correctif du 2026-10-30, `write_markets` et `write_fear_greed` mesuraient
les insertions via un delta `COUNT(*) avant / après` l'INSERT. Cette méthode
produisait des résultats faux sur MotherDuck (hypothèse : isolation transactionnelle
entre les deux COUNT et l'executemany). Le compteur affichait `inserted=50` même
quand les données étaient déjà présentes.
Correctif : remplacement par `INSERT … RETURNING` avec `len(fetchall())`, qui
retourne uniquement les lignes effectivement insérées. Validé en local et sur
MotherDuck (lot nouveau → N ; lot déjà présent → 0).

### 4. Orchestration dbt en production & Coûts GitHub Actions

#### Ordonnancement et concurrence
- **Déclenchement externe horaire** : `dbt_prod.yml` est déclenché toutes les heures via webhook `workflow_dispatch` (ou cron interne de secours `0 * * * *`).
- **Concurrence partagée** : `group: motherduck-prod` (avec `cancel-in-progress: false`) est partagé entre `ingest.yml` et `dbt_prod.yml`. Si une ingestion de 15 min survient pendant qu'un `dbt build` s'exécute, le runner la met en file d'attente sans l'annuler, évitant tout conflit de session ou contention DDL/DML sur MotherDuck.
- **Ordre d'exécution dbt en prod** : `dbt build` s'exécute avant `dbt source freshness`. Cela permet de mettre à jour les tables Silver et Gold avec l'ensemble des données Bronze déjà en base même si un retard temporaire d'ingestion est survenu. Le contrôle de fraîcheur final lève une alerte (échec du job) en cas d'`ERROR STALE` sans pénaliser les données analytics.

#### Coûts GitHub Actions & Statut Public du Dépôt
- **Le dépôt doit impérativement rester public** : GitHub offre les minutes de runners standard **illimitées et gratuites** pour les dépôts publics.
- Sur un dépôt privé, le quota gratuit de 2 000 min/mois de GitHub Free serait largement dépassé :
  - Ingestion (96 runs/j × 30 jours) = **2 880 exécutions/mois** (chaque run étant facturé au minimum 1 minute arrondie sur GitHub Free privé).
  - dbt Transformation (24 runs/j) : facturé à la minute arrondie.

### 5. Modélisation et Calibration ML v2 (Détection d'anomalies)

#### Diagnostic des biais de la v1
- **Pollution par le volume cumulé 24h** : `total_volume` issu de CoinGecko est une métrique de stock cumulée sur 24h, intrinsèquement autocorrélée à pas de 15 min ($\rho_1 \approx 0.95$). Son z-score glissant sur 24h provoquait plus de **66 % de l'ensemble des alertes v1** lors des changements de palier.
- **Piège de micro-variance sur les stablecoins** : Pour Tether ou DAI, l'écart-type des rendements est quasi nul ($\sigma \approx 0.004\%$). Une micro-fluctuation normale de 0.015% générait $|z| > 3.0$ et un taux d'alerte de 22% sans aucun dépeg.
- **Queues épaisses (leptokurtose)** : Les rendements crypto présentent un excès de kurtosis (+2.3 à +2.5), rendant les seuils gaussiens théoriques ($0.27\%$) inadaptés.

#### Correctifs appliqués en v2
- **`zscore_v2` (Échelle robuste & planchers)** :
  - Remplacement de la moyenne et de l'écart-type par la **Médiane et la MAD normalisée** ($1.4826 \times \text{MAD}$).
  - Plancher d'échelle sur le rendement ($\sigma_{\text{floor}} = 0.20\%$) : neutralise le micro-bruit des stablecoins (Taux d'alerte Tether/DAI = 0.0%) tout en détectant avec certitude les dépegs réels ($|r| > 0.8\%$).
  - Remplacement du volume cumulé par la **variation instantanée de volume (log-ratio)** $\Delta \ln(V_t) = \ln(V_t / V_{t-1})$ avec plancher d'échelle 0.10.
  - Seuil absolu $|z| > 4.0$ issu d'un calibrage non indépendant sur les journées complètes des 12 et 13/11/2026, donnant un taux d'alerte mesuré d'environ **1.97% à 2.03%** sur ces deux journées (non représentatif d'autres régimes de marché).
- **`iforest_v2` (Features locales stationnaires)** :
  - Entraînement sur features locales à pas court : `return_pct`, `spread_1h_pct` et `vol_log_ratio`.
  - Exclusion des features macro 24h (`spread_24h_pct` et volume cumulé) qui induisaient des dérives de régime d'un jour sur l'autre et faussaient l'inférence out-of-sample.
  - Contamination ajustée à $0.015$ (1.5%) par calibrage non indépendant sur les journées des 12 et 13/11/2026, produisant un taux d'alerte out-of-sample d'environ **1.98% à 3.0%** sur ces journées (taux sensible aux changements de régime).

#### Benchmark synthétique `v2` mesuré (`python -m ml.evaluate`, `seed=42`)
Les hyperparamètres testés ci-dessous proviennent du calibrage non indépendant sur les 12–13/11/2026 et sont évalués sur anomalies synthétiques uniquement :
- `zscore_v2 (threshold=4.0)` : $\times 2$ (`P=66.7%`, `R=18.2%`, `F1=28.6%`), $\times 3$ (`P=66.7%`, `R=54.5%`, `F1=60.0%`), $\times 5$ (`P=71.4%`, `R=90.9%`, `F1=80.0%`).
- `iforest_v2 (contam=0.015)` : $\times 2$ (`P=14.3%`, `R=18.2%`, `F1=16.0%`), $\times 3$ (`P=16.7%`, `R=27.3%`, `F1=20.7%`), $\times 5$ (`P=23.3%`, `R=63.6%`, `F1=34.1%`).

### 6. Architecture Dashboard Streamlit (Phase 6)

#### Sécurité et lecture seule MotherDuck
Le plan gratuit ne disposant pas de Read Scaling côté serveur, la lecture seule est garantie au niveau applicatif (`read_only=True`, token dédié masqué via secrets, requêtes paramétrées ciblées sans `SELECT *`, et test CI interdisant tout DDL/DML dans `app/`).

#### Repli local contrôlé (anti-silence)
Aucun repli silencieux sur `dev.duckdb`. L'accès aux fixtures locales exige explicitement `APP_MODE=local` et déclenche l'affichage d'un bandeau rouge `DONNÉES DE TEST` pour prévenir toute méprise avec la production.

#### Agrégation dbt des chocs systémiques (`mart_anomaly_events`)
Les alertes sont agrégées au créneau de 15 minutes (`time_bucket`) pour absorber les écarts de secondes entre relevés d'un même batch. Un événement est systémique si $\ge 30\%$ des coins non stables scorés alertent simultanément (avec un minimum de 20 coins, sinon `NULL`).

#### Transparence des valeurs NULL et des insights
Les corrélations ou volatilités non définies explicitent les seuils dbt réels (`min_obs_vol_7d = 336`, `min_obs_corr = 84`) sans jamais afficher de 0 trompeur. Chaque insight cite sa source, sa fenêtre et $N$, et s'efface si la donnée est incomplète.

---

| Phase | Description | Statut |
|---|---|---|
| 0 | Squelette, environnement, Makefile | ✅ |
| 1 | Bronze : extract + load + tests pytest | ✅ |
| 2 | Silver : dbt nettoyage + déduplication | ✅ |
| 3 | Gold : modèle dimensionnel + marts | ✅ |
| 4a | Orchestration GitHub Actions + MotherDuck | ✅ |
| 4b | dbt build en CI (Silver + Gold prêts) | ✅ |
| 5 | Détection d'anomalies (z-score + IForest) | ✅ |
| 6 | Dashboard Streamlit 4 pages | ✅ |
| 7 | Finition publication (Docker Compose local, dbt docs, README portfolio, licence MIT, audit secrets) | ✅ |
