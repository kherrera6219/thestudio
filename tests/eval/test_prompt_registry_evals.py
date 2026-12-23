"""test_prompt_registry_evals.py — Prompt registry unit tests."""

import pytest

from services.orchestrator.orchestrator.prompt_registry import (
    PromptAsset,
    get,
    list_prompts,
    load_prompt_assets,
    register,
)


class TestPromptAsset:
    def test_sha256_computed(self) -> None:
        asset = PromptAsset(
            prompt_id="test.v1",
            version="1.0.0",
            owner_agent_id="STUDIO-01-PRODUCER",
            template="Hello {name}",
            variables=("name",),
            change_note="test",
            created_at="2026-05-20T00:00:00Z",
        )
        assert len(asset.sha256) == 64  # SHA-256 hex digest

    def test_render_success(self) -> None:
        asset = PromptAsset(
            prompt_id="test.v1",
            version="1.0.0",
            owner_agent_id="STUDIO-01-PRODUCER",
            template="Hello {name}, production: {production}",
            variables=("name", "production"),
            change_note="test",
            created_at="2026-05-20T00:00:00Z",
        )
        result = asset.render(name="Pip", production="Night Fox")
        assert "Pip" in result
        assert "Night Fox" in result

    def test_render_missing_variable_raises(self) -> None:
        asset = PromptAsset(
            prompt_id="test.v1",
            version="1.0.0",
            owner_agent_id="STUDIO-01-PRODUCER",
            template="Hello {name}",
            variables=("name",),
            change_note="test",
            created_at="2026-05-20T00:00:00Z",
        )
        with pytest.raises(ValueError, match="missing required variables"):
            asset.render()  # no name provided


class TestRegistry:
    def test_register_and_get(self) -> None:
        asset = PromptAsset(
            prompt_id="registry_test.v1",
            version="1.0.0",
            owner_agent_id="STUDIO-01-PRODUCER",
            template="test {x}",
            variables=("x",),
            change_note="test",
            created_at="2026-05-20T00:00:00Z",
        )
        register(asset)
        retrieved = get("registry_test.v1")
        assert retrieved.prompt_id == "registry_test.v1"
        assert retrieved.sha256 == asset.sha256

    def test_get_missing_raises_key_error(self) -> None:
        with pytest.raises(KeyError, match="nonexistent_prompt"):
            get("nonexistent_prompt")

    def test_load_prompt_assets_from_disk(self, tmp_path) -> None:
        (tmp_path / "shot_prompt.v1.json").write_text(
            '{"prompt_id": "shot_prompt.v1", "template": "Shot: {action}", '
            '"variables": ["action"], "owner_agent_id": "STUDIO-14-DP"}',
            encoding="utf-8",
        )
        assert load_prompt_assets(tmp_path) == 1
        assert "shot_prompt.v1" in [p["prompt_id"] for p in list_prompts()]
        assert get("shot_prompt.v1").render(action="a fox runs") == "Shot: a fox runs"

    def test_list_prompts_returns_records(self) -> None:
        prompts = list_prompts()
        assert isinstance(prompts, list)
        if prompts:
            record = prompts[0]
            assert "prompt_id" in record
            assert "version" in record
            assert "sha256" in record
