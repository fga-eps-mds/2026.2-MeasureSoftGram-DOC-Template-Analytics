"""Leitura simples de arquivo .env sem sobrescrever variáveis já definidas no ambiente."""

from __future__ import annotations

import os
from pathlib import Path

from coleta import RAIZ_PACOTE, RAIZ_REPO


def carregar_env(caminho: Path | str | None = None) -> None:
    """Carrega pares CHAVE=valor de um arquivo .env (padrão: raiz do repo e coleta/.env)."""
    candidatos = [Path(caminho)] if caminho is not None else [RAIZ_REPO / ".env", RAIZ_PACOTE / ".env"]
    for arquivo in candidatos:
        if not arquivo.exists():
            continue
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                chave, valor = linha.split("=", 1)
                os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))
