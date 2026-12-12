"""Testes da fonte SonarCloud usando httpx.MockTransport."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from coleta.catalogo import metricas_sonar
from coleta.fontes.sonar import coletor as sc
from coleta.fontes.sonar.client import SonarAuthError, SonarClient

AGORA = datetime(2027, 2, 10, 3, 0, tzinfo=UTC)


def _cliente_mock(handler) -> SonarClient:
    return SonarClient(
        url="https://sonarcloud.io",
        organizacao="exemplo-org",
        dormir=lambda _s: None,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_sonar_client_envia_metricas_do_catalogo():
    chamadas: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.url.params.get("metricKeys", ""))
        return httpx.Response(200, json={"component": {"measures": [{"metric": "bugs", "value": "0"}]}})

    cliente = _cliente_mock(handler)
    medidas = cliente.medidas("exemplo-org_20XX.X-Projeto-Backend", "develop")
    assert medidas == {"bugs": "0"}
    assert chamadas[0].split(",") == metricas_sonar("atual")


def test_sonar_client_lanca_auth_error_em_401():
    cliente = _cliente_mock(lambda _req: httpx.Response(401))
    with pytest.raises(SonarAuthError):
        cliente.medidas("exemplo-org_20XX.X-Projeto-Backend", "develop")


def test_executar_pendentes_coleta_apenas_projetos_com_revisao_nova(tmp_path: Path, cfg_exemplo):
    revisoes = {
        "exemplo-org_20XX.X-Projeto-Backend": "rev-nova",
        "exemplo-org_20XX.X-Projeto-Frontend": "rev-antiga",
    }
    arq_analises = tmp_path / "analises.json"
    arq_analises.write_text(
        json.dumps({"exemplo-org_20XX.X-Projeto-Frontend": {"revisao": "rev-antiga", "data": "2027-02-01"}}),
        encoding="utf-8",
    )

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.endswith("/project_analyses/search"):
            proj = req.url.params["project"]
            return httpx.Response(
                200, json={"analyses": [{"revision": revisoes[proj], "date": "2027-02-10"}]}
            )
        if path.endswith("/measures/component"):
            return httpx.Response(200, json={"component": {"measures": [{"metric": "bugs", "value": "0"}]}})
        if path.endswith("/measures/search_history"):
            return httpx.Response(200, json={"measures": []})
        if path.endswith("/qualitygates/project_status"):
            return httpx.Response(200, json={"projectStatus": {"status": "OK", "conditions": []}})
        if path.endswith("/issues/search"):
            return httpx.Response(200, json={"total": 0, "facets": [], "issues": [], "components": []})
        if path.endswith("/measures/component_tree"):
            return httpx.Response(200, json={"paging": {"total": 0}, "components": []})
        return httpx.Response(404)

    coletados = sc.executar_pendentes(
        cfg_exemplo,
        pasta=tmp_path,
        arquivo=arq_analises,
        cliente=_cliente_mock(handler),
        agora=AGORA,
        log=lambda *_: None,
    )
    assert coletados == ["20XX.X-Projeto-Backend"]
    salvas = json.loads(arq_analises.read_text(encoding="utf-8"))
    assert salvas["exemplo-org_20XX.X-Projeto-Backend"]["revisao"] == "rev-nova"


def test_executar_lanca_coleta_incompleta_quando_um_projeto_falha(tmp_path: Path, cfg_exemplo):
    def handler(req: httpx.Request) -> httpx.Response:
        comp = req.url.params.get("component") or req.url.params.get("projectKey") or ""
        if "Frontend" in comp:
            return httpx.Response(404, json={"errors": [{"msg": "Project not found"}]})
        if req.url.path.endswith("/measures/component"):
            return httpx.Response(200, json={"component": {"measures": [{"metric": "bugs", "value": "0"}]}})
        if req.url.path.endswith("/measures/search_history"):
            return httpx.Response(200, json={"measures": []})
        if req.url.path.endswith("/qualitygates/project_status"):
            return httpx.Response(200, json={"projectStatus": {"status": "OK", "conditions": []}})
        if req.url.path.endswith("/issues/search"):
            return httpx.Response(200, json={"total": 0, "facets": [], "issues": [], "components": []})
        if req.url.path.endswith("/measures/component_tree"):
            return httpx.Response(200, json={"paging": {"total": 0}, "components": []})
        return httpx.Response(404)

    with pytest.raises(sc.ColetaIncompleta) as exc:
        sc.executar(
            cfg_exemplo, pasta=tmp_path, cliente=_cliente_mock(handler), agora=AGORA, log=lambda *_: None
        )
    assert exc.value.repos == ["20XX.X-Projeto-Frontend"]
