"""Process-wide singletons for the Deck Advisor, index synchronisation and the Deck Generator."""
from __future__ import annotations

from src.services.generator.service import GeneratorService
from src.services.history.service import edition_service

from .service import _config_get, advisor_service
from .sync import IndexSync

index_sync = IndexSync(advisor_service.data_dir, advisor_service.dir, advisor_service, edition_service, _config_get)
generator_service = GeneratorService(index_sync, advisor_service, edition_service, _config_get)
