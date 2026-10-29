from unittest.mock import patch, MagicMock
from acs_toolbox.notificacoes import enviar_notificacao_teams


def test_enviar_notificacao_teams_sem_url():
    with patch("acs_toolbox.notificacoes.get_secret", return_value=None):
        assert enviar_notificacao_teams() is False


def test_enviar_notificacao_teams_sucesso():
    with patch("acs_toolbox.notificacoes.get_secret", return_value="https://webhook.fake/teams"), \
         patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 202
        mock_post.return_value = mock_resp

        res = enviar_notificacao_teams(
            destinatario="alberto.silva@cnpq.br",
            titulo="Teste",
            mensagem="Corpo do teste",
            codigo="detalhes 123",
        )
        assert res is True
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert kwargs["json"]["destinatario"] == "alberto.silva@cnpq.br"
        assert kwargs["json"]["titulo"] == "Teste"
