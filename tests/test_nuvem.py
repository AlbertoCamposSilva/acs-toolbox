"""Testes unitários e de integração para acs_toolbox.nuvem."""
from __future__ import annotations

import pathlib
import pytest
from acs_toolbox.nuvem import NuvemCNPq, NuvemAutenticacaoErro, NuvemNaoEncontradoErro


def test_instanciacao_sem_senha(monkeypatch):
    monkeypatch.delenv("NEXTCLOUD_APP_PASSWORD", raising=False)
    monkeypatch.delenv("NEXTCLOUD_PASSWORD", raising=False)
    monkeypatch.setattr("acs_toolbox.nuvem.get_secret", lambda key, default=None: "")
    # Deve falhar com NuvemAutenticacaoErro se não houver senha
    with pytest.raises(NuvemAutenticacaoErro):
        NuvemCNPq(senha="")


def test_normalizar_caminho():
    nuvem = NuvemCNPq(senha="teste_senha", dav_user="teste_user")
    assert nuvem._normalizar_caminho("pasta\\subpasta\\arquivo.txt") == "/pasta/subpasta/arquivo.txt"
    assert nuvem._normalizar_caminho("/pasta/arquivo.txt") == "/pasta/arquivo.txt"
    assert nuvem._normalizar_caminho("arquivo.txt") == "/arquivo.txt"


def test_url_webdav():
    nuvem = NuvemCNPq(url="https://nuvem.cnpq.br", senha="senha", dav_user="usuario_dav")
    url = nuvem._url_webdav("Backups/teste.7z")
    assert url == "https://nuvem.cnpq.br/remote.php/dav/files/usuario_dav/Backups/teste.7z"


@pytest.mark.integration
def test_integracao_nuvem_real(tmp_path):
    """Testa upload simples, link público, integridade e exclusão contra a nuvem real se credenciais existirem."""
    try:
        nuvem = NuvemCNPq()
    except Exception:
        pytest.skip("Credenciais reais da Nuvem CNPq não disponíveis no ambiente de teste.")

    # Cria arquivo de teste local
    teste_local = tmp_path / "teste_acs_toolbox.txt"
    conteudo = b"Conteudo de teste automatizado acs_toolbox.nuvem"
    teste_local.write_bytes(conteudo)

    remoto = f"/teste_temp_acs_toolbox_{teste_local.name}"

    try:
        # 1. Upload
        ok = nuvem.upload_arquivo(teste_local, remoto)
        assert ok is True

        # 2. Existência
        assert nuvem.existe_arquivo(remoto) is True

        # 3. Tamanho
        tam = nuvem.obter_tamanho_remoto(remoto)
        assert tam == len(conteudo)

        # 4. Link público
        link = nuvem.criar_link_publico(remoto)
        assert link is not None
        assert "nuvem.cnpq.br/index.php/s/" in link

        # 5. Listar arquivos na raiz ou na pasta de teste
        itens = nuvem.listar_arquivos("/")
        nome_esperado = f"teste_temp_acs_toolbox_{teste_local.name}"
        assert any(item["nome"] == nome_esperado for item in itens)
    except NuvemErro as e:
        pytest.skip(f"Nuvem CNPq indisponível ou instável ({e})")
    finally:
        # Limpeza
        try:
            nuvem.apagar(remoto)
        except Exception:
            pass
