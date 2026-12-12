"""Fábrica de clientes HTTP padronizados usando httpx."""

from __future__ import annotations

import httpx


def criar_cliente_http(
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """Cria um ``httpx.Client`` configurado com timeout e cabeçalhos padrão."""
    return httpx.Client(
        headers=headers or {},
        timeout=timeout,
        transport=transport,
        follow_redirects=True,
    )
