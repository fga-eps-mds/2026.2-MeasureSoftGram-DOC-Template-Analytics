"""Normalização e filtro de repositórios alvo configurados em coleta.yml."""

from __future__ import annotations

from coleta.core.config_coleta import ConfigColeta


def normalizar_repositorios(repos: list[str] | str | None, cfg: ConfigColeta) -> list[str]:
    """Converte nomes curtos (ex.: 'Backend'), completos ou 'todos' na lista completa de repositórios.

    Mantém a ordem configurada em ``coleta.yml`` e ignora nomes desconhecidos.
    """
    todos = list(cfg.repositorios_completos)
    if not repos:
        return todos

    if isinstance(repos, str):
        texto = repos.strip()
        if not texto or texto.lower() in ("todos", "all", "*"):
            return todos
        itens = [r.strip() for r in texto.split(",") if r.strip()]
    else:
        itens = [str(r).strip() for r in repos if str(r).strip()]
        if any(i.lower() in ("todos", "all", "*") for i in itens):
            return todos

    mapa_curtos = {
        (repo.removeprefix(cfg.prefixo_repositorios) if cfg.prefixo_repositorios else repo).lower(): repo
        for repo in todos
    }
    mapa_completos = {repo.lower(): repo for repo in todos}

    escolhidos: set[str] = set()
    for item in itens:
        chave = item.lower()
        if chave in mapa_completos:
            escolhidos.add(mapa_completos[chave])
        elif chave in mapa_curtos:
            escolhidos.add(mapa_curtos[chave])

    return [repo for repo in todos if repo in escolhidos]
