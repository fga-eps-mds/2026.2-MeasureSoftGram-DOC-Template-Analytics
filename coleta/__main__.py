"""Ponto de entrada da CLI de coleta (``python -m coleta <comando>``)."""

from __future__ import annotations

import argparse
import os
import sys

from coleta.core import alerta_falhas, alertas, saneamento
from coleta.core.config_coleta import carregar_config
from coleta.fontes.github import coletor as github_coletor
from coleta.fontes.releases import coletor as releases_coletor
from coleta.fontes.sonar import coletor as sonar_coletor
from coleta.fontes.sonar.client import SonarAuthError, SonarError
from coleta.fontes.zenhub import coletor as zenhub_coletor
from coleta.fontes.zenhub.client import ZenhubAuthError, ZenhubError


def _cmd_fontes(args: argparse.Namespace) -> int:
    cfg = carregar_config(args.config)
    linhas = [
        f"github={'true' if cfg.fontes.github.ativo else 'false'}",
        f"sonar={'true' if cfg.fontes.sonar.ativo else 'false'}",
        f"releases={'true' if cfg.fontes.releases.ativo else 'false'}",
        f"zenhub={'true' if cfg.fontes.zenhub.ativo else 'false'}",
        f"zenhub_workspace={cfg.fontes.zenhub.workspace}",
    ]
    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as arq:
            arq.write("\n".join(linhas) + "\n")
    for linha in linhas:
        print(linha)
    return 0


def _cmd_github(args: argparse.Namespace) -> int:
    cfg = carregar_config(args.config)
    github_coletor.executar(cfg, repos=args.repos)
    return 0


def _cmd_sonar(args: argparse.Namespace) -> int:
    cfg = carregar_config(args.config)
    try:
        if args.pendentes:
            sonar_coletor.executar_pendentes(cfg, repos=args.repos, forcar=args.forcar)
        else:
            sonar_coletor.executar(cfg, repos=args.repos)
    except SonarAuthError as erro:
        print(f"Erro de autenticação no SonarCloud: {erro}", file=sys.stderr)
        alertas.falha("SonarCloud", str(erro))
        return 2
    except SonarError as erro:
        print(f"Erro no SonarCloud: {erro}", file=sys.stderr)
        return 1
    return 0


def _cmd_releases(args: argparse.Namespace) -> int:
    cfg = carregar_config(args.config)
    releases_coletor.executar(cfg, repos=args.repos)
    return 0


def _cmd_zenhub(args: argparse.Namespace) -> int:
    cfg = carregar_config(args.config)
    try:
        zenhub_coletor.executar(cfg)
    except ZenhubAuthError as erro:
        print(f"Erro de autenticação no ZenHub: {erro}", file=sys.stderr)
        alertas.falha("ZenHub", str(erro))
        return 2
    except ZenhubError as erro:
        print(f"Erro no ZenHub: {erro}", file=sys.stderr)
        alertas.falha("ZenHub", str(erro))
        return 1
    return 0


def _cmd_sanear(args: argparse.Namespace) -> int:
    saneamento.sanear_pasta(dry_run=args.dry_run)
    return 0


def _cmd_alertas(_args: argparse.Namespace) -> int:
    return alerta_falhas.executar()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coleta",
        description="Pipeline modular de coleta de métricas brutas.",
    )
    parser.add_argument("--config", type=str, default=None, help="Caminho opcional para coleta.yml")
    sub = parser.add_subparsers(dest="comando", required=True)

    p_fontes = sub.add_parser("fontes", help="Valida coleta.yml e imprime fontes ativas.")
    p_fontes.set_defaults(func=_cmd_fontes)

    p_gh = sub.add_parser("github", help="Coleta Actions runs, issues e commits do GitHub.")
    p_gh.add_argument("--repos", type=str, default="", help="Repositórios (nomes curtos ou 'todos').")
    p_gh.set_defaults(func=_cmd_github)

    p_sonar = sub.add_parser("sonar", help="Coleta snapshot de métricas do SonarCloud.")
    p_sonar.add_argument("--repos", type=str, default="", help="Repositórios (nomes curtos ou 'todos').")
    p_sonar.add_argument("--pendentes", action="store_true", help="Coleta apenas projetos com análise nova.")
    p_sonar.add_argument("--forcar", action="store_true", help="Força coleta mesmo sem análise nova.")
    p_sonar.set_defaults(func=_cmd_sonar)

    p_rel = sub.add_parser("releases", help="Coleta métricas brutas de releases novas.")
    p_rel.add_argument("--repos", type=str, default="", help="Repositórios (nomes curtos ou 'todos').")
    p_rel.set_defaults(func=_cmd_releases)

    p_zh = sub.add_parser("zenhub", help="Coleta sprints, velocity e backlog do ZenHub.")
    p_zh.set_defaults(func=_cmd_zenhub)

    p_san = sub.add_parser("sanear", help="Remove snapshots JSON duplicados por hash SHA-256.")
    p_san.add_argument("--dry-run", action="store_true", help="Apenas lista o que seria removido.")
    p_san.set_defaults(func=_cmd_sanear)

    p_al = sub.add_parser("alertas", help="Consolida falhas e avisos da execução.")
    p_al.set_defaults(func=_cmd_alertas)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
