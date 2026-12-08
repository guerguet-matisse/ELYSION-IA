import hashlib
import math
from app.models.entities import EMB_DIM
from app.services.ai.base import AIError
from app.services.search.text import tokenize


class FakeEmbedder:
    name, is_external = "fake", False

    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def embed(self, texts):
        self.calls.append(texts)
        if self.fail:
            raise AIError("embeddings down")
        return [self._v(t) for t in texts]

    @staticmethod
    def _v(t):
        v = [0.0] * EMB_DIM
        for tok in tokenize(t):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % EMB_DIM] += 1
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


class FakeLLM:
    def __init__(self, answer="OK", external=False):
        self.answer, self.is_external, self.name, self.seen = answer, external, "fakellm", []

    def chat(self, messages):
        self.seen.append(messages)
        return self.answer
