"""Conversation list: owner-scoped, searchable, renamable, pinnable, deletable."""
import json
import time
from types import SimpleNamespace

import aiosqlite
import pytest
import pytest_asyncio

from agent.gateway import ServiceError
from agent.runtime import Experience


@pytest_asyncio.fixture
async def experience():
    journal = await aiosqlite.connect(":memory:")
    journal.row_factory = aiosqlite.Row
    exp = Experience(None, None, None, journal)
    await exp.initialize()
    yield exp
    await journal.close()


async def seed(exp, actor, thread, question, status="success", offset=0.0):
    conversation = exp.conversation(actor, thread)
    now = time.time() + offset
    await exp.journal.execute(
        "INSERT INTO conversation_turn (conversation, question_id, input, started, response, status) VALUES (?,?,?,?,?,?)",
        (conversation, f"{thread}-{question}", json.dumps({"question": question}), now, "{}", status))
    await exp.journal.execute(
        "INSERT INTO conversation_index (conversation, owner, workspace, thread_id, title, created, updated, turns) "
        "VALUES (?,?,?,?,?,?,?,1) ON CONFLICT(conversation) DO UPDATE SET updated=excluded.updated, turns=turns+1",
        (conversation, actor.id, actor.workspace_id, thread, question, now, now))
    await exp.journal.commit()


@pytest.mark.asyncio
async def test_list_search_rename_pin_delete(experience):
    priya = SimpleNamespace(id="u-priya", workspace_id="chinook")
    leo = SimpleNamespace(id="u-leo", workspace_id="chinook")
    await seed(experience, priya, "t1", "Revenue by country", offset=0)
    await seed(experience, priya, "t1", "Top 5 genres by revenue", offset=1)
    await seed(experience, priya, "t2", "Average invoice total", offset=2)
    await seed(experience, leo, "t9", "Revenue by year", offset=3)

    mine = await experience.conversations(priya)
    assert [c["thread_id"] for c in mine] == ["t2", "t1"]  # newest first, Leo's never listed
    assert mine[1]["turns"] == 2 and mine[1]["title"] == "Revenue by country"
    assert [c["thread_id"] for c in await experience.conversations(priya, "genres")] == ["t1"]  # searches every question
    assert await experience.conversations(priya, "100%_") == []  # LIKE wildcards are literal

    await experience.update_conversation(priya, "t1", title="  Chinook   review ", pinned=True)
    first = (await experience.conversations(priya))[0]
    assert (first["thread_id"], first["title"], first["pinned"]) == ("t1", "Chinook review", True)

    with pytest.raises(ServiceError):
        await experience.update_conversation(leo, "t1", title="hijack")  # another user's thread is not found
    await experience.delete_conversation(priya, "t1")
    assert [c["thread_id"] for c in await experience.conversations(priya)] == ["t2"]
    assert await experience.timeline(priya, "t1") == []


@pytest.mark.asyncio
async def test_pending_conversation_cannot_be_deleted(experience):
    priya = SimpleNamespace(id="u-priya", workspace_id="chinook")
    await seed(experience, priya, "t3", "Retrain the model", status="approval_required")
    with pytest.raises(ServiceError) as error:
        await experience.delete_conversation(priya, "t3")
    assert error.value.status == 409
