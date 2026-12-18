import asyncio
from collections.abc import Callable
from typing import Any

from homeassistant.helpers.storage import Store
from .const import DOMAIN

NO_SAVE = object()  # sentinel a mutator returns to skip persisting


class StorageHandler:
    """Wrapper for HA storage .storage/storyflow"""

    VERSION = 1

    def __init__(self, hass):
        self.store = Store(hass, self.VERSION, f"{DOMAIN}.json")
        # Serializes every read-modify-write on the shared store so overlapping
        # operations cannot overwrite each other's changes (lost updates).
        self._lock = asyncio.Lock()

    async def save_story(self, story_id, data):
        """Save a complete story to storage.

        Args:
            story_id: The story identifier
            data: Complete story data dictionary
        """
        async with self._lock:
            current = await self.store.async_load() or {}
            current[story_id] = data
            await self.store.async_save(current)

    async def async_delete_story(self, story_id: str) -> bool:
        """Remove a story (description, tasks, states) from storage.

        Returns:
            True if the story existed and was removed, False otherwise.
        """
        async with self._lock:
            current = await self.store.async_load() or {}
            if story_id not in current:
                return False
            del current[story_id]
            await self.store.async_save(current)
            return True

    async def async_delete_story_with_clones(self, story_id: str) -> list[str]:
        """Remove a story and every story cloned from it (directly or indirectly).

        Clones are linked through their ``cloned_from`` field.

        Returns:
            The IDs that were removed (empty if nothing matched).
        """
        async with self._lock:
            current = await self.store.async_load() or {}
            to_remove = {story_id} if story_id in current else set()
            if not to_remove:
                return []

            # Walk the clone tree until no new descendants are found
            changed = True
            while changed:
                changed = False
                for sid, data in current.items():
                    if (
                        sid not in to_remove
                        and isinstance(data, dict)
                        and data.get("cloned_from") in to_remove
                    ):
                        to_remove.add(sid)
                        changed = True

            for sid in to_remove:
                del current[sid]
            await self.store.async_save(current)
            return sorted(to_remove)

    async def async_mutate_story(
        self, story_id: str, mutator: Callable[[dict], Any]
    ) -> Any:
        """Atomically load a story, apply ``mutator`` and save it.

        The mutator is synchronous and receives the freshly loaded story dict,
        which it must mutate in place. If it raises, nothing is saved. If it
        returns `NO_SAVE` the write is skipped (nothing changed).

        Returns:
            Whatever the mutator returns.

        Raises:
            ValueError: If the story is not found.
        """
        async with self._lock:
            current = await self.store.async_load() or {}
            story_data = current.get(story_id)
            if not story_data:
                raise ValueError(f"Story '{story_id}' not found")
            result = mutator(story_data)
            if result is NO_SAVE:
                return None
            current[story_id] = story_data
            await self.store.async_save(current)
            return result

    async def load_story(self, story_id):
        """Load a single story from storage.

        Args:
            story_id: The story identifier

        Returns:
            Story data dictionary or None if not found
        """
        current = await self.store.async_load() or {}
        return current.get(story_id)

    async def async_load_all_stories(self) -> dict:
        """Load all stories from storage.

        Returns:
            Dictionary with story_id as keys and story data as values
        """
        return await self.store.async_load() or {}

    async def async_story_exists(self, story_id: str) -> bool:
        """Check if a story exists in storage.

        Args:
            story_id: The story identifier

        Returns:
            True if story exists, False otherwise
        """
        story_data = await self.load_story(story_id)
        return story_data is not None

    async def async_update_story(self, story_id: str, updates: dict) -> None:
        """Update top-level story fields (e.g. title, description).

        Raises:
            ValueError: If story not found
        """
        await self.async_mutate_story(story_id, lambda story: story.update(updates))

    async def async_get_task(self, story_id: str, task_id: str) -> dict | None:
        """Get a specific task from a story.

        Args:
            story_id: The story identifier
            task_id: The task identifier

        Returns:
            Task data dictionary or None if not found
        """
        story_data = await self.load_story(story_id)
        if not story_data:
            return None

        for task in story_data.get("tasks", []):
            if task.get("id") == task_id:
                return task

        return None

    async def async_update_task(
        self, story_id: str, task_id: str, updates: dict
    ) -> None:
        """Update a specific task within a story.

        Args:
            story_id: The story identifier
            task_id: The task identifier
            updates: Dictionary of task attributes to update

        Raises:
            ValueError: If story or task not found
        """

        def _apply(story_data: dict) -> None:
            for task in story_data.get("tasks", []):
                if task.get("id") == task_id:
                    task.update(updates)
                    return
            raise ValueError(f"Task '{task_id}' not found in story '{story_id}'")

        await self.async_mutate_story(story_id, _apply)

    async def async_add_task(self, story_id: str, task_data: dict) -> None:
        """Add a new task to a story.

        Args:
            story_id: The story identifier
            task_data: Complete task data dictionary

        Raises:
            ValueError: If story not found or task_data invalid
        """
        if "id" not in task_data:
            raise ValueError("Task data must include 'id' field")

        def _apply(story_data: dict) -> None:
            tasks = story_data.get("tasks", [])

            # Prevent duplicate task IDs within the same story
            if any(task.get("id") == task_data["id"] for task in tasks):
                raise ValueError(
                    f"Task with id '{task_data['id']}' already exists in story '{story_id}'"
                )

            tasks.append(task_data)
            story_data["tasks"] = tasks

        await self.async_mutate_story(story_id, _apply)

    async def async_delete_task(self, story_id: str, task_id: str) -> None:
        """Delete a task from a story.

        Args:
            story_id: The story identifier
            task_id: The task identifier

        Raises:
            ValueError: If story or task not found
        """

        def _apply(story_data: dict) -> None:
            tasks = story_data.get("tasks", [])
            remaining = [t for t in tasks if t.get("id") != task_id]
            if len(remaining) == len(tasks):
                raise ValueError(f"Task '{task_id}' not found in story '{story_id}'")
            story_data["tasks"] = remaining

        await self.async_mutate_story(story_id, _apply)
