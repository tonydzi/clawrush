"""Тесты чистых функций quality/agent_eval.py (эвал качества ответов агента с графом и без).

Machine: MacStudioM4 · тесты писал Codex (gpt-6.1-sol), автор кода Claude Opus 5.5 · 2026-12-08.
Что защищают: parse() достаёт последний JSON с ответами из болтовни модели; correct() не засчитывает
«?», пустое и слишком короткие ответы, а R2 принимает и полный путь, и имя файла; prompt() маскирует
префиксы токенов и кладёт блок «Граф ссылок» только в режиме B. Сеть, модели и граф не трогают.
Мутанты 08.12: short_ok и mask_off краснеют; qmark_counts и r2_no_basename равносильны (их ловят
соседние ветки: norm("?") пустой, endswith покрывает имя файла).
"""
import json
import sys, os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'quality'))
import agent_eval as e


@pytest.mark.parametrize("key", ["R1-1", "R2-2", "F-3"])
def test_parse_uses_last_answer_object(key):
    """
import json
Защищает выбор последнего JSON с ключом вопроса среди мусора и других объектов."""
    output = (
        'Старый ответ: {"R1-0": "A"}\n'
        '```json\n{"' + key + '": "итог"}\n```\n'
        'Повреждённый объект: {"F-9": }\n'
        'Служебные данные: {"status": "ok"}'
    )

    assert e.parse(output) == {key: "итог"}


def test_parse_finds_answer_inside_wrapper():
    """Защищает извлечение вложенного ответа с кавычками и переводом строки в тексте."""
    output = r'Начало {"result": {"F-4": "строка \"один\"\nстрока два"}} конец'

    assert e.parse(output) == {"F-4": 'строка "один"\nстрока два'}


@pytest.mark.parametrize(
    "output",
    ["", "Ответа нет", '{"R1-": "A", "other": "B"}'],
)
def test_parse_returns_empty_dict_without_answers(output):
    """Защищает пустой результат при отсутствии JSON с ключом вопроса."""
    assert e.parse(output) == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" \tПлан_ПРОЕКТА, № 7.MD\n", "планпроекта7"),
        (" $1,250.50 ", "125050"),
        ("alpha.md.backup", "alphamdbackup"),
        (" --_?! ", ""),
        (42, "42"),
    ],
)
def test_norm(value, expected):
    """Защищает приведение регистра, удаление пробелов, пунктуации и конечного .md."""
    assert e.norm(value) == expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("B", True),
        (" b ", True),
        ("A", False),
        ("?", False),
        ("", False),
        (" \t\n", False),
    ],
)
def test_correct_r1(answer, expected):
    """Защищает зачёт правильной буквы в любом регистре и отказ для пропусков."""
    question = {"fam": "R1", "truth": ["B"]}

    assert e.correct(question, answer) is expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Проекты/Черновики/Общий мост", True),
        ("Проекты/Черновики/Общий мост.md", True),
        ("Общий мост", True),
        ("Общий мост.md", True),
        ("Проекты/Черновики/Чужая заметка.md", False),
    ],
)
def test_correct_r2(answer, expected):
    """Защищает зачёт пути и имени нужной заметки с .md или без него."""
    question = {"fam": "R2", "truth": ["Проекты/Черновики/Общий мост"]}

    assert e.correct(question, answer) is expected


@pytest.mark.parametrize(
    ("truth", "answer", "expected"),
    [
        ("Северный мост", "Ответ: СЕВЕРНЫЙ-МОСТ.", True),
        ("1250", "Сумма составила $1,250.", True),
        ("$1,250", "1250", True),
        ("Северный мост", "мост", False),  # 4 из 12 знаков: меньше половины пропуска (правка 09.12)
        ("Северный мост", "северный", True),
        ("Северный мост", "м", False),
        ("Северный мост", "м.о", False),
        ("Северный мост", "тоннель", False),
    ],
)
def test_correct_f(truth, answer, expected):
    """Защищает зачёт после нормализации и порог в три символа для обратного вхождения."""
    question = {"fam": "F", "truth": [truth]}

    assert e.correct(question, answer) is expected


