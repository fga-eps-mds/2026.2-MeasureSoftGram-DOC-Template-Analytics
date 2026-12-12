"""Testes da fonte ZenHub usando httpx.MockTransport (100% Python)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from coleta.fontes.zenhub import coletor as zc_coletor
from coleta.fontes.zenhub.client import ZenhubAuthError, ZenhubClient, ZenhubRateLimitError


def _cliente_fila(respostas: list[httpx.Response]) -> ZenhubClient:
    fila = list(respostas)

    def handler(_req: httpx.Request) -> httpx.Response:
        return fila.pop(0)

    return ZenhubClient(
        api_key="chave-teste",
        workspace_id="ws-exemplo",
        dormir=lambda _s: None,
        max_tentativas=3,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_zenhub_lanca_auth_error_em_401():
    cliente = _cliente_fila([httpx.Response(401, json={"message": "Unauthorized"})])
    with pytest.raises(ZenhubAuthError):
        cliente.get_sprints()


def test_zenhub_reduz_pagina_quando_excede_complexidade():
    tamanhos: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        tamanhos.append(body["variables"]["first"])
        if len(tamanhos) == 1:
            return httpx.Response(200, json={"errors": [{"message": "Query complexity exceeds 200"}]})
        return httpx.Response(
            200,
            json={
                "data": {
                    "workspace": {
                        "sprints": {
                            "nodes": [{"id": "s1", "name": "Sprint 1"}],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                }
            },
        )

    cliente = ZenhubClient(
        api_key="chave-teste",
        workspace_id="ws-exemplo",
        dormir=lambda _s: None,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    sprints = cliente.get_sprints()
    assert len(sprints) == 1
    assert tamanhos == [15, 7]


def test_zenhub_esgota_tentativas_em_429():
    cliente = _cliente_fila([httpx.Response(429, headers={"Retry-After": "1"}, json={}) for _ in range(3)])
    with pytest.raises(ZenhubRateLimitError):
        cliente.get_sprints()


def test_zenhub_salvar_snapshot_deduplica_payload_identico(tmp_path: Path):
    snap1 = {
        "coletado_em": "2027-02-10T02:59:00+00:00",
        "requisicoes": 4,
        "sprints": [{"sprint_id": "s1"}],
    }
    snap2 = {
        "coletado_em": "2027-02-11T02:59:00+00:00",
        "requisicoes": 5,
        "sprints": [{"sprint_id": "s1"}],
    }
    p1 = zc_coletor.salvar_snapshot(snap1, pasta=tmp_path)
    p2 = zc_coletor.salvar_snapshot(snap2, pasta=tmp_path)
    assert p1 == p2
    assert len(list(tmp_path.glob("zenhub-velocity-*.json"))) == 1


def test_zenhub_coletar_ignora_sprint_futura():
    class ClienteFalso:
        workspace_id = "ws-exemplo"
        requisicoes = 1

        def get_sprints(self):
            return [
                {
                    "id": "s-futura",
                    "name": "Sprint Futura",
                    "state": "OPEN",
                    "startAt": "2027-05-01T00:00:00Z",
                    "endAt": "2027-05-15T00:00:00Z",
                }
            ]

        def get_releases(self):
            return []

    snap = zc_coletor.coletar(
        ClienteFalso(),  # type: ignore[arg-type]
        agora=datetime(2027, 2, 10, tzinfo=UTC),
        log=lambda *_: None,
    )
    assert snap["sprints"][0]["coletada"] is False
