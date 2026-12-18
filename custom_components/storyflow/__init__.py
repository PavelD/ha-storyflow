"""StoryFlow integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .services import async_setup_services, async_unload_services
from .storage_handler import StorageHandler
from .story_manager import StoryManager
from .task_entity import find_task_entity, get_task_unique_id, task_key

PLATFORMS = ["sensor", "select", "text", "button"]


def get_task_entity(hass: HomeAssistant, task_id: str, story_id: str | None = None):
    """
    Find a task entity by task_id.

    Args:
        hass: Home Assistant instance
        task_id: Task identifier (unique within a story)
        story_id: Story the task belongs to; required to disambiguate when the
            same task ID exists in several stories

    Returns:
        TaskEntity if found, None otherwise
    """
    return find_task_entity(hass, task_id, story_id)


# Integration can only be configured via config flow, not YAML
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict):
    """Set up StoryFlow component."""
    # Initialize domain data with service reference counter and entity registry
    hass.data.setdefault(
        DOMAIN,
        {
            "service_ref_count": 0,
            "task_entities": {},  # {(story_id, task_id): TaskEntity}
            "entries": {},  # {entry_id: {"manager": ..., "storage": ...}}
        },
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up from config entry."""
    storage = StorageHandler(hass)
    manager = StoryManager(storage, hass)

    story_name = entry.data.get("story_name")
    story_id = entry.data.get("story_id")
    if story_id is None:
        story_id = manager.generate_story_id(story_name)

    # Only create/save story on first-time setup; preserve existing task states
    if not await storage.async_story_exists(story_id):
        story_desc = entry.data.get("story_description", "")
        tasks = entry.data.get("tasks", [])
        await manager.create_story(story_name, story_desc, tasks)
    else:
        # Storage is the authoritative source for the description. The entry's
        # ``story_description`` is only a mirror (kept for the Configure form),
        # so it must never overwrite storage on a plain startup: if HA stopped
        # after the text entity saved to storage but before it updated the
        # entry, the entry holds a stale value. Only the options flow (which
        # sets ``tasks_pending_sync``) is allowed to push a new description.
        if entry.data.get("tasks_pending_sync"):
            story_desc = entry.data.get("story_description")
            stored = await storage.load_story(story_id)
            if story_desc is not None and stored.get("description") != story_desc:
                await storage.async_update_story(story_id, {"description": story_desc})

        # Propagate task additions/removals/edits/reordering made through the
        # options flow. Only done when the options flow flagged a pending change
        # so tasks added at runtime via services are not discarded on reload.
        if entry.data.get("tasks_pending_sync"):
            removed_ids = await manager.async_sync_configured_tasks(
                story_id, entry.data.get("tasks", [])
            )
            entity_reg = er.async_get(hass)
            for task_id in removed_ids:
                unique_id = get_task_unique_id(task_id)
                for platform in ("select", "sensor"):
                    ha_entity_id = entity_reg.async_get_entity_id(
                        platform, DOMAIN, unique_id
                    )
                    if ha_entity_id:
                        entity_reg.async_remove(ha_entity_id)
            hass.config_entries.async_update_entry(
                entry,
                data={k: v for k, v in entry.data.items() if k != "tasks_pending_sync"},
            )

    # Store manager and storage in hass.data under the dedicated "entries" key
    hass.data[DOMAIN].setdefault("entries", {})
    hass.data[DOMAIN]["entries"][entry.entry_id] = {
        "manager": manager,
        "storage": storage,
    }

    # Set up services
    await async_setup_services(hass)

    # Forward platform setup
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the stored story when its config entry is removed.

    Without this, recreating a story with the same name finds the old data in
    storage and reuses it (old description, tasks) instead of saving the new one.
    """
    storage = StorageHandler(hass)
    story_id = entry.data.get("story_id")
    if story_id is None:
        story_id = StoryManager(storage, hass).generate_story_id(
            entry.data.get("story_name", "")
        )

    # Keep the data if another remaining entry still uses the same story
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id == entry.entry_id:
            continue
        other_id = other.data.get("story_id") or StoryManager(
            storage, hass
        ).generate_story_id(other.data.get("story_name", ""))
        if other_id == story_id:
            return

    # Also removes stories cloned from this one via the clone_story service:
    # they have no config entry of their own, so nothing else would delete them.
    removed_ids = await storage.async_delete_story_with_clones(story_id)

    # Drop in-memory references of the removed clones (the entry's own story is
    # handled by async_unload_entry, which runs before removal).
    domain_data = hass.data.get(DOMAIN, {})
    removed_set = set(removed_ids)
    for key in (
        "progress_entities",
        "move_selectors",
        "select_callbacks",
        "sensor_callbacks",
        "button_callbacks",
    ):
        bucket = domain_data.get(key, {})
        for sid in removed_set:
            bucket.pop(sid, None)
    task_entities = domain_data.get("task_entities", {})
    for task_k, entity in list(task_entities.items()):
        if getattr(entity, "story_id", None) in removed_set:
            task_entities.pop(task_k, None)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # Get story_id to clean up task entities
    story_id = entry.data.get("story_id")
    if story_id is None:
        story_name = entry.data.get("story_name", "")
        story_id = story_name.lower().replace(" ", "_")

    # Remove task entities from the lookup registry
    # (task ids come from storage and may differ from the configured index)
    task_entities = hass.data[DOMAIN].setdefault("task_entities", {})
    tasks = entry.data.get("tasks", [])
    stale_keys = {
        task_key(story_id, f"{story_id}_task_{idx}") for idx in range(len(tasks))
    }
    stale_keys.update(
        key
        for key, entity in list(task_entities.items())
        if getattr(entity, "story_id", None) == story_id
    )
    for key in stale_keys:
        task_entities.pop(key, None)

    # Unload services
    await async_unload_services(hass)

    # Unload platforms
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        # Remove data
        hass.data[DOMAIN].get("entries", {}).pop(entry.entry_id, None)

    return unload_ok
