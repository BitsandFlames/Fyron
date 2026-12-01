import base64
import json
from unittest.mock import Mock

import pytest

from fyron.llm import LLMAgent
from fyron.llm.agent import LLMRequestError


@pytest.fixture
def images(tmp_path):
    # Two distinct one-pixel binary grayscale images.
    paths = [tmp_path / "baseline.pgm", tmp_path / "followup.pgm"]
    for path, pixel in zip(paths, [0, 255]):
        path.write_bytes(b"P5\n1 1\n255\n" + bytes([pixel]))
    return paths


def mock_agent(provider):
    agent = LLMAgent(provider=provider, api_key="example")
    agent.session.post = Mock()
    agent.session.post.return_value.json.return_value = {
        "output": [{"content": [{"type": "output_text", "text": "answer"}]}],
        "choices": [{"message": {"content": "answer"}}],
        "text": "answer",
    }
    return agent


@pytest.mark.parametrize("provider", ["openai", "anyllm"])
@pytest.mark.parametrize("method,mode", [("prompt", "image"), ("chat", "auto")])
def test_ordered_images(provider, method, mode, images):
    agent = mock_agent(provider)
    assert getattr(agent, method)("Compare", image_paths=images, mode=mode) == "answer"
    agent.session.post.assert_called_once()
    payload = json.loads(agent.session.post.call_args.kwargs["data"])
    urls = ["data:image/pgm;base64," + base64.b64encode(p.read_bytes()).decode() for p in images]
    if provider == "openai":
        assert payload["input"] == [{"role": "user", "content": [
            {"type": "input_text", "text": "Compare"},
            *[{"type": "input_image", "image_url": url} for url in urls],
        ]}]
    else:
        assert payload["messages"] == [{"role": "user", "content": [
            {"type": "text", "text": "Compare"},
            *[{"type": "image_url", "image_url": {"url": url}} for url in urls],
        ]}]


@pytest.mark.parametrize("provider", ["openai", "anyllm", "custom"])
def test_one_image_payload(provider, images):
    agent = mock_agent(provider)
    for options in ({"image_path": str(images[0])}, {"image_paths": images[:1]}):
        assert agent.prompt("Describe", mode="image", **options) == "answer"
    first, second = agent.session.post.call_args_list
    assert first == second
    if provider == "custom":
        payload = json.loads(first.kwargs["data"])
        assert base64.b64decode(payload["image_base64"]) == images[0].read_bytes()


@pytest.mark.parametrize("options", [
    {"image_paths": []}, {"image_paths": "image.png"}, {"image_paths": {"image.png"}},
    {"image_paths": ["https://example.org/a.png"]}, {"image_paths": [42]},
    {"image_paths": ["a"], "mode": "text"}, {"image_paths": ["a"], "mode": "pdf"},
    {"image_paths": ["a"], "file_path": "b"}, {"image_paths": ["a"], "image_path": "b"},
])
def test_invalid_images_do_not_send(options):
    agent = mock_agent("openai")
    with pytest.raises(ValueError):
        agent.prompt("Compare", **({"mode": "image"} | options))
    agent.session.post.assert_not_called()


def test_missing_second_image_and_custom_limit(images, tmp_path):
    agent = mock_agent("anyllm")
    with pytest.raises(LLMRequestError):
        agent.prompt("Compare", mode="image", image_paths=[images[0], tmp_path / "missing.png"])
    agent.session.post.assert_not_called()
    agent = mock_agent("custom")
    with pytest.raises(ValueError, match="only one image"):
        agent.chat("Compare", mode="image", image_paths=images)
    agent.session.post.assert_not_called()
