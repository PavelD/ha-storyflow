"""Select platform for StoryFlow — registers task entities."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .reorder import get_selected_task_id, get_story_task_entities, task_label
from .task_entity import TaskEntity, task_key


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Set up StoryFlow task select entities from a config entry."""
    entry_data = hass.data[DOMAIN]["entries"][entry.entry_id]
    storage_handler = entry_data["storage"]

    story_id = entry.data.get("story_id")
    story_name = entry.data.get("story_name", "")
    if story_id is None:
        story_id = story_name.lower().replace(" ", "_")

    # Load tasks from persistent storage so states survive reloads
    story_data = await storage_handler.load_story(story_id)
    if story_data is not None:
        tasks = story_data.get("tasks", [])
    else:
        tasks = entry.data.get("tasks", [])

    # Grab the progress entity created by sensor.py so task entities can
    # trigger a refresh when their state changes via the UI dropdown.
    progress_entity = hass.data[DOMAIN].get("progress_entities", {}).get(story_id)

    # Store the callback so dynamic add_task / clone_story services can add
    # new task entities to this platform without a full reload.
    hass.data[DOMAIN].setdefault("select_callbacks", {})
    hass.data[DOMAIN]["select_callbacks"][story_id] = async_add_entities

    entities = []
    for idx, task in enumerate(tasks):
        task_id = task.get("id")
        # Migration: generate id for legacy tasks saved without one
        if not task_id:
            task_id = f"{story_id}_task_{idx}"

        task_entity = TaskEntity(
            story_id=story_id,
            task_id=task_id,
            title=task.get("title", ""),
            description=task.get("description", ""),
            storage_handler=storage_handler,
            assigned_to=task.get("assigned_to"),
            state=task.get("state", "todo"),
            order=task.get("order", idx),
            story_name=story_name,
            progress_entity=progress_entity,
        )
        entities.append(task_entity)

        # Register in the global task lookup used by services
        hass.data[DOMAIN]["task_entities"][task_key(story_id, task_id)] = task_entity

    # One selector per story: choose which task the Move up/down buttons act on
    move_selector = MoveTaskSelect(story_id, story_name)
    hass.data[DOMAIN].setdefault("move_selectors", {})[story_id] = move_selector
    entities.append(move_selector)

    async_add_entities(entities)
    return True


class MoveTaskSelect(SelectEntity):
    """Selects the task that the story's Move up/down buttons will move."""

    _attr_icon = "mdi:swap-vertical"

    def __init__(self, story_id, story_name):
        """Initialize the selector."""
        self.story_id = story_id
        self.story_name = story_name or story_id

    @property
    def unique_id(self) -> str:
        """Return unique ID."""
        return f"{DOMAIN}_{self.story_id}_move_task"

    @property
    def name(self) -> str:
        """Return the name."""
        return f"{self.story_name} Task to move"

    @property
    def device_info(self) -> DeviceInfo:
        """Attach to the story device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.story_id)},
            name=self.story_name,
            manufacturer="StoryFlow",
            model="Story",
        )

    @property
    def options(self) -> list[str]:
        """Return the tasks in their current order."""
        return [
            task_label(e) for e in get_story_task_entities(self.hass, self.story_id)
        ]

    @property
    def current_option(self) -> str | None:
        """Return the currently selected task label."""
        task_id = get_selected_task_id(self.hass, self.story_id)
        for entity in get_story_task_entities(self.hass, self.story_id):
            if entity.task_id == task_id:
                return task_label(entity)
        return None

    async def async_select_option(self, option: str) -> None:
        """Remember which task should be moved."""
        for entity in get_story_task_entities(self.hass, self.story_id):
            if task_label(entity) == option:
                self.hass.data[DOMAIN].setdefault("selected_task", {})[
                    self.story_id
                ] = entity.task_id
                self.async_write_ha_state()
                return
        raise ValueError(f"Unknown task '{option}'")
