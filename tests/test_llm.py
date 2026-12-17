from acs_toolbox import llm


def test_defaults(monkeypatch):
    for var in (
        llm.ENV_LLM_BARATO,
        llm.ENV_LLM_BASICO,
        llm.ENV_LLM_INTERMEDIARIO,
        llm.ENV_LLM_MELHOR,
        llm.ENV_LLM_EMBEDDING,
    ):
        monkeypatch.delenv(var, raising=False)

    assert llm.modelo_barato() == "gemini-3.5-flash-lite"
    assert llm.modelo_basico() == "gemini-4-hydrogen"
    assert llm.modelo_intermediario() == "gemini-4-neon"
    assert llm.modelo_melhor() == "gemini-4-carbon"
    assert llm.modelo_embedding() == "BAAI/bge-m3"


def test_obter_modelo_llm_env_override(monkeypatch):
    monkeypatch.setenv(llm.ENV_LLM_BARATO, "gemini-4-lite-test")
    monkeypatch.setenv(llm.ENV_LLM_BASICO, "gemini-4.5-hydrogen")
    monkeypatch.setenv(llm.ENV_LLM_INTERMEDIARIO, "gemini-4.5-neon")
    monkeypatch.setenv(llm.ENV_LLM_MELHOR, "gemini-4.5-carbon")

    assert llm.obter_modelo_llm("barato") == "gemini-4-lite-test"
    assert llm.obter_modelo_llm("básico") == "gemini-4.5-hydrogen"
    assert llm.obter_modelo_llm("intermediário") == "gemini-4.5-neon"
    assert llm.obter_modelo_llm("MELHOR") == "gemini-4.5-carbon"
    assert llm.obter_modelo_llm("google/gemini-4-hydrogen") == "gemini-4-hydrogen"
    assert llm.obter_modelo_llm("gemini-4-argon") == "gemini-4-argon"
