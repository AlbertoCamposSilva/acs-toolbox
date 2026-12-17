"""Resolução centralizada de modelos de LLM e embeddings via variáveis de ambiente.

Níveis suportados:
- ``barato``        -> ``LLM_MODELO_BARATO`` (padrão: ``gemini-3.5-flash-lite``)
- ``basico``        -> ``LLM_MODELO_BASICO`` (padrão: ``gemini-4-hydrogen``)
- ``intermediario`` -> ``LLM_MODELO_INTERMEDIARIO`` (padrão: ``gemini-4-neon``)
- ``melhor``        -> ``LLM_MODELO_MELHOR`` (padrão: ``gemini-4-carbon``)
- ``embedding``     -> ``LLM_MODELO_EMBEDDING`` (padrão: ``BAAI/bge-m3``)
"""

from __future__ import annotations

import os

ENV_LLM_BARATO = "LLM_MODELO_BARATO"
ENV_LLM_BASICO = "LLM_MODELO_BASICO"
ENV_LLM_INTERMEDIARIO = "LLM_MODELO_INTERMEDIARIO"
ENV_LLM_MELHOR = "LLM_MODELO_MELHOR"
ENV_LLM_EMBEDDING = "LLM_MODELO_EMBEDDING"

DEFAULT_LLM_BARATO = "gemini-3.5-flash-lite"
DEFAULT_LLM_BASICO = "gemini-4-hydrogen"
DEFAULT_LLM_INTERMEDIARIO = "gemini-4-neon"
DEFAULT_LLM_MELHOR = "gemini-4-carbon"
DEFAULT_LLM_EMBEDDING = "BAAI/bge-m3"

_NIVEIS: dict[str, tuple[str, str]] = {
    "barato": (ENV_LLM_BARATO, DEFAULT_LLM_BARATO),
    "basico": (ENV_LLM_BASICO, DEFAULT_LLM_BASICO),
    "básico": (ENV_LLM_BASICO, DEFAULT_LLM_BASICO),
    "intermediario": (ENV_LLM_INTERMEDIARIO, DEFAULT_LLM_INTERMEDIARIO),
    "intermediário": (ENV_LLM_INTERMEDIARIO, DEFAULT_LLM_INTERMEDIARIO),
    "melhor": (ENV_LLM_MELHOR, DEFAULT_LLM_MELHOR),
}


def modelo_barato() -> str:
    """Retorna o modelo configurado para o nível barato."""
    return os.environ.get(ENV_LLM_BARATO) or DEFAULT_LLM_BARATO


def modelo_basico() -> str:
    """Retorna o modelo configurado para o nível básico."""
    return os.environ.get(ENV_LLM_BASICO) or DEFAULT_LLM_BASICO


def modelo_intermediario() -> str:
    """Retorna o modelo configurado para o nível intermediário."""
    return os.environ.get(ENV_LLM_INTERMEDIARIO) or DEFAULT_LLM_INTERMEDIARIO


def modelo_melhor() -> str:
    """Retorna o modelo configurado para o nível melhor."""
    return os.environ.get(ENV_LLM_MELHOR) or DEFAULT_LLM_MELHOR


def modelo_embedding() -> str:
    """Retorna o modelo de embedding local configurado."""
    return os.environ.get(ENV_LLM_EMBEDDING) or DEFAULT_LLM_EMBEDDING


def obter_modelo_llm(nivel_ou_nome: str) -> str:
    """Resolve um nível ('barato', 'basico', 'intermediario', 'melhor') ou retorna o ID limpo."""
    chave = (nivel_ou_nome or "").strip().lower()
    if chave in _NIVEIS:
        env_var, default = _NIVEIS[chave]
        return os.environ.get(env_var) or default
    limpo = (nivel_ou_nome or "").strip()
    if limpo.startswith("google/"):
        return limpo.split("/", 1)[1]
    return limpo
