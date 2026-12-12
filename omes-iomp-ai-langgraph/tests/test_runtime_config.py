from app.runtime_config import apply_runtime, merge_ai_config


def test_merge_ignores_database_fields(ai_settings):
    settings = ai_settings(chat_model="file-model", top_k=5, score_min=0.35)
    embed_changed, chat_changed = merge_ai_config(settings, {
        "dbHost": "10.0.0.8:5432",
        "db_schema": "stolen",
        "aiDbName": "other",
        "dbPassword": "secret",
        "ollamaChatModel": "page-model",
        "topK": 8,
        "scoreMin": 2,
        "ollamaBaseUrl": "  ",
    })
    assert settings.db_host == "127.0.0.1:1"
    assert settings.db_schema == "omes"
    assert settings.ai_db_name == "omes_ai"
    assert settings.db_password == "postgres"
    assert settings.chat_model == "page-model"
    assert settings.top_k == 8
    assert settings.score_min == 0.35
    assert settings.base_url == "http://127.0.0.1:9/v1"
    assert chat_changed
    assert not embed_changed


def test_unreachable_business_db_keeps_file_values(ai_settings):
    settings = ai_settings(chat_model="file-model")
    viewed = apply_runtime(settings)
    assert viewed["ollamaChatModel"] == "file-model"
    assert "dbHost" not in viewed
