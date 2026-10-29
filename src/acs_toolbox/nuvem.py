"""
Módulo de integração com a Nuvem CNPq (Nextcloud) via WebDAV e API OCS.
----------------------------------------------------------------------
Permite o envio de arquivos diretamente para a nuvem sem depender do cliente
desktop Nextcloud nem de sincronização local de arquivos em disco.

Suporta:
- Upload direto de arquivos pequenos com streaming e baixo consumo de memória.
- Upload de arquivos grandes via API Nextcloud Chunking v2 (em blocos de 20 MB).
- Criação e consulta de links de compartilhamento público via API OCS Shares.
- Verificação de existência, integridade (tamanho) e listagem de diretórios via WebDAV.
- Criação recursiva de diretórios (MKCOL) e exclusão remota (DELETE).
"""
from __future__ import annotations

import base64
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

from .segredos import get_secret


class NuvemErro(Exception):
    """Exceção base para operações na Nuvem CNPq."""


class NuvemAutenticacaoErro(NuvemErro):
    """Falha de autenticação (HTTP 401/403)."""


class NuvemNaoEncontradoErro(NuvemErro):
    """Recurso ou arquivo não encontrado (HTTP 404)."""


@dataclass
class ItemNuvem:
    """Representa um item (arquivo ou pasta) retornado por listagem na nuvem."""

    nome: str
    caminho: str
    e_pasta: bool
    tamanho: int
    modificado: datetime | None = None

    def __iter__(self):
        yield self.nome
        yield self.e_pasta
        yield self.tamanho
        yield self.modificado

    def __getitem__(self, item: int | str) -> Any:
        if isinstance(item, int):
            return (self.nome, self.e_pasta, self.tamanho, self.modificado)[item]
        if hasattr(self, item):
            return getattr(self, item)
        raise KeyError(item)


