"""Ollama request/response checks with deterministic HTTP doubles."""

import importlib
import io
import json

import pytest


class HTTPDouble:
    def __init__(self,*responses):
        self.responses=list(responses)
        self.requests=[]

    def open(self,request,timeout):
        self.requests.append((request,timeout))
        response=self.responses.pop(0)
        if isinstance(response,Exception):
            raise response
        return io.BytesIO(response if isinstance(response,bytes) else json.dumps(response).encode())


LOCAL={"models":[{"name":"synthetic:3b","details":{"format":"gguf"}}]}


def provider(**kwargs):
    return importlib.import_module("notesandtasks.providers").OllamaProvider("synthetic:3b",**kwargs)


def test_native_chat_transport_and_model_configuration():
    message={"role":"assistant","content":"","tool_calls":[{"function":{"name":"list_notes","arguments":{}}}]}
    http=HTTPDouble(LOCAL,{"message":message,"done":True})
    model=provider(opener=http,timeout=12,temperature=0)
    messages=[{"role":"user","content":"List notes"}]
    tools=[{"type":"function","function":{"name":"list_notes","parameters":{"type":"object"}}}]
    assert model.complete(messages,tools)==message
    request,timeout=http.requests[-1]
    assert request.full_url=="http://127.0.0.1:11434/api/chat" and timeout==12
    assert json.loads(request.data)=={"model":"synthetic:3b","messages":messages,"tools":tools,
                                     "stream":False,"options":{"temperature":0}}


@pytest.mark.parametrize("options",[{"base_url":"https://example.com"},{"base_url":"http://user:secret@127.0.0.1:11434"},
    {"base_url":"http://127.0.0.1:11434/path"},{"timeout":0},{"timeout":float("inf")},{"temperature":float("nan")}])
def test_bad_provider_configuration_is_rejected(options):
    with pytest.raises(ValueError):
        provider(**options)


@pytest.mark.parametrize("entry",[
    {"name":"synthetic:3b","remote_model":"remote"},
    {"name":"synthetic:3b","remote_host":"https://ollama.com"},
])
def test_remote_model_alias_rejected_before_prompt_transfer(entry):
    http=HTTPDouble({"models":[entry]})
    with pytest.raises(importlib.import_module("notesandtasks.providers").ProviderError):
        provider(opener=http).complete([{"role":"user","content":"PrivateSentinel"}],[])
    assert len(http.requests)==1 and http.requests[0][0].data is None


@pytest.mark.parametrize("response",[TimeoutError("PrivateSentinel"),b"not-json",{},
    {"message":None},{"message":{"role":"user","content":"bad"}},
    {"error":"PrivateSentinel"}])
def test_transport_and_protocol_failures_are_explicit_and_private(response):
    http=HTTPDouble(LOCAL,response)
    with pytest.raises(importlib.import_module("notesandtasks.providers").ProviderError) as caught:
        provider(opener=http).complete([],[])
    assert "PrivateSentinel" not in str(caught.value)


def test_missing_local_model_is_not_pulled():
    http=HTTPDouble({"models":[]})
    with pytest.raises(importlib.import_module("notesandtasks.providers").ProviderError):
        provider(opener=http).complete([],[])
    assert len(http.requests)==1
