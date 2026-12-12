"""Validação e carregamento das configurações da pipeline definidas em ``coleta.yml``.

Este módulo serve para validar todas as configurações da pipeline (organização, prefixo,
repositórios alvo, datas do semestre e fontes ativas) usando Pydantic v2 antes que qualquer
coletor seja executado. Se houver erro de digitação, data inválida ou campo obrigatório
ausente no ``coleta.yml``, a execução falha imediatamente com uma mensagem clara.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from coleta import RAIZ_REPO


class ConfigSonar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = "https://sonarcloud.io"
    organizacao: str | None = None
    branch: str = "develop"


class ConfigSemestre(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inicio: date
    releases: dict[str, date] = Field(default_factory=dict)


class FonteSimples(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ativo: bool = False


class FonteZenhub(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ativo: bool = False
    workspace: str = ""

    @model_validator(mode="after")
    def validar_workspace_quando_ativo(self) -> FonteZenhub:
        if self.ativo and not self.workspace.strip():
            raise ValueError("fontes.zenhub.workspace é obrigatório quando fontes.zenhub.ativo = true")
        return self


class ConfigFontes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    github: FonteSimples = Field(default_factory=FonteSimples)
    sonar: FonteSimples = Field(default_factory=FonteSimples)
    releases: FonteSimples = Field(default_factory=FonteSimples)
    zenhub: FonteZenhub = Field(default_factory=FonteZenhub)


class ConfigColeta(BaseModel):
    """Schema principal de validação do arquivo ``coleta.yml``."""

    model_config = ConfigDict(extra="forbid")

    organizacao: str = Field(min_length=1)
    prefixo_repositorios: str = ""
    repositorios: list[str] = Field(min_length=1)
    sonar: ConfigSonar = Field(default_factory=ConfigSonar)
    semestre: ConfigSemestre
    fontes: ConfigFontes = Field(default_factory=ConfigFontes)

    @property
    def repositorios_completos(self) -> list[str]:
        return [f"{self.prefixo_repositorios}{nome}" for nome in self.repositorios]

    @property
    def sonar_organizacao(self) -> str:
        return self.sonar.organizacao or self.organizacao

    @property
    def sonar_projetos(self) -> list[str]:
        return [f"{self.sonar_organizacao}_{repo}" for repo in self.repositorios_completos]

    @property
    def sonar_busca(self) -> str:
        return self.prefixo_repositorios.rstrip("-")

    @property
    def inicio_semestre_iso(self) -> str:
        return self.semestre.inicio.isoformat()

    @property
    def releases_iso(self) -> dict[str, str]:
        return {nome: dt.isoformat() for nome, dt in self.semestre.releases.items()}


def caminho_config(caminho: Path | str | None = None) -> Path:
    if caminho is not None:
        return Path(caminho)
    env = os.environ.get("COLETA_CONFIG")
    return Path(env) if env else RAIZ_REPO / "coleta.yml"


def carregar_config(caminho: Path | str | None = None) -> ConfigColeta:
    """Lê e valida ``coleta.yml`` (ou o caminho indicado em ``COLETA_CONFIG``)."""
    arquivo = caminho_config(caminho)
    dados = yaml.safe_load(arquivo.read_text(encoding="utf-8")) or {}
    return ConfigColeta.model_validate(dados)