class NuvemCNPq:
    """Cliente para operações na Nuvem Nextcloud do CNPq via WebDAV e OCS API."""

    def __init__(
        self,
        url: str | None = None,
        usuario: str | None = None,
        senha: str | None = None,
        dav_user: str | None = None,
        timeout: int = 60,
    ) -> None:
        """
        Inicializa o cliente da Nuvem CNPq.

        Se as credenciais não forem passadas, busca automaticamente via ``acs_toolbox.segredos``
        ou variáveis de ambiente:
        - URL: ``NEXTCLOUD_URL`` (padrão https://nuvem.cnpq.br)
        - Usuário: ``NEXTCLOUD_USER`` (ex: albertos)
        - Senha: ``NEXTCLOUD_APP_PASSWORD`` ou ``NEXTCLOUD_PASSWORD``
        - Dav User: ``NEXTCLOUD_DAV_USER`` (se não informado, tenta ler de nextcloud.cfg ou usa usuario)
        """
        self.url = (url or get_secret("NEXTCLOUD_URL", default="https://nuvem.cnpq.br")).strip().rstrip("/")
        self.usuario = (usuario or get_secret("NEXTCLOUD_USER", default="albertos")).strip()
        self.senha = (
            senha
            or get_secret("NEXTCLOUD_APP_PASSWORD", default=None)
            or get_secret("NEXTCLOUD_PASSWORD", default="")
        ).strip()

        if not self.senha:
            raise NuvemAutenticacaoErro(
                "Credenciais da Nuvem CNPq incompletas. Defina NEXTCLOUD_APP_PASSWORD no cofre/.env."
            )

        if not dav_user:
            dav_user = get_secret("NEXTCLOUD_DAV_USER", default=None)
            if not dav_user:
                dav_user = self._detectar_dav_user_local() or self.usuario

        self.dav_user = dav_user.strip()
        self.timeout = timeout

        auth_bytes = f"{self.usuario}:{self.senha}".encode("utf-8")
        self._auth_header = "Basic " + base64.b64encode(auth_bytes).decode("ascii")

    def _detectar_dav_user_local(self) -> str | None:
        """Tenta ler o dav_user do arquivo de configuração local do Nextcloud se existir."""
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return None
        cfg_path = pathlib.Path(appdata) / "Nextcloud" / "nextcloud.cfg"
        if not cfg_path.exists():
            return None
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "dav_user=" in line:
                        return line.split("=", 1)[1].strip()
        except OSError:
            pass
        return None

    def _normalizar_caminho(self, caminho: str) -> str:
        """Garante que o caminho remoto inicie com / e utilize barras normais."""
        limpo = caminho.replace("\\", "/").strip()
        if not limpo.startswith("/"):
            limpo = "/" + limpo
        return limpo

    def _url_webdav(self, caminho_remoto: str) -> str:
        """Monta a URL completa WebDAV para um arquivo ou pasta."""
        caminho_limpo = self._normalizar_caminho(caminho_remoto)
        caminho_encoded = urllib.parse.quote(caminho_limpo, safe="/")
        return f"{self.url}/remote.php/dav/files/{self.dav_user}{caminho_encoded}"

    def _requisicao(
        self,
        url: str,
        metodo: str = "GET",
        headers: dict[str, str] | None = None,
        data: bytes | Any = None,
        timeout: int | None = None,
    ) -> urllib.request.urlopen:
        """Executa uma requisição HTTP autenticada."""
        hdrs = {
            "Authorization": self._auth_header,
            "User-Agent": "acs-toolbox/nuvem",
        }
        if headers:
            hdrs.update(headers)

        req = urllib.request.Request(url, data=data, headers=hdrs, method=metodo)
        req_timeout = timeout or self.timeout

        retries = 3
        for tentativa in range(1, retries + 1):
            try:
                return urllib.request.urlopen(req, timeout=req_timeout)
            except urllib.error.HTTPError as e:
                if e.code in (502, 503) and tentativa < retries:
                    time.sleep(1.5 * tentativa)
                    continue
                if e.code in (401, 403):
                    raise NuvemAutenticacaoErro(f"Autenticação recusada pelo servidor ({e.code}): {e.reason}") from e
                if e.code == 404:
                    raise NuvemNaoEncontradoErro(f"Recurso não encontrado ({e.code}): {url}") from e
                raise NuvemErro(f"Erro HTTP {e.code} em {metodo} {url}: {e.reason}") from e
            except urllib.error.URLError as e:
                if tentativa < retries:
                    time.sleep(1.5 * tentativa)
                    continue
                raise NuvemErro(f"Falha de conexão com a Nuvem CNPq: {e.reason}") from e
        raise NuvemErro(f"Falha definitiva ao executar {metodo} em {url}")

    def existe_arquivo(self, caminho_remoto: str) -> bool:
        """Verifica se um arquivo ou pasta existe na nuvem."""
        url = self._url_webdav(caminho_remoto)
        try:
            with self._requisicao(url, metodo="PROPFIND", headers={"Depth": "0"}, timeout=15) as resp:
                return resp.getcode() in (200, 207)
        except NuvemNaoEncontradoErro:
            return False
        except NuvemErro:
            return False

    def listar_diretorio(self, caminho_remoto: str) -> list[ItemNuvem]:
        """
        Lista o conteúdo de uma pasta na nuvem por WebDAV PROPFIND (Depth: 1).
        Retorna lista de ItemNuvem, cada um desempacotável como (nome, e_pasta, tamanho, modificado).
        Não inclui a própria pasta consultada nos resultados.
        """
        caminho_norm = self._normalizar_caminho(caminho_remoto).strip("/")
        url = self._url_webdav(caminho_norm)
        body = (
            b'<?xml version="1.0" encoding="utf-8" ?>\n'
            b'<d:propfind xmlns:d="DAV:">\n'
            b'  <d:prop>\n'
            b'    <d:displayname/>\n'
            b'    <d:getcontentlength/>\n'
            b'    <d:getlastmodified/>\n'
            b'    <d:resourcetype/>\n'
            b'  </d:prop>\n'
            b'</d:propfind>'
        )
        try:
            with self._requisicao(
                url,
                metodo="PROPFIND",
                headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
                data=body,
                timeout=30,
            ) as resp:
                xml_data = resp.read()
        except NuvemNaoEncontradoErro:
            return []

        root = ET.fromstring(xml_data)
        itens: list[ItemNuvem] = []

        for resp_elem in root.findall("{DAV:}response"):
            href_elem = resp_elem.find("{DAV:}href")
            if href_elem is None or not href_elem.text:
                continue
            href = urllib.parse.unquote(href_elem.text).rstrip("/")
            nome = href.split("/")[-1]
            if not nome:
                continue

            href_rel = href.split(f"/remote.php/dav/files/{self.dav_user}")[-1].strip("/")
            if href_rel == caminho_norm:
                continue

            props = resp_elem.find(".//{DAV:}prop")
            if props is None:
                continue

            resourcetype = props.find("{DAV:}resourcetype")
            e_pasta = bool(resourcetype is not None and resourcetype.find("{DAV:}collection") is not None)

            tam_elem = props.find("{DAV:}getcontentlength")
            tamanho = int(tam_elem.text) if (tam_elem is not None and tam_elem.text) else 0

            mod_elem = props.find("{DAV:}getlastmodified")
            modificado: datetime | None = None
            if mod_elem is not None and mod_elem.text:
                try:
                    modificado = parsedate_to_datetime(mod_elem.text)
                except Exception:
                    modificado = None

            caminho_item = f"{caminho_norm}/{nome}" if caminho_norm else nome
            itens.append(
                ItemNuvem(
                    nome=nome,
                    caminho=caminho_item,
                    e_pasta=e_pasta,
                    tamanho=tamanho,
                    modificado=modificado,
                )
            )
        return itens

    def obter_tamanho_remoto(self, caminho_remoto: str) -> int | None:
        """Retorna o tamanho do arquivo remoto em bytes via PROPFIND, ou None se não existir."""
        url = self._url_webdav(caminho_remoto)
        body = (
            b'<?xml version="1.0" encoding="utf-8" ?>\n'
            b'<d:propfind xmlns:d="DAV:">\n'
            b'  <d:prop>\n'
            b'    <d:getcontentlength/>\n'
            b'  </d:prop>\n'
            b'</d:propfind>'
        )
        try:
            with self._requisicao(
                url,
                metodo="PROPFIND",
                headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"},
                data=body,
                timeout=15,
            ) as resp:
                xml_data = resp.read()
                root = ET.fromstring(xml_data)
                for elem in root.iter():
                    if elem.tag.endswith("getcontentlength") and elem.text:
                        return int(elem.text)
                return None
        except (NuvemNaoEncontradoErro, ET.ParseError, ValueError):
            return None

    def criar_diretorio(self, caminho_remoto: str) -> bool:
        """Cria um diretório remoto e todos os intermediários necessários (MKCOL)."""
        caminho_norm = self._normalizar_caminho(caminho_remoto).strip("/")
        if not caminho_norm:
            return True

        partes = caminho_norm.split("/")
        atual = ""
        for p in partes:
            atual += f"/{p}"
            url = self._url_webdav(atual)
            try:
                with self._requisicao(url, metodo="MKCOL", timeout=15) as resp:
                    pass
            except NuvemErro as e:
                # 405 Method Not Allowed significa que o diretório já existe
                if "405" not in str(e):
                    # Testa se já existe
                    if not self.existe_arquivo(atual):
                        raise
        return True

    def apagar(self, caminho_remoto: str) -> bool:
        """Apaga um arquivo ou diretório na nuvem."""
        url = self._url_webdav(caminho_remoto)
        retries = 3
        ultimo_erro = None
        for tentativa in range(1, retries + 1):
            try:
                with self._requisicao(url, metodo="DELETE", timeout=30) as resp:
                    return resp.getcode() in (200, 204)
            except NuvemNaoEncontradoErro:
                return True
            except NuvemErro as e:
                ultimo_erro = e
                if "503" in str(e) and tentativa < retries:
                    time.sleep(2 * tentativa)
                    continue
                raise ultimo_erro
        return False

    def upload_arquivo(
        self,
        caminho_local: pathlib.Path | str,
        caminho_remoto: str,
        chunk_size_mb: int = 20,
        substituir: bool = True,
        progresso_cb: Callable[[int, int], None] | None = None,
    ) -> bool:
        """
        Envia um arquivo local para a nuvem de forma confiável.

        - Se o arquivo for pequeno (<= 20 MB): upload em chamada única PUT.
        - Se o arquivo for grande (> 20 MB): utiliza a API Chunking v2 nativa do Nextcloud.
        """
        local_path = pathlib.Path(caminho_local)
        if not local_path.is_file():
            raise FileNotFoundError(f"Arquivo local não encontrado: {local_path}")

        tamanho_total = local_path.stat().st_size
        caminho_remoto_norm = self._normalizar_caminho(caminho_remoto)

        # Garante diretório pai
        dir_pai = "/".join(caminho_remoto_norm.split("/")[:-1])
        if dir_pai:
            self.criar_diretorio(dir_pai)

        # Upload direto para arquivos pequenos
        limite_chunk = chunk_size_mb * 1024 * 1024
        if tamanho_total <= limite_chunk:
            return self._upload_simples(local_path, caminho_remoto_norm, tamanho_total, progresso_cb)

        # Upload em blocos (Nextcloud Chunking v2)
        return self._upload_chunked_v2(
            local_path, caminho_remoto_norm, tamanho_total, limite_chunk, progresso_cb
        )

    def _upload_simples(
        self,
        local_path: pathlib.Path,
        caminho_remoto: str,
        tamanho_total: int,
        progresso_cb: Callable[[int, int], None] | None,
    ) -> bool:
        """Upload em uma única requisição PUT."""
        url = self._url_webdav(caminho_remoto)
        with open(local_path, "rb") as f:
            dados = f.read()

        with self._requisicao(
            url,
            metodo="PUT",
            headers={"Content-Type": "application/octet-stream", "Content-Length": str(tamanho_total)},
            data=dados,
            timeout=max(self.timeout, 120),
        ) as resp:
            ok = resp.getcode() in (200, 201, 204)

        if ok and progresso_cb:
            progresso_cb(tamanho_total, tamanho_total)
        return ok

    def _upload_chunked_v2(
        self,
        local_path: pathlib.Path,
        caminho_remoto: str,
        tamanho_total: int,
        chunk_size: int,
        progresso_cb: Callable[[int, int], None] | None,
    ) -> bool:
        """Upload utilizando Nextcloud WebDAV Chunking v2 (/remote.php/dav/uploads/{dav_user}/{transfer_id})."""
        import uuid

        transfer_id = f"acs_upload_{uuid.uuid4().hex[:12]}_{int(time.time())}"
        upload_folder_url = f"{self.url}/remote.php/dav/uploads/{self.dav_user}/{transfer_id}"

        # 1. Cria a sessão de upload (MKCOL)
        with self._requisicao(upload_folder_url, metodo="MKCOL", timeout=20) as resp:
            if resp.getcode() not in (201, 200):
                raise NuvemErro(f"Falha ao criar sessão de upload chunked: HTTP {resp.getcode()}")

        enviado = 0
        try:
            with open(local_path, "rb") as f:
                while enviado < tamanho_total:
                    pedaco = f.read(chunk_size)
                    if not pedaco:
                        break
                    tamanho_pedaco = len(pedaco)
                    start = enviado
                    end = enviado + tamanho_pedaco - 1

                    chunk_url = f"{upload_folder_url}/{start:015d}-{end:015d}"

                    # Envio do pedaço com retentativa
                    sucesso_bloco = False
                    ultimo_erro = None
                    for tentativa in range(1, 4):
                        try:
                            with self._requisicao(
                                chunk_url,
                                metodo="PUT",
                                headers={
                                    "Content-Type": "application/octet-stream",
                                    "Content-Length": str(tamanho_pedaco),
                                },
                                data=pedaco,
                                timeout=max(self.timeout, 180),
                            ) as resp:
                                if resp.getcode() in (200, 201, 204):
                                    sucesso_bloco = True
                                    break
                        except NuvemErro as e:
                            ultimo_erro = e
                            time.sleep(2 * tentativa)

                    if not sucesso_bloco:
                        raise NuvemErro(f"Falha ao enviar bloco {start}-{end}: {ultimo_erro}")

                    enviado += tamanho_pedaco
                    if progresso_cb:
                        progresso_cb(enviado, tamanho_total)

            # 2. Consolidação atômica final (MOVE para o destino final)
            destino_final_url = self._url_webdav(caminho_remoto)
            file_source_url = f"{upload_folder_url}/.file"

            with self._requisicao(
                file_source_url,
                metodo="MOVE",
                headers={"Destination": destino_final_url, "Overwrite": "T"},
                timeout=max(self.timeout, 300),
            ) as resp:
                ok = resp.getcode() in (200, 201, 204)

            return ok
        finally:
            # Limpa a pasta temporária de upload se ainda existir
            try:
                self._requisicao(upload_folder_url, metodo="DELETE", timeout=15)
            except Exception:
                pass

    def criar_link_publico(
        self,
        caminho_remoto: str,
        somente_leitura: bool = True,
        senha: str | None = None,
        data_expiracao: str | None = None,
    ) -> str | None:
        """
        Gera um link público de compartilhamento via OCS Share API.

        Retorna a URL pública completa (ex: https://nuvem.cnpq.br/index.php/s/TOKEN)
        ou None em caso de falha.
        """
        caminho_norm = self._normalizar_caminho(caminho_remoto)
        api_url = f"{self.url}/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json"

        # 1. Verifica se já existe um link público para este arquivo
        try:
            params = urllib.parse.urlencode({"path": caminho_norm, "format": "json"})
            url_consulta = f"{self.url}/ocs/v2.php/apps/files_sharing/api/v1/shares?{params}"
            with self._requisicao(
                url_consulta,
                metodo="GET",
                headers={"OCS-APIRequest": "true", "Accept": "application/json"},
                timeout=15,
            ) as resp:
                import json

                res_json = json.loads(resp.read().decode("utf-8"))
                shares = res_json.get("ocs", {}).get("data", [])
                if isinstance(shares, list):
                    for sh in shares:
                        if sh.get("share_type") == 3:  # 3 = Public link
                            url_share = sh.get("url")
                            if url_share:
                                return url_share
        except Exception:
            pass

        # 2. Cria novo compartilhamento público
        payload_dict: dict[str, Any] = {
            "path": caminho_norm,
            "shareType": 3,  # 3 = link público
            "permissions": 1 if somente_leitura else 15,  # 1 = somente leitura
        }
        if senha:
            payload_dict["password"] = senha
        if data_expiracao:
            payload_dict["expireDate"] = data_expiracao

        payload_bytes = urllib.parse.urlencode(payload_dict).encode("utf-8")

        try:
            with self._requisicao(
                api_url,
                metodo="POST",
                headers={
                    "OCS-APIRequest": "true",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                data=payload_bytes,
                timeout=20,
            ) as resp:
                import json

                res_json = json.loads(resp.read().decode("utf-8"))
                meta = res_json.get("ocs", {}).get("meta", {})
                if meta.get("statuscode") in (200, 100):
                    data = res_json.get("ocs", {}).get("data", {})
                    return data.get("url")
                raise NuvemErro(f"Erro OCS ao criar link: {meta.get('statuscode')} - {meta.get('message')}")
        except Exception as e:
            raise NuvemErro(f"Falha ao gerar link público para '{caminho_remoto}': {e}") from e

    def listar_arquivos(self, caminho_remoto: str) -> list[dict[str, Any]]:
        """
        Lista o conteúdo de um diretório remoto via PROPFIND.
        Retorna lista de dicionários com: nome, caminho, eh_diretorio, tamanho, modificado.
        """
        url = self._url_webdav(caminho_remoto)
        body = (
            b'<?xml version="1.0" encoding="utf-8" ?>\n'
            b'<d:propfind xmlns:d="DAV:">\n'
            b'  <d:prop>\n'
            b'    <d:displayname/>\n'
            b'    <d:getcontentlength/>\n'
            b'    <d:getlastmodified/>\n'
            b'    <d:resourcetype/>\n'
            b'  </d:prop>\n'
            b'</d:propfind>'
        )

        with self._requisicao(
            url,
            metodo="PROPFIND",
            headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
            data=body,
            timeout=30,
        ) as resp:
            xml_data = resp.read()

        itens = []
        root = ET.fromstring(xml_data)
        caminho_base_norm = self._normalizar_caminho(caminho_remoto).rstrip("/")

        for resp_elem in root.findall("{DAV:}response"):
            href_elem = resp_elem.find("{DAV:}href")
            if href_elem is None or not href_elem.text:
                continue

            href_path = urllib.parse.unquote(href_elem.text).rstrip("/")
            # Extrai apenas o caminho relativo à raiz da conta
            marcador = f"/remote.php/dav/files/{self.dav_user}"
            if marcador in href_path:
                caminho_rel = href_path.split(marcador, 1)[1]
            else:
                caminho_rel = href_path

            # Ignora o próprio diretório base retornado com Depth: 1
            if caminho_rel.rstrip("/") == caminho_base_norm:
                continue

            propstat = resp_elem.find("{DAV:}propstat")
            if propstat is None:
                continue
            prop = propstat.find("{DAV:}prop")
            if prop is None:
                continue

            resourcetype = prop.find("{DAV:}resourcetype")
            eh_dir = resourcetype is not None and resourcetype.find("{DAV:}collection") is not None

            length_elem = prop.find("{DAV:}getcontentlength")
            tamanho = int(length_elem.text) if (length_elem is not None and length_elem.text) else 0

            mod_elem = prop.find("{DAV:}getlastmodified")
            modificado = mod_elem.text if mod_elem is not None else None

            nome = caminho_rel.split("/")[-1]

            itens.append(
                {
                    "nome": nome,
                    "caminho": caminho_rel,
                    "eh_diretorio": eh_dir,
                    "tamanho": tamanho,
                    "modificado": modificado,
                }
            )

        return itens


# Alias para compatibilidade
NextcloudCNPq = NuvemCNPq
