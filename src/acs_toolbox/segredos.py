"""
Acesso centralizado a segredos (Google Secret Manager).

Todos os segredos ficam em **um único segredo JSON** no Secret Manager
(``{"CHAVE": "valor", "postgresql": {"host": ...}}``). O programa informa
quais chaves quer; o conteúdo é baixado uma vez por processo e mantido só em
memória. Uma variável de ambiente já definida com o nome da chave tem
precedência (útil para testes, CI e uso offline).

Configuração (identificadores, não segredos), por variável de ambiente:

* ``ACS_TOOLBOX_GCP_PROJECT``: id do projeto Google Cloud.
* ``ACS_TOOLBOX_SECRET_NAME``: nome do segredo (padrão ``acs-toolbox-secrets``).

Requer o extra ``gcp`` (``uv add "acs-toolbox[gcp]"``) e credenciais de aplicação
(``gcloud auth application-default login``).

Nunca são registrados nem exibidos valores; as mensagens de erro citam só nomes de chaves.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from collections.abc import Iterable
from typing import Any

ENV_PROJECT = 'ACS_TOOLBOX_GCP_PROJECT'
ENV_SECRET_NAME = 'ACS_TOOLBOX_SECRET_NAME'
DEFAULT_SECRET_NAME = 'acs-toolbox-secrets'

_MISSING: Any = object()
_lock = threading.Lock()
_cache: dict[tuple[str, str], dict[str, Any]] = {}


class SecretsNotConfigured(RuntimeError):
    """O cofre não está configurado (falta ``ACS_TOOLBOX_GCP_PROJECT``)."""


class SecretNotFound(KeyError):
    """Uma ou mais chaves não existem nem no ambiente nem no cofre."""

    def __init__(self, keys: Iterable[str]) -> None:
        self.keys = list(keys)
        super().__init__(f'Segredo(s) não encontrado(s): {", ".join(self.keys)}')

    def __str__(self) -> str:
        return str(self.args[0])


_ESCOPO_GCP = ['https://www.googleapis.com/auth/cloud-platform']


def _caminho_adc() -> str | None:
    """Arquivo de credenciais de aplicação (ADC) já existente: o indicado em ``GOOGLE_APPLICATION_CREDENTIALS`` ou o
    gravado por ``gcloud auth application-default login`` (``CLOUDSDK_CONFIG``, ``%APPDATA%\\gcloud`` ou
    ``~/.config/gcloud``). ``None`` se não houver arquivo."""
    explicito = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')
    if explicito:
        return explicito if os.path.isfile(explicito) else None
    pasta = os.environ.get('CLOUDSDK_CONFIG')
    if not pasta:
        if os.name == 'nt':
            pasta = os.path.join(os.environ.get('APPDATA', ''), 'gcloud')
        else:
            pasta = os.path.join(os.path.expanduser('~'), '.config', 'gcloud')
    caminho = os.path.join(pasta, 'application_default_credentials.json')
    return caminho if os.path.isfile(caminho) else None


def _obter_gcp_access_token() -> str:
    """
    Obtém token de acesso OAuth2 para a API do Google Cloud.

    1. Lê o arquivo ADC já existente (identidade do usuário, não segredos) em Python puro. Não usa
       ``google.auth.default()``: com credencial de usuário ele chama ``gcloud config get project`` só para descobrir
       o projeto padrão, que aqui não serve (o projeto vai explícito na URL), e essa chamada pode travar no Windows.
    2. Sem arquivo ADC: ``google.auth.default()`` (conta de serviço, metadados do GCE etc.).
    3. Último recurso: ``gcloud auth print-access-token``, com tempo-limite.
    """
    try:
        import google.auth
        import google.auth.transport.requests
        caminho = _caminho_adc()
        if caminho:
            credentials, _ = google.auth.load_credentials_from_file(caminho, scopes=_ESCOPO_GCP)
        else:
            credentials, _ = google.auth.default(scopes=_ESCOPO_GCP)
        if not credentials.valid:
            request = google.auth.transport.requests.Request()
            credentials.refresh(request)
        if credentials.token:
            return credentials.token
    except Exception:
        pass

    # Último recurso: gcloud CLI (instalado no PATH oficial), sem shell e sem entrada padrão
    import subprocess
    try:
        token = subprocess.check_output(
            ['gcloud.cmd' if os.name == 'nt' else 'gcloud', 'auth', 'print-access-token'],
            text=True,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).strip()
        if token:
            return token
    except Exception as e:
        raise RuntimeError(
            'Não foi possível obter token de autenticação GCP via ADC nem via gcloud CLI.'
        ) from e

    raise RuntimeError('Token de acesso GCP retornado está vazio.')


def _fetch_payload(project: str, name: str) -> dict[str, Any]:
    """Baixa e decodifica a versão mais recente do segredo JSON via REST HTTPS puro."""
    import base64
    import urllib.request
    import urllib.error

    token = _obter_gcp_access_token()
    url = f'https://secretmanager.googleapis.com/v1/projects/{project}/secrets/{name}/versions/latest:access'
    req = urllib.request.Request(
        url,
        headers={
            'Authorization': f'Bearer {token}',
            'Accept': 'application/json',
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        corpo = e.read().decode('utf-8', errors='replace')
        raise RuntimeError(
            f'Erro HTTP {e.code} ao acessar o cofre Secret Manager "{name}" no projeto "{project}": {corpo[:200]}'
        ) from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f'Falha de rede ao conectar à API do Secret Manager: {e.reason}'
        ) from e

    try:
        raw_b64 = data['payload']['data']
        payload_bytes = base64.b64decode(raw_b64)
        secret_dict = json.loads(payload_bytes.decode('utf-8'))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
        # ``from None``: o JSONDecodeError guarda o documento inteiro (o segredo).
        raise ValueError('O segredo não contém JSON válido em UTF-8.') from None

    if not isinstance(secret_dict, dict):
        raise ValueError('O segredo deve conter um objeto JSON (chave -> valor).')

    return secret_dict


def _config() -> tuple[str, str] | None:
    project = os.environ.get(ENV_PROJECT)
    if not project:
        return None
    return project, os.environ.get(ENV_SECRET_NAME) or DEFAULT_SECRET_NAME


def load_payload(refresh: bool = False) -> dict[str, Any]:
    """Cópia do conteúdo completo do cofre (cache por processo). Prefira ``get_secrets``."""
    cfg = _config()
    if cfg is None:
        raise SecretsNotConfigured(
            f'Defina a variável de ambiente {ENV_PROJECT} (id do projeto Google Cloud) '
            f'e, se necessário, {ENV_SECRET_NAME}.')
    with _lock:
        if refresh or cfg not in _cache:
            _cache[cfg] = _fetch_payload(*cfg)
        return copy.deepcopy(_cache[cfg])


def clear_cache() -> None:
    """Descarta o conteúdo em memória (o próximo acesso baixa de novo)."""
    with _lock:
        _cache.clear()


def get_secrets(*keys: str, default: Any = _MISSING) -> dict[str, Any]:
    """
    Devolve ``{chave: valor}`` para as chaves pedidas.

    Ordem: variável de ambiente com o mesmo nome; depois o cofre. Se alguma chave
    não for encontrada e não houver ``default``, levanta ``SecretNotFound`` listando
    todos os nomes ausentes. Se o cofre não estiver configurado, levanta
    ``SecretsNotConfigured`` (a menos que haja ``default``).
    """
    result: dict[str, Any] = {}
    pending = []
    for key in keys:
        if key in os.environ:
            result[key] = os.environ[key]
        else:
            pending.append(key)

    if pending:
        try:
            payload = load_payload()
        except SecretsNotConfigured:
            if default is _MISSING:
                raise
            payload = {}
        missing = []
        for key in pending:
            if key in payload:
                result[key] = payload[key]
            elif default is not _MISSING:
                result[key] = default
            else:
                missing.append(key)
        if missing:
            raise SecretNotFound(missing)
    return {key: result[key] for key in keys}


def get_secret(key: str, default: Any = _MISSING) -> Any:
    """Valor de uma chave (ver ``get_secrets``)."""
    return get_secrets(key, default=default)[key]


def load_env(*keys: str, override: bool = False) -> dict[str, Any]:
    """
    Copia as chaves para ``os.environ`` (migração de código que usa ``os.getenv``).

    Só aceita valores em texto; por padrão não sobrescreve variáveis já definidas.
    """
    values = get_secrets(*keys)
    for key, value in values.items():
        if not isinstance(value, str):
            raise TypeError(f'O segredo "{key}" não é texto; use get_secret().')
        if override or key not in os.environ:
            os.environ[key] = value
    return values
