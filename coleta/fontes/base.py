"""Contrato base para fontes de coleta."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from coleta.core.config_coleta import ConfigColeta


class ColetorFonte(Protocol):
    """Interface mínima compartilhada por qualquer coletor de fonte."""

    nome: str

    def executar(
        self,
        cfg: ConfigColeta,
        *,
        pasta_dados: Path,
        repos: list[str] | str | None = None,
        log: Callable[[str], None] = print,
    ) -> list[Path]: ...
