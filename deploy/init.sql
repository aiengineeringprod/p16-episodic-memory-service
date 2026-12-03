-- Runs once when the database volume is first created.
-- Tables, indexes and the vector(384) column are created by the API at startup (app/store.py),
-- so the schema stays in one place. This file only enables the pgvector extension.
CREATE EXTENSION IF NOT EXISTS vector;
