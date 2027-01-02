"""The device function rules, one row of ``settings`` (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

import logging

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.topology_map_functions import DeviceFunctionSettings
from repositories.settings_repository import SettingsRepository

logger = logging.getLogger(__name__)

SETTING_KEY = "topology_map.device_functions"
_DESCRIPTION = "Topology Map: which function a device has"


class DeviceFunctionService:
    def __init__(self, db: Session) -> None:
        self.repo = SettingsRepository(db)

    def get(self) -> DeviceFunctionSettings:
        setting = self.repo.get_by_key(SETTING_KEY)
        if setting is None:
            return DeviceFunctionSettings()
        # The generic settings API can write any row, so what is stored is checked again.
        try:
            return DeviceFunctionSettings.model_validate(setting.value)
        except ValidationError:
            logger.warning("The stored device function rules are not valid", exc_info=True)
            return DeviceFunctionSettings()

    def save(self, settings: DeviceFunctionSettings) -> DeviceFunctionSettings:
        value = settings.model_dump()
        setting = self.repo.get_by_key(SETTING_KEY)
        if setting is None:
            try:
                self.repo.create(key=SETTING_KEY, value=value, description=_DESCRIPTION)
                return settings
            except IntegrityError:
                # Another first save made the row meanwhile; the last one wins.
                self.repo.db.rollback()
                setting = self.repo.get_by_key(SETTING_KEY)
                if setting is None:
                    raise
            self.repo.update(setting, {"value": value})
        else:
            self.repo.update(setting, {"value": value})
        return settings