@pytest.mark.parametrize("mode", ["A", "B"])
def test_prompt_redacts_token_suffixes_and_controls_graph_block(mode):
    """Защищает маскировку хвостов токенов и показ блока графа только в режиме B."""
    batch = [
        {
            "id": "F-1",
            "q": "Как называется заметка?",
            "A": [("папка/заметка", "Заметка", "Примеры sk-ant-demo_123 и ghp_demo456.")],
            "B_graph": {"соседи": ["папка/сосед ghp_graph789"]},
        }
    ]

    result = e.prompt(batch, mode)

    assert "sk-ant-[redacted]" in result
    assert "ghp_[redacted]" in result
    assert "demo_123" not in result
    assert "demo456" not in result
    assert "graph789" not in result
    assert "Поиск:\n" in result
    assert ("Граф ссылок:\n" in result) is (mode == "B")
    assert ("папка/сосед ghp_[redacted]" in result) is (mode == "B")

def test_score_missing_batch_does_not_count_as_error(tmp_path, monkeypatch):
    """Защищает от зачёта пропавшего пакета A как двух ошибок модели."""
    import json

    questions = [
        {"id": "R1-0", "fam": "R1", "truth": ["A"], "q": "x"},
        {"id": "R1-1", "fam": "R1", "truth": ["A"], "q": "x"},
    ]
    qfile = tmp_path / "questions.json"
    qfile.write_text(json.dumps(questions), encoding="utf-8")
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "m-B-0.txt").write_text(
        json.dumps({"R1-0": "A", "R1-1": "A"}), encoding="utf-8"
    )

    monkeypatch.setattr(e, "QFILE", str(qfile))
    monkeypatch.setattr(e, "RAW", str(raw))
    monkeypatch.setattr(e, "HERE", str(tmp_path))
    monkeypatch.setattr(e, "MODELS", {"m": None})
    monkeypatch.setattr(e, "BATCH", 25)

    result = e.score()

    assert result["models"]["m"]["R1"]["paired"] == 0
    sign = result["per_question_sign_test"]
    # Текущий score() пропускает R1 целиком, когда пар нет.
    assert "R1" in sign, "Для R1 без пар ожидается сводка с нулевыми счётчиками"
    assert sign["R1"]["answer_pairs_fixed"] == 0
    assert sign["R1"]["more_right_with_graph"] == 0


def test_parse_preserves_braces_in_answer():
    """Защищает от потери пакета, если внутри строки ответа есть фигурные скобки."""
    assert e.parse('x {"F-1": "{x}", "R1-0": "A"} y') == {
        "F-1": "{x}",
        "R1-0": "A",
    }


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Ambiguous", False),
        ("Answer: B", False),
        ("A)", True),
        ("А", True),
        ("AB", False),
    ],
)
def test_correct_r1_requires_single_choice(answer, expected):
    """Защищает от зачёта ответа по первой букве и сохраняет поддержку скобки и кириллицы."""
    assert e.correct({"fam": "R1", "truth": ["A"]}, answer) is expected


def test_parse_keeps_sibling_answer_when_object_is_nested():
    """Защищает соседний ответ от потери при разборе вложенного объекта."""
    assert e.parse('{"R1-0":"A","F-1":{"F-1":"B"}}') == {
        "R1-0": "A",
        "F-1": "B",
    }


def test_run_retries_only_incomplete_batch(tmp_path, monkeypatch):
    """Защищает дозапуск неполной пачки и пропуск уже полной."""
    questions = [
        {"id": "R1-0", "fam": "R1"},
        {"id": "R1-1", "fam": "R1"},
    ]
    qfile = tmp_path / "questions.json"
    qfile.write_text(json.dumps(questions), encoding="utf-8")

    raw = tmp_path / "raw"
    raw.mkdir()
    complete = '{"R1-0":"A","R1-1":"B"}'
    (raw / "m-A-0.txt").write_text('{"R1-0":"A"}', encoding="utf-8")
    (raw / "m-B-0.txt").write_text(complete, encoding="utf-8")

    calls = []

    def fake_call(key, prompt_text):
        calls.append((key, prompt_text))
        return complete

    monkeypatch.setattr(e, "QFILE", str(qfile))
    monkeypatch.setattr(e, "RAW", str(raw))
    monkeypatch.setattr(e, "BATCH", 25)
    monkeypatch.setattr(e, "prompt", lambda qs, mode: "p")
    monkeypatch.setattr(e, "call", fake_call)

    e.run("m")

    assert calls == [("m", "p")]
    assert (raw / "m-A-0.txt").read_text(encoding="utf-8") == complete


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("rea/lalpha", False),
        ("real/alpha", True),
        ("alpha", True),
        ("alpha.md", True),
        ("Insights/foo", False),
        ("03-Insights/foo.md", True),
        ("x/alpha", False),
        ("notalpha", False),
    ],
)
def test_correct_r2_matches_whole_path_segments(answer, expected):
    """Защищает совпадение по целым сегментам пути, включая имя файла без .md."""
    question = {"fam": "R2", "truth": ["03-Insights/foo", "real/alpha"]}
    assert e.correct(question, answer) is expected


