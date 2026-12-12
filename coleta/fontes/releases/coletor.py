"""Coletor de Releases: identifica releases novas via GitHub API e salva métricas brutas do SonarCloud.

Roda no cron diário ou por disparo manual (sem depender de workflows nos repositórios alvo e sem
anexar Assets nas releases). Cada release é salva em ``coleta/data/releases/<repo>/<tag>.json``
com metadados explícitos (``tipo: "release"``, ``tag``, ``commit_tag``, ``revisao_sonar``,
``confere``) e registro consolidado em ``coleta/data/releases/registro.json``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from coleta import PASTA_DADOS
from coleta.catalogo import metricas_sonar
from coleta.core import alertas
from coleta.core.config_coleta import ConfigColeta, carregar_config
from coleta.core.env import carregar_env
from coleta.core.repositorios import normalizar_repositorios
from coleta.fontes.github.client import GitHubClient
from coleta.fontes.sonar.client import SonarClient, SonarError

PASTA_RELEASES = PASTA_DADOS / "releases"
ARQUIVO_REGISTRO = "registro.json"


def release_valida(rel: dict) -> bool:
    """Aceita apenas releases publicadas (não rascunho) cuja tag começa com ``v``."""
    return not rel.get("draft") and str(rel.get("tag_name") or "").startswith("v")


def _data_release(rel: dict) -> str:
    return str(rel.get("published_at") or rel.get("created_at") or "")


def release_no_semestre(rel: dict, inicio_semestre_iso: str) -> bool:
    """Retorna True se a release foi publicada a partir de ``semestre.inicio``."""
    data_rel = _data_release(rel)[:10]
    if not data_rel or not inicio_semestre_iso:
        return True
    return data_rel >= inicio_semestre_iso[:10]


def releases_pendentes(releases: list[dict], registradas: dict, inicio_semestre_iso: str) -> list[dict]:
    """Releases válidas do semestre atual que ainda não constam no registro, da mais antiga à mais nova."""
    novas = [
        r
        for r in releases
        if release_valida(r)
        and r["tag_name"] not in registradas
        and release_no_semestre(r, inicio_semestre_iso)
    ]
    return sorted(novas, key=_data_release)


def nome_arquivo_release(tag: str) -> str:
    seguro = "".join(c if c.isalnum() or c in "._-" else "_" for c in tag)
    return f"{seguro}.json"


def confere_revisao(commit_tag: str | None, revisao_sonar: str | None) -> bool | None:
    if not commit_tag or not revisao_sonar:
        return None
    return commit_tag == revisao_sonar


def atraso_horas(publicada_em: str | None, coletado_em: datetime) -> float | None:
    if not publicada_em:
        return None
    publicada = datetime.fromisoformat(publicada_em.replace("Z", "+00:00"))
    return round((coletado_em - publicada).total_seconds() / 3600, 1)


def carregar_registro(pasta: Path) -> dict:
    arq = pasta / ARQUIVO_REGISTRO
    if not arq.exists():
        return {"repositorios": {}}
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"repositorios": {}}
    dados.setdefault("repositorios", {})
    return dados


def salvar_registro(pasta: Path, registro: dict) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / ARQUIVO_REGISTRO).write_text(
        json.dumps(registro, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def executar(
    cfg: ConfigColeta | None = None,
    *,
    pasta: Path = PASTA_RELEASES,
    repos: list[str] | str | None = None,
    github_client: GitHubClient | None = None,
    sonar_client: SonarClient | None = None,
    agora: datetime | None = None,
    log=print,
) -> list[Path]:
    cfg = cfg or carregar_config()
    if github_client is None or sonar_client is None:
        carregar_env()
    github_client = github_client or GitHubClient.do_ambiente(cfg.organizacao)
    sonar_client = sonar_client or SonarClient.do_ambiente(
        url=cfg.sonar.url,
        organizacao=cfg.sonar_organizacao,
    )

    chaves_release = metricas_sonar("release")
    registro = carregar_registro(pasta)
    gravados: list[Path] = []
    alvos = normalizar_repositorios(repos, cfg)
    inicio = cfg.inicio_semestre_iso
    log(f"Releases: verificando {len(alvos)} repositório(s)")

    for repo in alvos:
        try:
            releases = github_client.listar_releases(repo)
        except Exception as erro:  # noqa: BLE001
            log(f"{repo}: não deu para listar as releases ({erro.__class__.__name__})")
            alertas.falha(f"Releases {repo}", f"releases não listadas ({erro.__class__.__name__})")
            continue

        registradas = registro["repositorios"].setdefault(repo, {})
        validas = [r for r in releases if release_valida(r)]

        # Marca como anteriores apenas releases publicadas antes do início do semestre.
        for rel in validas:
            tag = rel["tag_name"]
            if tag not in registradas and not release_no_semestre(rel, inicio):
                registradas[tag] = {"situacao": "anterior", "publicada_em": rel.get("published_at")}

        projeto = f"{cfg.sonar_organizacao}_{repo}"
        for rel in releases_pendentes(validas, registradas, inicio):
            tag = rel["tag_name"]
            momento = agora or datetime.now(UTC)
            try:
                arvore = sonar_client.arvore_componentes(projeto, chaves_release)
            except SonarError as erro:
                log(
                    f"{repo} {tag}: coleta do SonarCloud falhou ({erro}); tenta novamente na próxima execução"
                )
                alertas.falha(f"Releases {repo}", f"{tag}: métricas do SonarCloud não coletadas ({erro})")
                continue

            analise = sonar_client.ultima_analise(projeto)
            sha_tag = github_client.commit_da_tag(repo, tag)
            bate = confere_revisao(sha_tag, analise.get("revisao"))
            if bate is False:
                log(
                    f"{repo} {tag}: aviso — análise atual do SonarCloud é {analise['revisao'][:7]}, "
                    f"diferente do commit da tag {sha_tag[:7]}"
                )
                alertas.aviso(
                    f"Releases {repo}",
                    f"{tag}: o SonarCloud já analisou {analise['revisao'][:7]} após a tag ({sha_tag[:7]}).",
                )

            atraso = atraso_horas(rel.get("published_at"), momento)
            destino = pasta / repo / nome_arquivo_release(tag)
            destino.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "tipo": "release",
                "fonte": f"SonarCloud Web API ({sonar_client.url}) + GitHub Releases",
                "organizacao": cfg.organizacao,
                "repositorio": repo,
                "tag": tag,
                "publicada_em": rel.get("published_at"),
                "url": rel.get("html_url"),
                "commit_tag": sha_tag,
                "revisao_sonar": analise.get("revisao"),
                "analise_sonar_em": analise.get("data"),
                "confere": bate,
                "coletado_em": momento.astimezone(UTC).isoformat(timespec="seconds"),
                "atraso_horas": atraso,
                "metricas_solicitadas": chaves_release,
                "dados": arvore,
            }
            destino.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            registradas[tag] = {
                "situacao": "coletado",
                "arquivo": str(destino.relative_to(pasta)),
                "publicada_em": rel.get("published_at"),
                "url": rel.get("html_url"),
                "coletado_em": payload["coletado_em"],
                "atraso_horas": atraso,
                "componentes": len(arvore["components"]),
                "commit_tag": sha_tag,
                "revisao_sonar": analise.get("revisao"),
                "analise_sonar_em": analise.get("data"),
                "confere": bate,
            }
            gravados.append(destino)
            log(f"{repo} {tag}: salvo em {destino.relative_to(pasta)} ({len(arvore['components'])} itens)")

    salvar_registro(pasta, registro)
    return gravados
