"""Tests for the Storyflow text platform (story description entity)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.storyflow.const import DOMAIN
from custom_components.storyflow.text import (
    MAX_STATE_LENGTH,
    StoryDescriptionEntity,
    async_setup_entry,
)


def _entry(data=None):
    entry = MagicMock()
    entry.entry_id = "test-entry-id"
    entry.data = data or {"story_id": "s1", "story_name": "S One"}
    return entry


def _hass(storage):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entries": {"test-entry-id": {"storage": storage}}}}
    return hass


@pytest.mark.asyncio
async def test_setup_uses_stored_description():
    storage = AsyncMock()
    storage.load_story = AsyncMock(return_value={"description": "From storage"})
    add = MagicMock()

    await async_setup_entry(_hass(storage), _entry(), add)

    entities = add.call_args[0][0]
    assert len(entities) == 1
    assert entities[0].native_value == "From storage"
    assert entities[0].unique_id == f"{DOMAIN}_s1_description"
    assert entities[0].device_info["identifiers"] == {(DOMAIN, "s1")}


@pytest.mark.asyncio
async def test_setup_falls_back_to_entry_data():
    storage = AsyncMock()
    storage.load_story = AsyncMock(return_value=None)
    add = MagicMock()
    entry = _entry(
        {"story_id": "s1", "story_name": "S One", "story_description": "Entry desc"}
    )

    await async_setup_entry(_hass(storage), entry, add)

    assert add.call_args[0][0][0].native_value == "Entry desc"


def test_long_description_truncated_in_state_but_full_in_attributes():
    long_text = "x" * 400
    entity = StoryDescriptionEntity("s1", "S One", long_text, AsyncMock())
    assert len(entity.native_value) == MAX_STATE_LENGTH
    assert entity.extra_state_attributes["description"] == long_text


@pytest.mark.asyncio
async def test_set_value_persists_and_syncs_entry():
    storage = AsyncMock()
    entry = _entry()
    entity = StoryDescriptionEntity("s1", "S One", "old", storage, entry)
    entity.hass = MagicMock()
    entity.async_write_ha_state = MagicMock()

    await entity.async_set_value("  new text  ")

    storage.async_update_story.assert_awaited_once_with(
        "s1", {"description": "new text"}
    )
    assert entity.native_value == "new text"
    entity.hass.config_entries.async_update_entry.assert_called_once()
    call = entity.hass.config_entries.async_update_entry.call_args
    assert call.args[0] is entry
    assert call.kwargs["data"]["story_description"] == "new text"
    entity.async_write_ha_state.assert_called_once()
