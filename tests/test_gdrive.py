import os
import pathlib
import pytest
from acs_toolbox.gdrive import (
    localizar_raiz_drive,
    obter_pasta_apresentacoes,
    obter_pasta_backups_dcti,
    obter_pasta_backup_bd,
    obter_pasta_censos_dgp,
    mover_para_gdrive,
    GDriveRaizNaoEncontrada,
)


def test_localizar_raiz_drive_com_gdrive_root(tmp_path, monkeypatch):
    fake_root = tmp_path / "Meu Drive"
    fake_root.mkdir(parents=True)
    monkeypatch.setenv("GDRIVE_ROOT", str(fake_root))

    raiz = localizar_raiz_drive()
    assert raiz == fake_root

    sub = localizar_raiz_drive("CNPq/Apresentações")
    assert sub == fake_root / "CNPq" / "Apresentações"
    assert sub.is_dir()


def test_obter_pastas_canonicas(tmp_path, monkeypatch):
    fake_root = tmp_path / "Meu Drive"
    fake_root.mkdir(parents=True)
    monkeypatch.setenv("GDRIVE_ROOT", str(fake_root))

    assert obter_pasta_apresentacoes() == fake_root / "CNPq" / "Apresentações"
    assert obter_pasta_backups_dcti() == fake_root / "CNPq" / "Backups" / "Documentos - DCTI"
    assert obter_pasta_backup_bd() == fake_root / "CNPq" / "Backup BD"
    assert obter_pasta_censos_dgp() == fake_root / "CNPq" / "Todos_Censos_DGP"


def test_localizar_raiz_drive_falha(monkeypatch):
    monkeypatch.setenv("GDRIVE_ROOT", r"Z:\NaoExiste\Meu Drive")
    # Forçar candidatos a não existirem
    monkeypatch.setattr("acs_toolbox.gdrive.LETRAS_CANDIDATAS", ("X", "Y", "Z"))
    with pytest.raises(GDriveRaizNaoEncontrada):
        localizar_raiz_drive()


def test_mover_para_gdrive(tmp_path):
    origem_dir = tmp_path / "origem"
    origem_dir.mkdir()
    destino_dir = tmp_path / "destino"

    arquivo_teste = origem_dir / "teste.zip"
    arquivo_teste.write_bytes(b"conteudo de teste compactado")

    final = mover_para_gdrive(arquivo_teste, destino_dir)

    assert final.exists()
    assert final.parent == destino_dir
    assert final.read_bytes() == b"conteudo de teste compactado"
    assert not arquivo_teste.exists()
