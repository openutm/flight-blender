"""DSS/SQL consistency of the Celery submission path (synthetic DSS, real SQL transactions)."""

import json
import uuid
from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import arrow
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flight_blender.clients.dss_scd_client import SCDOperations
from flight_blender.db.session import Base
from flight_blender.domain_types.scd import SubscriberToNotify, SubscriptionState
from flight_blender.repositories.flight_declarations_repo import SQLAlchemyFlightDeclarationRepository
from flight_blender.tasks import flight_declarations_task as task_module
from tests import fakes


@pytest.fixture
async def session_factory(tmp_path):
    # File-backed: in-memory SQLite shares one connection, which would expose uncommitted rows.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'submission.sqlite3'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def accepted_submission(monkeypatch):
    """The synthetic DSS accepts the reference and reports one peer subscriber."""
    submission = replace(fakes.fake_submission_success(), status_code=201)
    submission.dss_response.subscribers = [
        SubscriberToNotify(
            subscriptions=[SubscriptionState(subscription_id=str(uuid.uuid4()), notification_index=1)],
            uss_base_url="http://peer.example.test",
        )
    ]
    monkeypatch.setattr(SCDOperations, "async_get_auth_token", AsyncMock(return_value=fakes.fake_auth_token_success()))
    monkeypatch.setattr(SCDOperations, "create_and_submit_operational_intent_reference", AsyncMock(return_value=submission))
    monkeypatch.setattr(task_module, "send_operational_update_message", MagicMock())
    return submission


def _use_sessions(monkeypatch, session_factory, commit_error=None):
    """Point the task at the test database, keeping async_task_session's commit/rollback contract."""

    @asynccontextmanager
    async def task_session():
        async with session_factory() as db:
            try:
                yield db
                if commit_error is not None:
                    raise commit_error
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    monkeypatch.setattr(task_module, "async_task_session", task_session)


async def _create_declaration(session_factory) -> uuid.UUID:
    start = arrow.utcnow().shift(minutes=5)
    end = start.shift(minutes=30)
    volume = {
        "volume": {
            "outline_polygon": {
                "vertices": [
                    {"lat": 52.500, "lng": 13.399},
                    {"lat": 52.501, "lng": 13.399},
                    {"lat": 52.501, "lng": 13.400},
                    {"lat": 52.500, "lng": 13.400},
                ]
            },
            "altitude_lower": {"value": 10, "reference": "W84", "units": "M"},
            "altitude_upper": {"value": 100, "reference": "W84", "units": "M"},
            "outline_circle": None,
        },
        "time_start": {"value": start.isoformat(), "format": "RFC3339"},
        "time_end": {"value": end.isoformat(), "format": "RFC3339"},
    }
    async with session_factory() as db:
        declaration = await SQLAlchemyFlightDeclarationRepository(db).create(
            operational_intent=json.dumps({"volumes": [volume], "off_nominal_volumes": [], "priority": 0, "state": "Accepted"}),
            bounds="13.399,52.5,13.4,52.501",
            aircraft_id="TEST-UAV",
            state=0,
            start_datetime=start.datetime,
            end_datetime=end.datetime,
        )
        await db.commit()
        return declaration.id


async def test_accepted_reference_is_committed_before_peers_are_notified(session_factory, accepted_submission, monkeypatch):
    declaration_id = await _create_declaration(session_factory)
    _use_sessions(monkeypatch, session_factory)
    reference = accepted_submission.dss_response.operational_intent_reference
    visible_at_notification = []

    async def notify(**kwargs):
        # A peer may query details as soon as it is notified, so an independent session must see them.
        async with session_factory() as db:
            stored = await SQLAlchemyFlightDeclarationRepository(db).get_opint_reference_by_id(uuid.UUID(reference.id))
            visible_at_notification.append((str(stored.id), stored.ovn) if stored else None)

    notify_mock = AsyncMock(side_effect=notify)
    monkeypatch.setattr(SCDOperations, "process_peer_uss_notifications", notify_mock)

    await task_module._async_submit_flight_declaration_to_dss(str(declaration_id))

    assert visible_at_notification == [(reference.id, reference.ovn)]
    assert notify_mock.await_args.kwargs["all_subscribers"] == accepted_submission.dss_response.subscribers
    assert notify_mock.await_args.kwargs["operational_intent_id"] == reference.id
    async with session_factory() as db:
        repo = SQLAlchemyFlightDeclarationRepository(db)
        assert (await repo.get_by_id(declaration_id)).state == 1
        composite = await repo.get_composite_opint_by_declaration_id(declaration_id)
        assert str(composite.operational_intent_reference.id) == reference.id
        assert (composite.alt_min, composite.alt_max) == (10, 100)


async def test_commit_failure_is_not_reported_or_notified_as_success(session_factory, accepted_submission, monkeypatch):
    """Known gap: the DSS keeps the reference. See docs/SCD_DSS_CONSISTENCY.md."""
    declaration_id = await _create_declaration(session_factory)
    _use_sessions(monkeypatch, session_factory, commit_error=RuntimeError("Injected commit failure"))
    notify_mock = AsyncMock()
    monkeypatch.setattr(SCDOperations, "process_peer_uss_notifications", notify_mock)

    with pytest.raises(RuntimeError, match="Injected commit failure"):
        await task_module._async_submit_flight_declaration_to_dss(str(declaration_id))

    notify_mock.assert_not_awaited()
    task_module.send_operational_update_message.delay.assert_not_called()
    async with session_factory() as db:
        repo = SQLAlchemyFlightDeclarationRepository(db)
        assert (await repo.get_by_id(declaration_id)).state == 0
        assert await repo.get_opint_reference_by_declaration_id(declaration_id) is None