def test_parse_accepts_numbers_but_rejects_booleans():
    """Защищает преобразование числовых ответов в строки и отбрасывание булевых."""
    assert e.parse('{"F-1": 42, "R1-0": true}') == {"F-1": "42"}


def test_score_ignores_answers_from_other_batches(tmp_path, monkeypatch):
    """Защищает ответы первой пачки от перезаписи чужими ключами из второй."""
    questions = [
        {"id": f"R1-{index}", "fam": "R1", "truth": ["B"], "q": "x"}
        for index in range(2)
    ]
    qfile = tmp_path / "questions.json"
    qfile.write_text(json.dumps(questions), encoding="utf-8")

    monkeypatch.setattr(e, "QFILE", qfile)
    monkeypatch.setattr(e, "RAW", tmp_path)
    monkeypatch.setattr(e, "HERE", tmp_path)
    monkeypatch.setattr(e, "MODELS", {"m": None})
    monkeypatch.setattr(e, "BATCH", 1)

    for mode in ("A", "B"):
        (tmp_path / f"m-{mode}-0.txt").write_text(
            json.dumps({"R1-0": "B"}), encoding="utf-8"
        )
        (tmp_path / f"m-{mode}-1.txt").write_text(
            json.dumps({"R1-1": "B", "R1-0": "A"}), encoding="utf-8"
        )

    result = e.score()

    assert result["models"]["m"]["R1"]["A"] == 2
    assert result["models"]["m"]["R1"]["B"] == 2
    assert result["per_question_sign_test"]["R1"]["answer_pairs_fixed"] == 0


@pytest.mark.parametrize(
    ("truth", "answer", "expected"),
    [
        ("294", "1294", False),
        ("other", "the", False),
        ("nation", "tion", False),
        ("294", "294 заметок", True),
        ("$37,5", "37,5", True),
        ("Северный мост", "северный", True),
        ("99%", "99", True),
        ("DR26-07-05-HUB-04", "26-07-05-HUB-04", False),
    ],
)
def test_correct_f_respects_token_boundaries(truth, answer, expected):
    """Защищает от совпадений внутри слов, чисел и кодов, сохраняя допустимые сокращения."""
    question = {"fam": "F", "truth": [truth]}
    assert e.correct(question, answer) is expected


@pytest.mark.parametrize(
    ("truth", "answer", "expected"),
    [
        ("1.25", "125", False),
        ("$1,250", "1250", True),
        ("$37,5", "37,5", True),
        ("37,5", "37.5", True),
        ("1,250", "1.250", False),
    ],
)
def test_correct_f_numeric_formats(truth, answer, expected):
    """Защищает различие между десятичным разделителем и группировкой тысяч."""
    assert e.correct({"fam": "F", "truth": [truth]}, answer) is expected


def test_score_counts_named_wrong_answers(tmp_path, monkeypatch):
    """Защищает раздельный подсчёт неверных ответов A и B с исключением «?»."""
    qfile = tmp_path / "questions.json"
    questions = [
        {"id": f"R1-{index}", "fam": "R1", "truth": ["B"], "q": "x"}
        for index in range(3)
    ]
    qfile.write_text(json.dumps(questions), encoding="utf-8")
    (tmp_path / "m-A-0.txt").write_text(
        json.dumps({"R1-0": "A", "R1-1": "?", "R1-2": "B"}), encoding="utf-8"
    )
    (tmp_path / "m-B-0.txt").write_text(
        json.dumps({"R1-0": "B", "R1-1": "B", "R1-2": "B"}), encoding="utf-8"
    )

    monkeypatch.setattr(e, "QFILE", qfile)
    monkeypatch.setattr(e, "RAW", tmp_path)
    monkeypatch.setattr(e, "HERE", tmp_path)
    monkeypatch.setattr(e, "MODELS", {"m": None})
    monkeypatch.setattr(e, "BATCH", 25)

    result = e.score()

    assert result["models"]["m"]["R1"]["named_wrong_A"] == 1
    assert result["models"]["m"]["R1"]["named_wrong_B"] == 0
