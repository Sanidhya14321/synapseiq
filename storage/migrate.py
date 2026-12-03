"""Run the application schema migrations using the configured migration identity."""
import os

from storage.store import Store


if __name__ == "__main__":
    store = Store(os.environ["SYNAPSEIQ_DATABASE_URL"])
    try:
        store.migrate()
    finally:
        store.engine.dispose()
