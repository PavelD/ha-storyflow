"""Button platform for StoryFlow — move the selected task up or down."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .reorder import async_move_task, get_selected_task_id


class MoveTaskButton(ButtonEntity):
    """Moves the task chosen in the story's selector one position."""

    def __init__(self, story_id, story_name, storage_handler, direction):
        """Initialize; direction is 'up' or 'down'."""
        self.story_id = story_id
        self.story_name = story_name or story_id
        self._storage = storage_handler
        self._direction = direction
        self._attr_icon = (
            "mdi:arrow-up-bold" if direction == "up" else "mdi:arrow-down-bold"
        )

    @property
    def unique_id(self) -> str:
        """Return unique ID."""
        return f"{DOMAIN}_{self.story_id}_move_{self._direction}"

    @property
    def name(self) -> str:
        """Return the name."""
        return f"{self.story_name} Move task {self._direction}"

    @property
    def device_info(self) -> DeviceInfo:
        """Attach to the story device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.story_id)},
            name=self.story_name,
            manufacturer="StoryFlow",
            model="Story",
        )

    async def async_press(self) -> None:
        """Move the selected task."""
        task_id = get_selected_task_id(self.hass, self.story_id)
        if task_id is None:
            raise HomeAssistantError("No task available to move")
        delta = -1 if self._direction == "up" else 1
        try:
            await async_move_task(
                self.hass, self._storage, self.story_id, task_id, delta
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Set up the move up/down buttons."""
    storage_handler = hass.data[DOMAIN]["entries"][entry.entry_id]["storage"]

    story_id = entry.data.get("story_id")
    story_name = entry.data.get("story_name", "")
    if story_id is None:
        story_id = story_name.lower().replace(" ", "_")

    # Store the callback so the clone_story service can add move buttons
    # for a cloned story without a full reload.
    hass.data[DOMAIN].setdefault("button_callbacks", {})[story_id] = async_add_entities

    async_add_entities(
        [
            MoveTaskButton(story_id, story_name, storage_handler, "up"),
            MoveTaskButton(story_id, story_name, storage_handler, "down"),
        ]
    )
    return True
