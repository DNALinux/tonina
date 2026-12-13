import asyncio

from apps.agent.hermes import HermesError


class FakeHermesClient:
    def __init__(self, tokens=None, usage=None, error=None):
        self.tokens = tokens if tokens is not None else ["Hello", " ", "world"]
        self.usage = usage or {
            "prompt_tokens": 1,
            "completion_tokens": 3,
            "total_tokens": 4,
        }
        self.error = error

    async def stream_chat(self, messages, session_id):
        for token in self.tokens:
            yield {"event": "delta", "text": token}
        if self.error:
            raise self.error
        yield {"event": "usage", "usage": self.usage}


class BlockingHermesClient:
    async def stream_chat(self, messages, session_id):
        yield {"event": "delta", "text": "partial"}
        await asyncio.sleep(3600)


def fake_factory(**client_kwargs):
    def factory(*args, **kwargs):
        return FakeHermesClient(**client_kwargs)

    return factory


def error_factory():
    return fake_factory(error=HermesError("upstream exploded"))
