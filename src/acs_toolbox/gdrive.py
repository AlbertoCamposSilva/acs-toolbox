"""
Módulo de integração com o Google Drive para Desktop e Google Drive API v3.
--------------------------------------------------------------------------
Fornece localização automática de unidades de disco (ex: G:\\Meu Drive no notebook,
J:\\Meu Drive no PC do CNPq), caminhos canônicos para os projetos, cópia segura de arquivos
geração autônoma de links públicos de compartilhamento e listagem de pastas no servidor (para conferir
o que o Drive para Desktop já enviou) via Google Drive API (Service Account).
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

logger = logging.getLogger("acs_toolbox.gdrive")

# Pastas canônicas relativas à raiz do Google Drive
SUBPASTA_CNPQ = "CNPq"
SUBPASTA_APRESENTACOES = "CNPq/Apresentações"
SUBPASTA_BACKUPS_DCTI = "CNPq/Backups/Documentos - DCTI"
SUBPASTA_BACKUP_BD = "CNPq/Backup BD"
SUBPASTA_CENSOS_DGP = "CNPq/Todos_Censos_DGP"

# Letras prováveis de montagem do Google Drive para Desktop no Windows
LETRAS_CANDIDATAS = ("J", "G", "H", "D", "E", "F", "C")


class GDriveErro(Exception):
    """Exceção base para operações com Google Drive."""


class GDriveRaizNaoEncontrada(GDriveErro, FileNotFoundError):
    """Google Drive ('Meu Drive') não encontrado em nenhuma unidade."""


class GDriveNaoEncontrado(GDriveErro, FileNotFoundError):
    """Arquivo ou pasta inexistente no servidor do Google Drive (ou invisível à Service Account)."""


MIME_PASTA = "application/vnd.google-apps.folder"


@dataclass
class ItemDrive:
    """Arquivo ou pasta listado pela Google Drive API."""

    nome: str
    e_pasta: bool
    tamanho: int
    modificado: datetime | None
    md5: str | None
    id: str


def localizar_raiz_drive(subpasta: str = "") -> pathlib.Path:
    """
    Localiza dinamicamente a pasta raiz do Google Drive ('Meu Drive') em qualquer letra de unidade.

    Suporta:
    - Sobrescrita explícita por variável de ambiente ``GDRIVE_ROOT``.
    - Varredura determinística nas unidades comuns (G: no notebook, J: no PC do CNPq, etc.).
    - Criação automática da subpasta se solicitada.
    """
    env_root = os.environ.get("GDRIVE_ROOT")
    if env_root and pathlib.Path(env_root).is_dir():
        raiz = pathlib.Path(env_root)
        if subpasta:
            destino = raiz / subpasta
            destino.mkdir(parents=True, exist_ok=True)
            return destino
        return raiz

    candidatos: list[pathlib.Path] = []
    for letra in LETRAS_CANDIDATAS:
        candidatos.append(pathlib.Path(f"{letra}:\\Meu Drive"))
        candidatos.append(pathlib.Path(f"{letra}:\\My Drive"))
    for raiz in candidatos:
        try:
            if raiz.is_dir():
                destino = raiz / subpasta if subpasta else raiz
                # Se uma subpasta especifica foi solicitada (ex: CNPq/Backup BD), prefere onde ela ja existe
                if subpasta:
                    if destino.exists():
                        return destino
                else:
                    return destino
        except OSError:
            continue

    # Fallback apenas se nao achou onde ja existe: tenta criar na primeira raiz disponivel
    for raiz in candidatos:
        try:
            if raiz.is_dir():
                destino = raiz / subpasta if subpasta else raiz
                destino.mkdir(parents=True, exist_ok=True)
                return destino
        except OSError:
            continue

    raise GDriveRaizNaoEncontrada(
        f"A raiz do Google Drive ('Meu Drive') não foi encontrada em nenhuma unidade ({', '.join(LETRAS_CANDIDATAS)}). "
        "Verifique se o Google Drive para Desktop está em execução ou defina GDRIVE_ROOT."
    )


def obter_pasta_apresentacoes() -> pathlib.Path:
    """Retorna o caminho canônico da pasta de Apresentações no Google Drive (<Drive>\\Meu Drive\\CNPq\\Apresentações)."""
    return localizar_raiz_drive(SUBPASTA_APRESENTACOES)


def obter_pasta_backups_dcti() -> pathlib.Path:
    """Retorna o caminho canônico da pasta de Backups DCTI no Google Drive (<Drive>\\Meu Drive\\CNPq\\Backups\\Documentos - DCTI)."""
    return localizar_raiz_drive(SUBPASTA_BACKUPS_DCTI)


def obter_pasta_backup_bd() -> pathlib.Path:
    """Retorna o caminho canônico da pasta de Backup PITR do PostgreSQL (<Drive>\\Meu Drive\\CNPq\\Backup BD)."""
    return localizar_raiz_drive(SUBPASTA_BACKUP_BD)


def obter_pasta_censos_dgp() -> pathlib.Path:
    """Retorna o caminho canônico dos Censos DGP no Google Drive (<Drive>\\Meu Drive\\CNPq\\Todos_Censos_DGP)."""
    return localizar_raiz_drive(SUBPASTA_CENSOS_DGP)


def mover_para_gdrive(
    origem: pathlib.Path | str,
    destino_dir: pathlib.Path | str,
    substituir: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> pathlib.Path:
    """
    Copia um arquivo local de forma atômica para o Google Drive.

    Grava primeiro como ``.part``, valida tamanho e integridade e substitui via ``os.replace``,
    apagando a origem ao final para evitar sincronizações de arquivos incompletos.
    """
    src = pathlib.Path(origem).resolve()
    dst_dir = pathlib.Path(destino_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)

    if not src.is_file():
        raise FileNotFoundError(f"Arquivo de origem não encontrado: {src}")

    tamanho_origem = src.stat().st_size
    destino_final = dst_dir / src.name
    destino_part = dst_dir / (src.name + ".part")

    if log_cb:
        log_cb(f"Copiando {src.name} ({tamanho_origem / (1024 * 1024):.1f} MB) para {dst_dir}...")

    shutil.copyfile(src, destino_part)

    if destino_part.stat().st_size != tamanho_origem:
        destino_part.unlink(missing_ok=True)
        raise IOError(f"Falha de integridade: tamanho copiado ({destino_part.stat().st_size}) != original ({tamanho_origem})")

    os.replace(destino_part, destino_final)
    src.unlink(missing_ok=True)

    if log_cb:
        log_cb(f"Arquivo entregue com sucesso no Google Drive: {destino_final}")

    return destino_final


class GDriveAPI:
    """
    Cliente para operações com a Google Drive API v3 utilizando Service Account do GCP.
    Usado principalmente para obtenção e geração de links de visualização/download públicos.
    """

    def __init__(self, service_account_info: dict[str, Any] | None = None) -> None:
        if service_account_info:
            self._sa_info = service_account_info
        else:
            from acs_toolbox.segredos import get_secret

            sa = get_secret("GDRIVE_SERVICE_ACCOUNT", default=None)
            if not sa:
                raise GDriveErro(
                    "Credenciais da Service Account do Google Drive não configuradas no cofre (GDRIVE_SERVICE_ACCOUNT)."
                )
            self._sa_info = sa

        self._token: str | None = None
        self._token_expira_em: float = 0.0

    def _obter_token(self) -> str:
        """Gera ou renova o token de acesso OAuth2 da Service Account."""
        agora = time.time()
        if self._token and agora < (self._token_expira_em - 60):
            return self._token

        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_info(
            self._sa_info,
            scopes=["https://www.googleapis.com/auth/drive"],
        )
        req = Request()
        creds.refresh(req)
        if not creds.token:
            raise GDriveErro("Falha ao obter token de acesso da Service Account para o Google Drive.")

        self._token = creds.token
        self._token_expira_em = agora + 3500
        return self._token

    def _requisicao(
        self,
        url: str,
        metodo: str = "GET",
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        timeout: int = 30,
    ) -> dict[str, Any]:
        """Executa chamada HTTPS autenticada à Google Drive API v3."""
        token = self._obter_token()
        hdrs = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "acs-toolbox/gdrive",
        }
        if headers:
            hdrs.update(headers)

        req = urllib.request.Request(url, data=data, headers=hdrs, method=metodo)
        for tentativa in range(1, 4):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                corpo = e.read().decode("utf-8", errors="replace")
                if e.code in (500, 502, 503) and tentativa < 3:
                    time.sleep(1.5 * tentativa)
                    continue
                raise GDriveErro(f"Erro HTTP {e.code} na Google Drive API ({url}): {corpo[:300]}") from e
            except urllib.error.URLError as e:
                if tentativa < 3:
                    time.sleep(1.5 * tentativa)
                    continue
                raise GDriveErro(f"Falha de rede ao conectar à Google Drive API: {e.reason}") from e

        raise GDriveErro(f"Falha definitiva ao executar {metodo} em {url}")

    def buscar_arquivo_por_nome(self, nome_arquivo: str, pasta_id: str | None = None) -> dict[str, Any] | None:
        """Busca um arquivo por nome no Google Drive visível à Service Account."""
        termo = nome_arquivo.replace("'", "\\'")
        query = f"name = '{termo}' and trashed = false"
        if pasta_id:
            query += f" and '{pasta_id}' in parents"

        params = urllib.parse.urlencode({
            "q": query,
            "fields": "files(id, name, mimeType, webViewLink, webContentLink, size, md5Checksum)",
            "pageSize": "5",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        })
        url = f"https://www.googleapis.com/drive/v3/files?{params}"
        res = self._requisicao(url, metodo="GET")
        arquivos = res.get("files", [])
        return arquivos[0] if arquivos else None

    def tornar_publico(self, file_id: str) -> bool:
        """Atribui permissão de visualização para qualquer pessoa com o link ('anyone', role 'reader')."""
        url = f"https://www.googleapis.com/drive/v3/files/{file_id}/permissions?supportsAllDrives=true"
        payload = json.dumps({"role": "reader", "type": "anyone"}).encode("utf-8")
        try:
            self._requisicao(
                url,
                metodo="POST",
                headers={"Content-Type": "application/json"},
                data=payload,
            )
            return True
        except GDriveErro as e:
            if "alreadyExists" in str(e):
                return True
            logger.warning(f"Aviso ao definir permissão pública para {file_id}: {e}")
            return False

    def obter_ou_criar_link_publico(
        self,
        nome_arquivo: str,
        pasta_id: str | None = None,
        retentativas: int = 5,
        espera_seg: float = 2.0,
    ) -> str | None:
        """
        Localiza o arquivo pelo nome, assegura permissão de leitura pública e retorna o link de visualização.

        Se o arquivo tiver acabado de ser copiado localmente, aguarda pequenos intervalos
        para o upload/sincronização do desktop refletir na API.
        """
        for i in range(1, retentativas + 1):
            arq = self.buscar_arquivo_por_nome(nome_arquivo, pasta_id=pasta_id)
            if arq and "id" in arq:
                file_id = arq["id"]
                self.tornar_publico(file_id)
                link = arq.get("webViewLink")
                if not link:
                    link = f"https://drive.google.com/file/d/{file_id}/view?usp=sharing"
                return link
            if i < retentativas:
                time.sleep(espera_seg)

        return None

    def _listar(self, query: str, campos: str) -> list[dict[str, Any]]:
        """Todas as páginas de ``files.list`` para ``query``."""
        itens: list[dict[str, Any]] = []
        pagina: str | None = None
        while True:
            params = {
                "q": query,
                "fields": f"nextPageToken, files({campos})",
                "pageSize": "1000",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if pagina:
                params["pageToken"] = pagina
            res = self._requisicao(f"https://www.googleapis.com/drive/v3/files?{urllib.parse.urlencode(params)}")
            itens += res.get("files", [])
            pagina = res.get("nextPageToken")
            if not pagina:
                return itens

    def localizar_pasta(self, caminho: str) -> str | None:
        """ID da pasta em ``caminho`` ("Backup BD/base/20261030_111708"), ou None se não existir.

        A Service Account não enxerga o "Meu Drive" do usuário: o primeiro componente é uma pasta
        compartilhada com ela (buscada pelo nome); os demais são descidos pelo pai.
        """
        partes = [p for p in caminho.replace("\\", "/").split("/") if p]
        if not partes:
            raise GDriveErro("Caminho vazio.")
        pasta_id: str | None = None
        for parte in partes:
            termo = parte.replace("\\", "\\\\").replace("'", "\\'")
            query = f"name = '{termo}' and mimeType = '{MIME_PASTA}' and trashed = false"
            if pasta_id:
                query += f" and '{pasta_id}' in parents"
            achadas = self._listar(query, "id, name")
            if not achadas:
                return None
            if len(achadas) > 1 and pasta_id is None:
                raise GDriveErro(f"Há {len(achadas)} pastas '{parte}' visíveis à Service Account; compartilhe só uma.")
            pasta_id = achadas[0]["id"]
        return pasta_id

    def listar_pasta(self, caminho: str) -> list[ItemDrive]:
        """Conteúdo (não recursivo) da pasta em ``caminho``; levanta ``GDriveNaoEncontrado`` se ela não existir."""
        pasta_id = self.localizar_pasta(caminho)
        if pasta_id is None:
            raise GDriveNaoEncontrado(f"Pasta não encontrada no Google Drive (ou não compartilhada com a Service Account): {caminho}")
        itens = self._listar(f"'{pasta_id}' in parents and trashed = false", "id, name, mimeType, size, modifiedTime, md5Checksum")
        return [
            ItemDrive(
                nome=i["name"],
                e_pasta=i.get("mimeType") == MIME_PASTA,
                tamanho=int(i.get("size") or 0),
                modificado=datetime.fromisoformat(i["modifiedTime"].replace("Z", "+00:00")) if i.get("modifiedTime") else None,
                md5=i.get("md5Checksum"),
                id=i["id"],
            )
            for i in itens
        ]


def obter_id_pasta_apresentacoes(api: GDriveAPI | None = None) -> str | None:
    """Busca o ID da pasta 'Apresentações' compartilhada no Google Drive."""
    try:
        api = api or GDriveAPI()
        termo = "Apresentações".replace("'", "\\'")
        query = f"name = '{termo}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        params = urllib.parse.urlencode({
            "q": query,
            "fields": "files(id, name)",
            "pageSize": "1",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        })
        url = f"https://www.googleapis.com/drive/v3/files?{params}"
        res = api._requisicao(url, metodo="GET")
        files = res.get("files", [])
        return files[0]["id"] if files else None
    except Exception:
        return None


def criar_link_publico_gdrive(
    nome_arquivo: str,
    pasta_id: str | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> str | None:
    """
    Função de alto nível para gerar link de compartilhamento público de um arquivo no Google Drive.
    Retorna a URL pública (https://drive.google.com/file/d/...) ou None se indisponível.
    """
    try:
        api = GDriveAPI()
        link = api.obter_ou_criar_link_publico(nome_arquivo, pasta_id=pasta_id)
        if link and log_cb:
            log_cb(f"🔗 Link público do Google Drive obtido: {link}")
        return link
    except Exception as exc:
        if log_cb:
            log_cb(f"⚠️ Não foi possível obter o link via Google Drive API: {exc}")
        return None


def obter_link_publico_apresentacao(
    nome_ou_run_id: str,
    retentativas: int = 5,
    espera_seg: float = 3.0,
    log_cb: Callable[[str], None] | None = None,
) -> str | None:
    """
    Localiza uma apresentação ou planilha na pasta compartilhada 'Apresentações',
    assegura permissão de leitura pública e retorna a URL pública de compartilhamento.
    """
    try:
        api = GDriveAPI()
        pasta_id = obter_id_pasta_apresentacoes(api)
        link = api.obter_ou_criar_link_publico(
            nome_ou_run_id,
            pasta_id=pasta_id,
            retentativas=retentativas,
            espera_seg=espera_seg,
        )
        if link and log_cb:
            log_cb(f"🔗 Link público da apresentação obtido: {link}")
        return link
    except Exception as exc:
        if log_cb:
            log_cb(f"⚠️ Erro ao obter link público da apresentação '{nome_ou_run_id}': {exc}")
        return None


def entregar_apresentacao(
    run_id: str,
    pasta_local: pathlib.Path | str | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> str | None:
    """
    Entrega completa e padronizada de uma apresentação no Google Drive:
    1. Garante que os arquivos estão na pasta canônica <Drive>\\Meu Drive\\CNPq\\Apresentações\\<run_id>\\.
    2. Copia a pasta local caso tenha sido gerada em diretório de trabalho temporário.
    3. Aguarda a sincronização do Google Drive para Desktop e gera o link público via API.
    """
    dst_apresentacoes = obter_pasta_apresentacoes()
    destino_run = dst_apresentacoes / run_id

    if pasta_local:
        src = pathlib.Path(pasta_local).resolve()
        dst = destino_run.resolve()
        if src.is_dir() and src != dst:
            if log_cb:
                log_cb(f"Copiando arquivos de '{src}' para o Google Drive ({dst})...")
            shutil.copytree(src, dst, dirs_exist_ok=True)
        elif src.is_file():
            mover_para_gdrive(src, dst_apresentacoes, log_cb=log_cb)

    return obter_link_publico_apresentacao(run_id, log_cb=log_cb)
