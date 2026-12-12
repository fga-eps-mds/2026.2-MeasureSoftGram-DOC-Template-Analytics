"""Fixtures compartilhadas entre os testes da pipeline de coleta."""

from __future__ import annotations

from datetime import date

import pytest

from coleta.core.config_coleta import (
    ConfigColeta,
    ConfigFontes,
    ConfigSemestre,
    ConfigSonar,
    FonteSimples,
    FonteZenhub,
)


@pytest.fixture
def cfg_exemplo() -> ConfigColeta:
    return ConfigColeta(
        organizacao="exemplo-org",
        prefixo_repositorios="20XX.X-Projeto-",
        repositorios=["Backend", "Frontend"],
        sonar=ConfigSonar(organizacao="exemplo-org", branch="develop"),
        semestre=ConfigSemestre(
            inicio=date(2027, 1, 1),
            releases={"R1": date(2027, 2, 15), "R2": date(2027, 3, 15)},
        ),
        fontes=ConfigFontes(
            github=FonteSimples(ativo=True),
            sonar=FonteSimples(ativo=True),
            releases=FonteSimples(ativo=True),
            zenhub=FonteZenhub(ativo=False, workspace=""),
        ),
    )
