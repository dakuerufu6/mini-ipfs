import os

import psycopg
from psycopg.types.json import Jsonb

# Verified copies replace damaged rows, but identical data is not rewritten.
BLOCK_UPSERT = (
    "INSERT INTO blocks (cid, data) VALUES (%s, %s) "
    "ON CONFLICT (cid) DO UPDATE SET data = EXCLUDED.data "
    "WHERE blocks.data IS DISTINCT FROM EXCLUDED.data"
)
MANIFEST_UPSERT = (
    "INSERT INTO manifests (cid, data) VALUES (%s, %s) "
    "ON CONFLICT (cid) DO UPDATE SET data = EXCLUDED.data "
    "WHERE manifests.data IS DISTINCT FROM EXCLUDED.data"
)

DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql://ipfs:ipfs@localhost:5432/ipfs')


def connect():
    return psycopg.connect(DATABASE_URL, connect_timeout=5)


def initialize():
    with connect() as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS blocks (
            cid TEXT PRIMARY KEY, data BYTEA NOT NULL)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS manifests (
            cid TEXT PRIMARY KEY, data JSONB NOT NULL)''')


def save_file(cid: str, manifest: dict, blocks: list[tuple[str, bytes]]):
    # Commit the blocks and the manifest together.
    with connect() as conn:
        with conn.cursor() as cur:
            cur.executemany(BLOCK_UPSERT, blocks)
            cur.execute(MANIFEST_UPSERT,
                        (cid, Jsonb(manifest)))


def save_block(cid: str, data: bytes):
    with connect() as conn:
        conn.execute(BLOCK_UPSERT, (cid, data))


def save_manifest(cid: str, manifest: dict):
    with connect() as conn:
        conn.execute(MANIFEST_UPSERT, (cid, Jsonb(manifest)))


def get_block(cid: str) -> bytes | None:
    with connect() as conn:
        row = conn.execute('SELECT data FROM blocks WHERE cid = %s', (cid,)).fetchone()
        return bytes(row[0]) if row else None


def get_manifest(cid: str) -> dict | None:
    with connect() as conn:
        row = conn.execute('SELECT data FROM manifests WHERE cid = %s', (cid,)).fetchone()
        return row[0] if row else None


def list_manifests() -> list[str]:
    with connect() as conn:
        return [row[0] for row in conn.execute('SELECT cid FROM manifests ORDER BY cid')]
