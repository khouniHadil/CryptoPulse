"""
Test de smoke Phase 0 – vérifie que le squelette du projet est cohérent.

Ce fichier sera supprimé ou vidé à la fin de la Phase 0.
Ces tests ne testent aucune logique métier : ils s'assurent que
l'arborescence et la configuration sont en place avant d'écrire du code.
"""

import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.mark.unit
def test_env_example_exists():
    """Le fichier .env.example doit être présent et versionné."""
    assert (ROOT / ".env.example").exists(), ".env.example manquant"


@pytest.mark.unit
def test_env_not_committed():
    """.env réel ne doit PAS être commité (doit être dans .gitignore)."""
    gitignore = (ROOT / ".gitignore").read_text()
    assert ".env" in gitignore, ".env absent du .gitignore"


@pytest.mark.unit
def test_requirements_not_empty():
    """requirements.txt doit contenir au moins duckdb et dbt-duckdb."""
    content = (ROOT / "requirements.txt").read_text()
    assert "duckdb" in content
    assert "dbt-duckdb" in content
    assert "pytest" in content


@pytest.mark.unit
def test_pyproject_pytest_config():
    """pyproject.toml doit déclarer testpaths = ['tests']."""
    with open(ROOT / "pyproject.toml", "rb") as f:
        config = tomllib.load(f)
    assert config["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]


@pytest.mark.unit
def test_data_dirs_exist():
    """Les dossiers data/bronze et data/duckdb doivent exister."""
    assert (ROOT / "data" / "bronze").is_dir()
    assert (ROOT / "data" / "duckdb").is_dir()


@pytest.mark.unit
def test_dbt_project_yml_exists():
    """dbt_project.yml doit être présent."""
    assert (ROOT / "dbt_project" / "dbt_project.yml").exists()


@pytest.mark.unit
def test_sources_yml_exists():
    """models/sources.yml doit être présent (freshness checks)."""
    assert (ROOT / "dbt_project" / "models" / "sources.yml").exists()


@pytest.mark.unit
def test_github_workflows_exist():
    """Les deux workflows GitHub Actions doivent être présents."""
    wf_dir = ROOT / ".github" / "workflows"
    assert (wf_dir / "ingest.yml").exists()
    assert (wf_dir / "ci.yml").exists()
