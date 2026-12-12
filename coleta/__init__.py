"""Pacote de coleta de métricas brutas de repositórios."""

from pathlib import Path

RAIZ_PACOTE = Path(__file__).resolve().parent
RAIZ_REPO = RAIZ_PACOTE.parent
PASTA_DADOS = RAIZ_PACOTE / "data"
