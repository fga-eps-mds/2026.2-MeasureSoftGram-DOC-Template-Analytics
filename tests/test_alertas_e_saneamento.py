"""Testes de alertas, resumo de falhas e saneamento SHA-256 de snapshots."""

from __future__ import annotations

import json
from pathlib import Path

from coleta.core import alerta_falhas, alertas, saneamento


def test_alertas_registra_e_le_falhas_e_avisos(tmp_path: Path):
    arq = tmp_path / "alertas.jsonl"
    alertas.falha("GitHub", "timeout na API", arquivo=arq)
    alertas.aviso("SonarCloud", "sem análise nova", arquivo=arq)
    registros = alertas.ler(arq)
    assert len(registros) == 2
    assert registros[0]["nivel"] == "falha"
    assert registros[1]["nivel"] == "aviso"


def test_alerta_falhas_retorna_codigo_1_quando_ha_falha(tmp_path: Path):
    arq = tmp_path / "alertas.jsonl"
    resumo_arq = tmp_path / "summary.md"
    alertas.falha("SonarCloud", "erro HTTP 500", arquivo=arq)
    codigo = alerta_falhas.executar(
        {
            alertas.VARIAVEL: str(arq),
            "GITHUB_STEP_SUMMARY": str(resumo_arq),
            "PASSO_GITHUB": "success",
        }
    )
    assert codigo == 1
    conteudo = resumo_arq.read_text(encoding="utf-8")
    assert "SonarCloud" in conteudo
    assert "erro HTTP 500" in conteudo


def test_alerta_falhas_retorna_0_quando_so_ha_avisos(tmp_path: Path):
    arq = tmp_path / "alertas.jsonl"
    alertas.aviso("GitHub", "limite próximo", arquivo=arq)
    assert alerta_falhas.executar({alertas.VARIAVEL: str(arq)}) == 0


def test_saneamento_ignora_campos_volateis_e_remove_duplicatas(tmp_path: Path):
    pasta_sonar = tmp_path / "sonar"
    pasta_zh = tmp_path / "zenhub" / "velocity"
    pasta_sonar.mkdir(parents=True)
    pasta_zh.mkdir(parents=True)

    (pasta_sonar / "sonar-2027-02-01T0259.json").write_text(
        json.dumps({"coletado_em": "2027-02-01T02:59:00Z", "requisicoes": 5, "projetos": [{"k": 1}]}),
        encoding="utf-8",
    )
    (pasta_sonar / "sonar-2027-02-02T0259.json").write_text(
        json.dumps({"coletado_em": "2027-02-02T02:59:00Z", "requisicoes": 6, "projetos": [{"k": 1}]}),
        encoding="utf-8",
    )
    (pasta_sonar / "sonar-2027-02-03T0259.json").write_text(
        json.dumps({"coletado_em": "2027-02-03T02:59:00Z", "requisicoes": 5, "projetos": [{"k": 2}]}),
        encoding="utf-8",
    )
    (pasta_zh / "zenhub-velocity-2027-02-01T0259.json").write_text(
        json.dumps({"coletado_em": "2027-02-01T02:59:00Z", "sprints": [1]}),
        encoding="utf-8",
    )
    (pasta_zh / "zenhub-velocity-2027-02-02T0259.json").write_text(
        json.dumps({"coletado_em": "2027-02-02T02:59:00Z", "sprints": [1]}),
        encoding="utf-8",
    )

    removidos = saneamento.sanear_pasta(tmp_path, log=lambda *_: None)
    assert [p.name for p in removidos["sonar"]] == ["sonar-2027-02-02T0259.json"]
    assert [p.name for p in removidos["zenhub"]] == ["zenhub-velocity-2027-02-02T0259.json"]
    assert len(list(pasta_sonar.glob("sonar-*.json"))) == 2
    assert len(list(pasta_zh.glob("zenhub-velocity-*.json"))) == 1
