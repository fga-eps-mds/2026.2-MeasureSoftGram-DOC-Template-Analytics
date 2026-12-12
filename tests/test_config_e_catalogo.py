"""Testes de validação Pydantic do coleta.yml, repositórios e catálogo central de métricas."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from coleta import RAIZ_REPO
from coleta.catalogo import CAMPOS_GITHUB_RUNS, METRICAS_SONAR, RECURSOS, campos_github_runs, metricas_sonar
from coleta.core.config_coleta import carregar_config
from coleta.core.repositorios import normalizar_repositorios


def test_coleta_yml_padrao_do_template_e_valido_e_tem_fontes_desligadas():
    cfg = carregar_config(RAIZ_REPO / "coleta.yml")
    assert cfg.organizacao == "exemplo-org"
    assert cfg.fontes.github.ativo is False
    assert cfg.fontes.sonar.ativo is False
    assert cfg.fontes.releases.ativo is False
    assert cfg.fontes.zenhub.ativo is False


def test_config_rejeita_chave_desconhecida(tmp_path: Path):
    arq = tmp_path / "coleta.yml"
    arq.write_text(
        "organizacao: org\nrepositorios: [Api]\nsemestre:\n  inicio: '2027-01-01'\nchave_errada: 123\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        carregar_config(arq)


def test_config_rejeita_data_invalida(tmp_path: Path):
    arq = tmp_path / "coleta.yml"
    arq.write_text(
        "organizacao: org\nrepositorios: [Api]\nsemestre:\n  inicio: '01/01/2027'\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        carregar_config(arq)


def test_config_exige_workspace_quando_zenhub_ativo(tmp_path: Path):
    arq = tmp_path / "coleta.yml"
    arq.write_text(
        "organizacao: org\nrepositorios: [Api]\nsemestre:\n  inicio: '2027-01-01'\n"
        "fontes:\n  zenhub:\n    ativo: true\n    workspace: ''\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="workspace"):
        carregar_config(arq)


def test_normalizar_repositorios_aceita_nomes_curtos_completos_e_todos(cfg_exemplo):
    assert normalizar_repositorios("", cfg_exemplo) == [
        "20XX.X-Projeto-Backend",
        "20XX.X-Projeto-Frontend",
    ]
    assert normalizar_repositorios("todos", cfg_exemplo) == [
        "20XX.X-Projeto-Backend",
        "20XX.X-Projeto-Frontend",
    ]
    assert normalizar_repositorios("frontend", cfg_exemplo) == ["20XX.X-Projeto-Frontend"]
    assert normalizar_repositorios("20XX.X-Projeto-Backend, inexistente", cfg_exemplo) == [
        "20XX.X-Projeto-Backend"
    ]


def test_catalogo_nao_tem_chaves_duplicadas_e_expoe_escopos():
    chaves_sonar = [m.chave for m in METRICAS_SONAR]
    assert len(chaves_sonar) == len(set(chaves_sonar))
    assert "bugs" in metricas_sonar("atual")
    assert "coverage" in metricas_sonar("historico")
    assert "ncloc" in metricas_sonar("arquivo")

    chaves_gh = [c.chave for c in CAMPOS_GITHUB_RUNS]
    assert len(chaves_gh) == len(set(chaves_gh))
    assert "id" in campos_github_runs()
    assert len(RECURSOS) >= 5
