# Handoff — acs_toolbox

## Token do cofre sem depender do gcloud (17/12/2026)
- **Sintoma:** leitura de segredos travava de forma intermitente (minutos) nos scripts Python.
- **Causa:** `google.auth.default()`, com credencial de usuário, chama `gcloud.cmd config get project`; o gcloud dispara um processo filho de métricas de uso que segura a saída aberta enquanto a rede não responde.
- **Correção 1 (máquina):** `gcloud config set disable_usage_reporting true` — feito no PC do CNPq em 17/12/2026; **falta rodar no notebook** (a config do gcloud não sincroniza).
- **Correção 2 (código, `segredos._obter_gcp_access_token`):** lê o arquivo ADC já existente com `google.auth.load_credentials_from_file` (sem consultar projeto, que não é usado: o projeto vai explícito na URL); sem arquivo ADC, `google.auth.default()`; último recurso `gcloud auth print-access-token` sem shell, sem stdin e com timeout. Nenhum segredo local novo: o ADC é só a identidade do usuário.
- **Verificação:** leitura real do cofre pelo `dcti_acompanhamento` em 3,6 s, sem nenhuma invocação do gcloud (logs em `E:\Programas\gcloud-config\logs`); `tests/test_segredos.py` com 2 testes novos (12 passed).

- **Estado na migracao:** Ativo (migrado em 28/11/2026 na reestruturacao de `E:\Projetos`)
- **Pendencias imediatas:** Validar `.venv` (`uv sync` se aplicavel) e revisar caminhos de scripts no novo diretorio.

## Migracao de Workspace (28/11/2026)
- **Caminho anterior:** `E:\Projetos\Pessoais\acs_toolbox`
- **Novo caminho:** `E:\Projetos\programacao\acs_toolbox`
- **Perfil:** `programacao`
- **Ultimo commit Git registrado:** `ccef112 2026-10-31 16:50:17 -0300 feat(gdrive)!: listagem de pastas pela Drive API; remove o modulo nuvem (Nextcloud)`
- **Comando base de execucao:** `uv run --project "E:\Projetos\programacao\acs_toolbox" python "<script>"`
- **Observacoes:** Biblioteca central do ecossistema; possui pyproject.toml e uv.lock
