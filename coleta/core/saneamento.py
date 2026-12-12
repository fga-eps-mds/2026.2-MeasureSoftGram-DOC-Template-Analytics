"""Deduplicação de snapshots JSON via hash SHA-256 do conteúdo útil.

Ignora metadados voláteis (como ``coletado_em``, ``requisicoes`` e ``detalhes_novos``)
para evitar que o repositório Git acumule snapshots idênticos em dias sem alteração.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path

from coleta import PASTA_DADOS

CAMPOS_VOLATEIS = frozenset({"coletado_em", "requisicoes", "detalhes_novos"})


def hash_payload(dados: dict | list, ignorar: Iterable[str] = CAMPOS_VOLATEIS) -> str:
    """Calcula o hash SHA-256 canônico do payload JSON ignorando metadados voláteis."""
    ignorar_set = set(ignorar)
    if isinstance(dados, dict):
        limpo = {k: v for k, v in dados.items() if k not in ignorar_set}
    else:
        limpo = dados
    serializado = json.dumps(limpo, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()


def mesmo_payload(
    novo: dict | list | None,
    antigo: dict | list | None,
    ignorar: Iterable[str] = CAMPOS_VOLATEIS,
) -> bool:
    """Retorna True se ambos os payloads existem e possuem o mesmo conteúdo útil."""
    if novo is None or antigo is None:
        return False
    return hash_payload(novo, ignorar=ignorar) == hash_payload(antigo, ignorar=ignorar)


def _sanear_lista_snapshots(arquivos: list[Path], dry_run: bool = False) -> list[Path]:
    """Remove arquivos cujo hash de conteúdo útil já apareceu em snapshot anterior."""
    vistos: set[str] = set()
    removidos: list[Path] = []
    for arq in arquivos:
        try:
            dados = json.loads(arq.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        digest = hash_payload(dados)
        if digest in vistos:
            if not dry_run:
                arq.unlink()
            removidos.append(arq)
        else:
            vistos.add(digest)
    return removidos


def sanear_pasta(
    pasta_dados: Path = PASTA_DADOS, *, dry_run: bool = False, log=print
) -> dict[str, list[Path]]:
    """Percorre os diretórios de snapshots (SonarCloud e ZenHub) e remove duplicatas."""
    removidos_sonar = _sanear_lista_snapshots(
        sorted((pasta_dados / "sonar").glob("sonar-*.json")),
        dry_run=dry_run,
    )
    removidos_zenhub = _sanear_lista_snapshots(
        sorted((pasta_dados / "zenhub" / "velocity").glob("zenhub-velocity-*.json")),
        dry_run=dry_run,
    )
    resultado = {"sonar": removidos_sonar, "zenhub": removidos_zenhub}
    total = sum(len(itens) for itens in resultado.values())
    verbo = "seriam removidos" if dry_run else "removidos"
    log(
        f"Saneamento concluído: {total} snapshot(s) duplicado(s) {verbo} "
        f"(sonar={len(removidos_sonar)}, zenhub={len(removidos_zenhub)})."
    )
    return resultado
