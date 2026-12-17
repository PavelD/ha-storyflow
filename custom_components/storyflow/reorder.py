"""Helpers for changing the order of tasks within a story."""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .storage_handler import NO_SAVE
from .task_entity import task_key

_LOGGER = logging.getLogger(__name__)


def get_story_task_entities(hass: HomeAssistant, story_id: str) -> list:
    """Return the TaskEntity objects of a story sorted by their order."""
    entities = [
        e
        for e in hass.data[DOMAIN].get("task_entities", {}).values()
        if e.story_id == story_id
    ]
    return sorted(entities, key=lambda e: (e.order is None, e.order or 0))


def task_label(entity) -> str:
    """Label used for a task in the 'task to move' selector."""
    prefix = f"{(entity.order or 0) + 1:02d}. "
    return f"{prefix}{entity.title}"


def get_selected_task_id(hass: HomeAssistant, story_id: str) -> str | None:
    """Return the task selected in the story's selector (defaults to the first)."""
    selected = hass.data[DOMAIN].get("selected_task", {}).get(story_id)
    entities = get_story_task_entities(hass, story_id)
    if selected and any(e.task_id == selected for e in entities):
        return selected
    return entities[0].task_id if entities else None


async def async_move_task(
    hass: HomeAssistant, storage, story_id: str, task_id: str, delta: int
) -> bool:
    """Move a task ``delta`` positions (-1 = up, +1 = down) and persist it.

    Renumbers every task's ``order`` as 0..n-1, saves it to storage and
    refreshes the task entities (their name carries the position, which is
    what determines the alphabetical order on the device page).

    Returns:
        True if the task moved, False if it is already at the boundary.

    Raises:
        ValueError: If the story or task cannot be found.
    """
    result: dict = {}

    def _apply(story_data: dict):
        tasks = story_data.get("tasks", [])
        ordered = [
            t
            for _, t in sorted(
                enumerate(tasks),
                key=lambda it: (it[1].get("order", it[0]), it[0]),
            )
        ]

        idx = next((i for i, t in enumerate(ordered) if t.get("id") == task_id), None)
        if idx is None:
            raise ValueError(f"Task '{task_id}' not found in story '{story_id}'")

        new_idx = idx + delta
        if new_idx < 0 or new_idx >= len(ordered):
            result["moved"] = False
            return NO_SAVE

        ordered[idx], ordered[new_idx] = ordered[new_idx], ordered[idx]
        for position, task in enumerate(ordered):
            task["order"] = position

        story_data["tasks"] = ordered
        result["ordered"] = ordered
        result["moved"] = True

    # Load, reorder and save atomically so overlapping writes are not lost.
    await storage.async_mutate_story(story_id, _apply)

    if not result.get("moved"):
        return False

    _refresh_entities(hass, story_id, result["ordered"])
    return True


async def async_normalize_order(hass: HomeAssistant, storage, story_id: str) -> None:
    """Renumber task orders as 0..n-1 (keeping relative order) and refresh entities.

    Call after adding or deleting a task so there are no gaps or duplicates and
    the entity names and the 'task to move' selector reflect the real order.
    """
    result: dict = {}

    def _apply(story_data: dict):
        tasks = story_data.get("tasks", [])
        ordered = [
            t
            for _, t in sorted(
                enumerate(tasks),
                key=lambda it: (it[1].get("order", it[0]), it[0]),
            )
        ]
        result["ordered"] = ordered
        if [t.get("order") for t in ordered] != list(range(len(ordered))) or [
            t.get("id") for t in ordered
        ] != [t.get("id") for t in tasks]:
            for position, task in enumerate(ordered):
                task["order"] = position
            story_data["tasks"] = ordered
            return None
        return NO_SAVE

    try:
        # Load, renumber and save atomically so overlapping writes are not lost.
        await storage.async_mutate_story(story_id, _apply)
    except ValueError:
        return  # Story not found

    _refresh_entities(hass, story_id, result["ordered"])


def _refresh_entities(hass: HomeAssistant, story_id: str, ordered: list) -> None:
    """Push the new order into the live entities."""
    task_entities = hass.data[DOMAIN].get("task_entities", {})
    for position, task in enumerate(ordered):
        entity = task_entities.get(task_key(story_id, task.get("id")))
        if entity is None:
            continue
        entity.order = position
        if getattr(entity, "hass", None) is None:
            continue
        # Keep the registry name in sync so the device page sorts correctly.
        if getattr(entity, "registry_entry", None) is not None:
            try:
                er.async_get(hass).async_update_entity(
                    entity.entity_id, original_name=entity.name
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not update registry name: %s", err)
        entity.async_write_ha_state()

    selector = hass.data[DOMAIN].get("move_selectors", {}).get(story_id)
    if selector is not None and getattr(selector, "hass", None) is not None:
        selector.async_write_ha_state()
