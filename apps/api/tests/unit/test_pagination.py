from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Column, DateTime, String, Uuid, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.pagination import (
    INVALID_CURSOR,
    decode_cursor,
    encode_cursor,
    paginate_query,
)


class PaginationTestBase(DeclarativeBase):
    pass


class Item(PaginationTestBase):
    __tablename__ = "test_items"

    id = Column(String(36), primary_key=True)
    name = Column(String(50), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)


class UuidItem(PaginationTestBase):
    __tablename__ = "test_uuid_items"

    id = Column(Uuid, primary_key=True)
    name = Column(String(50), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)



@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    PaginationTestBase.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as sess:
        yield sess


def test_cursor_round_trip() -> None:
    now = datetime(2026, 11, 20, 12, 0, 0, tzinfo=UTC)
    row_id = uuid.uuid4()
    cursor = encode_cursor(now, row_id)
    assert isinstance(cursor, str)
    decoded_time, decoded_id = decode_cursor(cursor)
    assert decoded_time == now
    assert decoded_id == row_id


def test_invalid_cursor_raises() -> None:
    with pytest.raises(type(INVALID_CURSOR)):
        decode_cursor("not-a-valid-cursor")
    with pytest.raises(type(INVALID_CURSOR)):
        decode_cursor("")


def test_paginate_query_empty(session: Session) -> None:
    statement = select(Item)
    items, next_cursor = paginate_query(
        session=session,
        statement=statement,
        created_at_col=Item.created_at,
        id_col=Item.id,
        limit=10,
    )
    assert items == []
    assert next_cursor is None


def test_paginate_query_paging(session: Session) -> None:
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    records = [
        Item(
            id=str(uuid.UUID(int=i)),
            name=f"Item {i}",
            created_at=base_time + timedelta(minutes=i),
        )
        for i in range(1, 6)
    ]
    session.add_all(records)
    session.commit()

    # Page 1: limit 2
    statement = select(Item)
    page1, cursor1 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=Item.created_at,
        id_col=Item.id,
        limit=2,
    )
    assert len(page1) == 2
    assert [x.name for x in page1] == ["Item 1", "Item 2"]
    assert cursor1 is not None

    # Page 2: limit 2
    page2, cursor2 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=Item.created_at,
        id_col=Item.id,
        cursor=cursor1,
        limit=2,
    )
    assert len(page2) == 2
    assert [x.name for x in page2] == ["Item 3", "Item 4"]
    assert cursor2 is not None

    # Page 3: limit 2 (only 1 remaining)
    page3, cursor3 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=Item.created_at,
        id_col=Item.id,
        cursor=cursor2,
        limit=2,
    )
    assert len(page3) == 1
    assert [x.name for x in page3] == ["Item 5"]
    assert cursor3 is None


def test_paginate_query_tied_timestamps(session: Session) -> None:
    fixed_time = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
    records = [
        Item(
            id=str(uuid.UUID(int=i)),
            name=f"Tie Item {i}",
            created_at=fixed_time,
        )
        for i in range(1, 5)
    ]
    session.add_all(records)
    session.commit()

    statement = select(Item).where(Item.name.like("Tie Item%"))
    page1, cursor1 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=Item.created_at,
        id_col=Item.id,
        limit=2,
    )
    assert len(page1) == 2
    assert [x.name for x in page1] == ["Tie Item 1", "Tie Item 2"]
    assert cursor1 is not None

    page2, cursor2 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=Item.created_at,
        id_col=Item.id,
        cursor=cursor1,
        limit=2,
    )
    assert len(page2) == 2
    assert [x.name for x in page2] == ["Tie Item 3", "Tie Item 4"]
    assert cursor2 is None


def test_paginate_query_invalid_cursor(session: Session) -> None:
    statement = select(Item)
    with pytest.raises(type(INVALID_CURSOR)):
        paginate_query(
            session=session,
            statement=statement,
            created_at_col=Item.created_at,
            id_col=Item.id,
            cursor="bad-cursor-string",
            limit=2,
        )


def test_paginate_query_uuid_column_tied_timestamps(session: Session) -> None:
    fixed_time = datetime(2026, 7, 1, 10, 0, 0, tzinfo=UTC)
    records = [
        UuidItem(
            id=uuid.UUID(int=i),
            name=f"UUID Item {i}",
            created_at=fixed_time,
        )
        for i in range(1, 5)
    ]
    session.add_all(records)
    session.commit()

    statement = select(UuidItem)
    page1, cursor1 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=UuidItem.created_at,
        id_col=UuidItem.id,
        limit=2,
    )
    assert len(page1) == 2
    assert [x.name for x in page1] == ["UUID Item 1", "UUID Item 2"]
    assert cursor1 is not None

    page2, cursor2 = paginate_query(
        session=session,
        statement=statement,
        created_at_col=UuidItem.created_at,
        id_col=UuidItem.id,
        cursor=cursor1,
        limit=2,
    )
    assert len(page2) == 2
    assert [x.name for x in page2] == ["UUID Item 3", "UUID Item 4"]
    assert cursor2 is None


