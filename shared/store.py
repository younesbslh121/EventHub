"""Transactional infrastructure only; business rules live in service domains.
Each process connects only to its own database. Events + outbox share one transaction.
"""

import json, time, uuid
from contextlib import contextmanager
from sqlalchemy import (
    create_engine,
    MetaData,
    Table,
    Column,
    String,
    Integer,
    Text,
    Float,
    select,
    update,
    delete,
    UniqueConstraint,
    text,
)
from sqlalchemy.pool import StaticPool
from opentelemetry.propagate import inject

metadata = MetaData()
objects = Table(
    "objects",
    metadata,
    Column("id", String, primary_key=True),
    Column("kind", String, index=True),
    Column("data", Text),
    Column("version", Integer, nullable=False),
)
events = Table(
    "events",
    metadata,
    Column("id", String, primary_key=True),
    Column("aggregate", String, index=True),
    Column("version", Integer),
    Column("type", String),
    Column("schema_version", Integer),
    Column("data", Text),
    Column("created", Float),
    UniqueConstraint("aggregate", "version"),
)
outbox = Table(
    "outbox",
    metadata,
    Column("id", String, primary_key=True),
    Column("payload", Text),
    Column("sent", Integer, default=0),
)
inbox = Table(
    "inbox", metadata, Column("id", String, primary_key=True), Column("received", Float)
)


class Conflict(Exception):
    pass


class Store:
    def __init__(self, url):
        kw = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            kw["connect_args"] = {"check_same_thread": False, "timeout": 30}
            if ":memory:" in url:
                kw["poolclass"] = StaticPool
        self.engine = create_engine(url, **kw)
        metadata.create_all(self.engine)

    @contextmanager
    def transaction(self):
        with self.engine.connect() as c:
            if self.engine.dialect.name == "sqlite":
                c.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                c.begin()
            try:
                yield Tx(c)
                c.commit()
            except Exception:
                c.rollback()
                raise


class Tx:
    def __init__(self, c):
        self.c = c

    def lock(self, key):
        if self.c.dialect.name == "postgresql":
            import hashlib

            lock_id = int.from_bytes(
                hashlib.sha256(key.encode()).digest()[:8], "big", signed=True
            )
            self.c.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": lock_id})

    def get(self, key, lock=True):
        q = select(objects).where(objects.c.id == key)
        if lock:
            q = q.with_for_update()
        r = self.c.execute(q).mappings().first()
        return json.loads(r["data"]) if r else None

    def all(self, kind):
        return [
            json.loads(r)
            for r in self.c.execute(
                select(objects.c.data)
                .where(objects.c.kind == kind)
                .order_by(objects.c.id)
            ).scalars()
        ]

    def put(self, key, kind, data):
        row = self.c.execute(
            select(objects.c.version).where(objects.c.id == key).with_for_update()
        ).first()
        if row:
            self.c.execute(
                update(objects)
                .where(objects.c.id == key)
                .values(data=json.dumps(data), version=row[0] + 1)
            )
        else:
            self.c.execute(
                objects.insert().values(
                    id=key, kind=kind, data=json.dumps(data), version=1
                )
            )

    def remove_kind(self, kind):
        self.c.execute(delete(objects).where(objects.c.kind == kind))

    def stream(self, aggregate):
        return [
            dict(r, data=json.loads(r["data"]))
            for r in self.c.execute(
                select(events)
                .where(events.c.aggregate == aggregate)
                .order_by(events.c.version)
            ).mappings()
        ]

    def history(self):
        return [
            dict(r, data=json.loads(r["data"]))
            for r in self.c.execute(
                select(events).order_by(
                    events.c.created, events.c.aggregate, events.c.version
                )
            ).mappings()
        ]

    def append(self, aggregate, typ, data, expected=None):
        history = self.stream(aggregate)
        version = len(history) + 1
        if expected is not None and len(history) != expected:
            raise Conflict("Concurrent aggregate update")
        self.c.execute(
            events.insert().values(
                id=str(uuid.uuid4()),
                aggregate=aggregate,
                version=version,
                type=typ,
                schema_version=2,
                data=json.dumps(data),
                created=time.time(),
            )
        )

    def emit(self, typ, data, mid=None):
        if typ == "CatalogChanged":
            row = self.c.execute(
                select(objects.c.version).where(objects.c.id == data["id"])
            ).first()
            data = {**data, "revision": row[0] if row else 0}
        carrier = {}
        inject(carrier)
        m = {
            "id": mid or str(uuid.uuid4()),
            "type": typ,
            "schema_version": 1,
            "data": data,
            "trace": carrier,
            "at": time.time(),
        }
        self.c.execute(
            outbox.insert().values(id=m["id"], payload=json.dumps(m), sent=0)
        )
        return m

    def seen(self, mid):
        return (
            self.c.execute(select(inbox.c.id).where(inbox.c.id == mid)).first()
            is not None
        )

    def remember(self, mid):
        self.c.execute(inbox.insert().values(id=mid, received=time.time()))
