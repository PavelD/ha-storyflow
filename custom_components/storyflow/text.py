"""Text platform for StoryFlow — shows/edits the story description."""

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN

# Home Assistant limits entity states to 255 characters.
MAX_STATE_LENGTH = 255


class StoryDescriptionEntity(TextEntity):
    """Editable text entity holding the description of a story."""

    _attr_icon = "mdi:text-box-outline"
    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = MAX_STATE_LENGTH

    def __init__(
        self,
        story_id,
        story_name,
        description,
        storage_handler,
        config_entry=None,
    ):
        """Initialize the description entity."""
        self.story_id = story_id
        self.story_name = story_name or story_id
        self.description = description or ""
        self._storage = storage_handler
        self._config_entry = config_entry

    @property
    def unique_id(self) -> str:
        """Return unique ID."""
        return f"{DOMAIN}_{self.story_id}_description"

    @property
    def name(self) -> str:
        """Return the name."""
        return f"{self.story_name} Description"

    @property
    def native_value(self) -> str:
        """Return the description (truncated to the HA state limit)."""
        return self.description[:MAX_STATE_LENGTH]

    @property
    def extra_state_attributes(self):
        """Expose the full description, which may exceed the state limit."""
        return {"story_id": self.story_id, "description": self.description}

    @property
    def device_info(self) -> DeviceInfo:
        """Attach to the same device as the progress entity."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.story_id)},
            name=self.story_name,
            manufacturer="StoryFlow",
            model="Story",
        )

    async def async_set_value(self, value: str) -> None:
        """Persist a new description."""
        value = value.strip()

        # The entity only exposes the first MAX_STATE_LENGTH characters. If the
        # stored description is longer, saving what the entity submitted would
        # silently destroy the remainder, so never overwrite it from here.
        if len(self.description) > MAX_STATE_LENGTH:
            if value == self.description[:MAX_STATE_LENGTH].strip():
                # Unchanged truncated view: nothing to persist.
                return
            raise ServiceValidationError(
                "This description is longer than "
                f"{MAX_STATE_LENGTH} characters and cannot be edited through "
                "the text entity without losing text. Edit it in the "
                "integration's Configure form instead."
            )

        await self._storage.async_update_story(self.story_id, {"description": value})
        self.description = value

        # Keep the config entry in sync so the Configure form shows the same value.
        if self._config_entry is not None:
            self.hass.config_entries.async_update_entry(
                self._config_entry,
                data={**self._config_entry.data, "story_description": value},
            )
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Set up the story description text entity."""
    storage_handler = hass.data[DOMAIN]["entries"][entry.entry_id]["storage"]

    story_id = entry.data.get("story_id")
    story_name = entry.data.get("story_name", "")
    if story_id is None:
        story_id = story_name.lower().replace(" ", "_")

    story_data = await storage_handler.load_story(story_id)
    if story_data is not None:
        description = story_data.get("description", "")
    else:
        description = entry.data.get("story_description", "")

    async_add_entities(
        [
            StoryDescriptionEntity(
                story_id, story_name, description, storage_handler, entry
            )
        ]
    )
    return True
