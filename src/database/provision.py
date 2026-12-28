"""The web app uses only the shared table definitions for its SQLite demo."""

from pathlib import Path

SETUP = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
SCHEMA = SETUP.split("-- BEGIN SHARED TABLES", 1)[1].split("-- END SHARED TABLES", 1)[0]


if __name__ == "__main__":
    print(SETUP)
