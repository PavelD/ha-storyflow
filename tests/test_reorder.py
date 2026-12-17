"""Tests for task reordering (move up/down) in StoryFlow."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.storyflow.button import MoveTaskButton
from custom_components.storyflow.config_flow import _parse_tasks_raw
from custom_components.storyflow.const import DOMAIN
from custom_components.storyflow.reorder import (
    async_move_task,
    async_normalize_order,
    get_selected_task_id,
    get_story_task_entities,
)
from custom_components.storyflow.select import MoveTaskSelect
from custom_components.storyflow.task_entity import TaskEntity


from custom_components.storyflow.storage_handler import NO_SAVE  # noqa: E402


def _story():
    return {
        "tasks": [
            {"id": "a", "title": "A", "order": 0},
            {"id": "b", "title": "B", "order": 1},
            {"id": "c", "title": "C", "order": 2},
        ]
    }


def _hass(storage):
    hass = MagicMock()
    hass.data = {DOMAIN: {"task_entities": {}, "entries": {}}}
    for idx, tid in enumerate("abc"):
        hass.data[DOMAIN]["task_entities"][("s1", tid)] = TaskEntity(
            "s1", tid, tid.upper(), "", storage, order=idx, story_name="S"
        )
    return hass


def _storage(story):
    storage = AsyncMock()
    storage.load_story = AsyncMock(return_value=story)
    storage.save_story = AsyncMock()

    async def _mutate(story_id, mutator):
        if not story:
            raise ValueError(f"Story '{story_id}' not found")
        result = mutator(story)
        if result is NO_SAVE:
            return None
        await storage.save_story(story_id, story)
        return result

    storage.async_mutate_story = AsyncMock(side_effect=_mutate)
    return storage


def test_parse_tasks_raw_sets_order():
    tasks = _parse_tasks_raw("One\nTwo: desc\n\nThree")
    assert [t["order"] for t in tasks] == [0, 1, 2]


def test_task_name_has_position_prefix():
    entity = TaskEntity("s1", "a", "Drain", "", MagicMock(), order=2, story_name="S")
    assert entity.name == "S: 03 Drain"


@pytest.mark.asyncio
async def test_move_down_swaps_and_persists():
    story = _story()
    storage = _storage(story)
    hass = _hass(storage)

    moved = await async_move_task(hass, storage, "s1", "a", 1)

    assert moved is True
    saved = storage.save_story.call_args[0][1]["tasks"]
    assert [t["id"] for t in saved] == ["b", "a", "c"]
    assert [t["order"] for t in saved] == [0, 1, 2]
    assert [e.task_id for e in get_story_task_entities(hass, "s1")] == ["b", "a", "c"]


def test_same_task_id_in_two_stories_keeps_both_entities():
    storage = _storage(_story())
    hass = _hass(storage)
    # A second story reuses task id "a"
    hass.data[DOMAIN]["task_entities"][("s2", "a")] = TaskEntity(
        "s2", "a", "A2", "", storage, order=0, story_name="S2"
    )

    assert [e.story_id for e in get_story_task_entities(hass, "s2")] == ["s2"]
    assert [e.task_id for e in get_story_task_entities(hass, "s1")] == ["a", "b", "c"]
    assert len(hass.data[DOMAIN]["task_entities"]) == 4


@pytest.mark.asyncio
async def test_move_up_at_top_is_noop():
    storage = _storage(_story())
    hass = _hass(storage)

    assert await async_move_task(hass, storage, "s1", "a", -1) is False
    storage.save_story.assert_not_called()


@pytest.mark.asyncio
async def test_move_unknown_task_raises():
    storage = _storage(_story())
    with pytest.raises(ValueError):
        await async_move_task(_hass(storage), storage, "s1", "zzz", 1)


@pytest.mark.asyncio
async def test_normalize_order_closes_gaps_after_delete():
    story = {
        "tasks": [
            {"id": "a", "title": "A", "order": 0},
            {"id": "c", "title": "C", "order": 2},
            {"id": "d", "title": "D", "order": 3},
        ]
    }
    storage = _storage(story)
    hass = _hass(storage)

    await async_normalize_order(hass, storage, "s1")

    saved = storage.save_story.call_args[0][1]["tasks"]
    assert [t["order"] for t in saved] == [0, 1, 2]
    assert [t["id"] for t in saved] == ["a", "c", "d"]
    assert hass.data[DOMAIN]["task_entities"][("s1", "c")].order == 1


@pytest.mark.asyncio
async def test_normalize_order_noop_when_already_contiguous():
    storage = _storage(_story())
    hass = _hass(storage)

    await async_normalize_order(hass, storage, "s1")

    storage.save_story.assert_not_called()


@pytest.mark.asyncio
async def test_add_task_normalizes_order_with_gaps():
    from custom_components.storyflow.story_manager import StoryManager

    storage = _storage(
        {
            "title": "S",
            "tasks": [
                {"id": "s_task_0", "title": "A", "order": 0},
                {"id": "s_task_3", "title": "D", "order": 3},
            ],
        }
    )
    storage.async_story_exists = AsyncMock(return_value=True)

    result = await StoryManager(storage, MagicMock()).async_add_task(
        story_id="s", title="New"
    )

    # Appended after the gap, then orders are normalized to 0..n-1
    assert result["order"] == 2


@pytest.mark.asyncio
async def test_selector_and_buttons():
    storage = _storage(_story())
    hass = _hass(storage)

    selector = MoveTaskSelect("s1", "S")
    selector.hass = hass
    selector.async_write_ha_state = MagicMock()
    assert selector.options == ["01. A", "02. B", "03. C"]
    assert get_selected_task_id(hass, "s1") == "a"

    await selector.async_select_option("02. B")
    assert get_selected_task_id(hass, "s1") == "b"

    button = MoveTaskButton("s1", "S", storage, "up")
    button.hass = hass
    await button.async_press()
    saved = storage.save_story.call_args[0][1]["tasks"]
    assert [t["id"] for t in saved] == ["b", "a", "c"]
