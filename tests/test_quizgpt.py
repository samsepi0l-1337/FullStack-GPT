"""Offline QuizGPT regressions; no Streamlit startup or model/provider calls."""
import ast
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace
import unittest

PAGE = Path(__file__).resolve().parents[1] / "pages" / "03_QuizGPT.py"


class StubChain:
    def __init__(self):
        self.calls = []

    def __ror__(self, _):
        return self

    def __or__(self, _):
        return self

    def invoke(self, docs):
        result = " | ".join(doc.page_content for doc in docs)
        self.calls.append(result)
        return {"questions": [result]}


def load_functions():
    # Load actual parser and cache functions without constructing a paid model.
    selection = {"JsonOutputParser", "format_docs", "run_quiz_chain"}
    tree = ast.parse(PAGE.read_text(encoding="utf-8"))
    tree.body = [node for node in tree.body if getattr(node, "name", None) in selection]
    # The legacy decorator ignores underscore-prefixed arguments as Streamlit does.
    def cache_data(**_):
        def decorate(fn):
            results = {}
            def run(docs, source):
                if source not in results:
                    results[source] = fn(docs, source)
                return results[source]
            return run
        return decorate

    chain = StubChain()
    st = SimpleNamespace(session_state={}, spinner=lambda _: nullcontext(), cache_data=cache_data)
    namespace = {
        "json": json, "re": re, "hashlib": hashlib, "BaseOutputParser": object,
        "st": st, "questions_chain": object(), "formatting_chain": chain,
        "output_parser": object(),
    }
    exec(compile(tree, str(PAGE), "exec"), namespace)
    return namespace, chain, st


class QuizTests(unittest.TestCase):
    def test_preserves_answer_text_inside_raw_and_fenced_json(self):
        functions, _, _ = load_functions()
        parser = functions["JsonOutputParser"]()
        quiz = {"questions": [{"question": "package.json은 무엇인가요?",
                               "answers": [{"answer": "`json.load` and ```", "correct": True}]}]}
        raw = json.dumps(quiz, ensure_ascii=False)
        for payload in (raw, f"```json\n{raw}\n```", f"```\n{raw}\n```"):
            with self.subTest(payload=payload):
                self.assertEqual(parser.parse(payload), quiz)
        with self.assertRaises(json.JSONDecodeError):
            parser.parse("```json\nnot JSON\n```")

    def test_reruns_reuse_only_the_current_source_content(self):
        functions, chain, _ = load_functions()
        run = functions["run_quiz_chain"]
        source = ("File", "notes.txt")
        docs = lambda text: [SimpleNamespace(page_content=text)]
        first = run(docs("Version one"), source)
        self.assertEqual(run(docs("Version one"), source), first)
        self.assertEqual(chain.calls, ["Version one"])
        self.assertEqual(run(docs("Version two"), source), {"questions": ["Version two"]})
        self.assertEqual(chain.calls, ["Version one", "Version two"])

    def test_source_kind_and_session_are_distinct(self):
        functions, chain, st = load_functions()
        run = functions["run_quiz_chain"]
        docs = [SimpleNamespace(page_content="Same body")]
        run(docs, ("File", "same"))
        run(docs, ("Wikipedia Article", "same"))
        self.assertEqual(len(chain.calls), 2)
        st.session_state = {}
        run(docs, ("Wikipedia Article", "same"))
        self.assertEqual(len(chain.calls), 3)
