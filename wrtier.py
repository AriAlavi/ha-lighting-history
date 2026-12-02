from data_repository import DataRepository
from ha_snapshot import HomeAssistantSnapshot


def WriteToDatabase(snapshot: HomeAssistantSnapshot) -> None:
    """Append a snapshot using the legacy writer entry point."""
    DataRepository().save_snapshot(snapshot)
