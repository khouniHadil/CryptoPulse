# CryptoPulse – Makefile
# Compatible Windows (PowerShell / cmd / make) et Linux / macOS.
# Les commandes dbt délèguent à scripts/dbt_run.py pour la portabilité cross-platform.

.DEFAULT_GOAL := help
PYTHON        := python

.PHONY: help install ingest ml-init dbt-seed dbt-run dbt-test dbt-build dbt-docs test test-all lint fmt clean

help:  ## Affiche cette aide
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ── Environnement ────────────────────────────────────────────────────────────
install:  ## Crée le venv et installe toutes les dépendances
	$(PYTHON) -m venv .venv
	.venv/Scripts/pip install --upgrade pip
	.venv/Scripts/pip install -r requirements.txt
	@echo "✅  Venv prêt. Active-le avec: .venv\Scripts\activate"

# ── Ingestion Bronze ─────────────────────────────────────────────────────────
ingest:  ## Lance l'ingestion Bronze (CoinGecko + Fear & Greed)
	$(PYTHON) -m ingestion.run

# ── Détection d'anomalies ML ─────────────────────────────────────────────────
ml-init:  ## Crée la table ml.anomaly_scores (idempotente)
	$(PYTHON) ml/init_tables.py

ml-run:  ## Exécute les modèles d'anomalies (z-score + Isolation Forest)
	$(PYTHON) -m ml.run --target local

ml-eval:  ## Lance l'évaluation comparative des modèles ML
	$(PYTHON) -m ml.evaluate

# ── dbt (délégué à scripts/dbt_run.py) ────────────────────────────────────────
dbt-seed:  ## Charge les seeds de test (local uniquement)
	$(PYTHON) scripts/dbt_run.py seed --target local

dbt-run:  ## Exécute les transformations dbt
	$(PYTHON) scripts/dbt_run.py run --target local

dbt-test:  ## Lance les tests dbt
	$(PYTHON) scripts/dbt_run.py test --target local

dbt-build:  ## Exécute et teste l'ensemble des modèles dbt
	$(PYTHON) scripts/dbt_run.py build --target local

dbt-docs:  ## Génère la documentation dbt
	$(PYTHON) scripts/dbt_run.py docs generate --target local

# ── Tests Python ─────────────────────────────────────────────────────────────
test:  ## Lance pytest (tests unitaires uniquement)
	$(PYTHON) -m pytest -m "not integration"

test-all:  ## Lance pytest (tous les tests, y compris integration)
	$(PYTHON) -m pytest

# ── Qualité de code ──────────────────────────────────────────────────────────
lint:  ## Vérifie le code avec ruff
	$(PYTHON) -m ruff check .

fmt:  ## Formate le code avec ruff
	$(PYTHON) -m ruff format .

# ── Nettoyage ────────────────────────────────────────────────────────────────
clean:  ## Supprime les artefacts temporaires
	$(PYTHON) -c "import shutil, pathlib; [shutil.rmtree(p, ignore_errors=True) for p in pathlib.Path('.').rglob('__pycache__')]; [shutil.rmtree(p, ignore_errors=True) for p in pathlib.Path('.').rglob('.pytest_cache')]; [shutil.rmtree(p, ignore_errors=True) for p in pathlib.Path('.').rglob('.ruff_cache')]"
	@echo "✅  Nettoyage terminé."
