"""Registro leve de falhas e avisos da coleta (JSONL em ``ALERTAS_COLETA``).

Usa apenas a biblioteca padrão para funcionar inclusive antes da instalação de dependências.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

VARIAVEL = "ALERTAS_COLETA"


def _gravar(nivel: str, fonte: str, mensagem: str, arquivo: Path | str | None = None) -> None:
    destino = arquivo if arquivo is not None else os.environ.get(VARIAVEL)
    if not destino:
        return
    caminho = Path(destino)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    registro = {"nivel": nivel, "fonte": fonte, "mensagem": mensagem}
    with caminho.open("a", encoding="utf-8") as arq:
        arq.write(json.dumps(registro, ensure_ascii=False) + "\n")


def falha(fonte: str, mensagem: str, arquivo: Path | str | None = None) -> None:
    """Registra uma falha grave (faz o workflow encerrar com erro no resumo final)."""
    _gravar("falha", fonte, mensagem, arquivo)


def aviso(fonte: str, mensagem: str, arquivo: Path | str | None = None) -> None:
    """Registra um aviso informativo (aparece no resumo sem derrubar a execução)."""
    _gravar("aviso", fonte, mensagem, arquivo)


def ler(arquivo: Path | str | None = None) -> list[dict]:
    """Lê os registros acumulados em JSONL, ignorando linhas vazias ou corrompidas."""
    origem = arquivo if arquivo is not None else os.environ.get(VARIAVEL)
    if not origem:
        return []
    caminho = Path(origem)
    if not caminho.exists():
        return []
    saida: list[dict] = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha:
            continue
        try:
            item = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and {"nivel", "fonte", "mensagem"} <= item.keys():
            saida.append(item)
    return saida
