from app.services.quote_enrich_service import enrich_quote, normalize_enrichment


def test_normalize_enrichment_limits_points_to_three():
    result = normalize_enrichment(
        {
            "translation": "翻译",
            "explanation": "释义",
            "exam_points": ["基层治理", "法治建设", "忠诚担当", "多余"],
        }
    )
    assert result["exam_points"] == ["基层治理", "法治建设", "忠诚担当"]


def test_enrich_quote_parses_structured_json():
    result = enrich_quote(
        "桃李不言，下自成蹊。",
        "史记",
        client=lambda _prompt: (
            '```json\n{"translation":"桃树李树不会说话，却因花果吸引人而走出小路。",'
            '"explanation":"比喻以真诚和实绩赢得群众信任。",'
            '"exam_points":"群众工作,担当作为,基层治理"}\n```'
        ),
    )
    assert result["translation"].startswith("桃树")
    assert result["exam_points"] == ["群众工作", "担当作为", "基层治理"]
