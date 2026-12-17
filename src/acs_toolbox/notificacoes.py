"""
Módulo de Notificações Corporativas do acs_toolbox.
---------------------------------------------------
Permite o envio de alertas e notificações para o Microsoft Teams via Webhook
do Power Automate e e-mail institucional.
"""
from __future__ import annotations

import logging
from html import escape
import requests

from .segredos import get_secret

logger = logging.getLogger(__name__)


def enviar_notificacao_teams(
    destinatario: str = "alberto.silva@cnpq.br",
    titulo: str = "Notificação",
    mensagem: str = "",
    codigo: str | None = None,
    link: str | None = None,
    timeout: int = 15,
) -> bool:
    """
    Envia uma notificação privada 1:1 no Microsoft Teams via Webhook do Power Automate.

    As URLs dos fluxos são lidas automaticamente do cofre de segredos acs-toolbox-secrets
    a partir das chaves:
    - POWER_AUTOMATE_TEAMS_URL
    - POWER_AUTOMATE_APRESENTACOES_URL
    - POWER_AUTOMATE_OTP_URL

    Retorna True se a entrega foi aceita (HTTP 200/202).
    """
    teams_url = (
        get_secret("POWER_AUTOMATE_TEAMS_URL", default=None)
        or get_secret("POWER_AUTOMATE_APRESENTACOES_URL", default=None)
        or get_secret("POWER_AUTOMATE_OTP_URL", default=None)
    )
    if not teams_url:
        logger.warning("URL do webhook do Teams não configurada no cofre (.env).")
        return False

    html_msg = f"<p><strong>{escape(titulo)}</strong></p><p>{escape(mensagem).replace(chr(10), '<br>')}</p>"
    if link:
        html_msg += f'<p><a href="{link}">👉 <strong>Acessar Link</strong></a></p>'
    if codigo:
        html_msg += f"<pre style='background:#f4f4f4;padding:8px;border-radius:4px;font-family:Consolas,monospace;'>{escape(codigo)}</pre>"

    payload = {
        "destinatario": destinatario,
        "titulo": titulo,
        "mensagem": html_msg,
        "mensagem_texto": f"{titulo}\n\n{mensagem}"
        + (f"\n\nLink: {link}" if link else "")
        + (f"\n\n{codigo}" if codigo else ""),
        "codigo": codigo or "",
        "link": link or "",
        "titulo_apresentacao": titulo,
    }

    try:
        resp = requests.post(
            teams_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=timeout,
        )
        if resp.status_code in (200, 202):
            logger.info(f"Notificação Teams entregue com sucesso para '{destinatario}'.")
            return True
        logger.warning(
            f"Power Automate respondeu com status {resp.status_code}: {resp.text[:200]}"
        )
        return False
    except Exception as exc:
        logger.error(f"Erro ao enviar notificação Teams para {destinatario}: {exc}")
        return False
