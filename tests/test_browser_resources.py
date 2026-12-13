"""Resource release preserves evidence and leaves other users running."""
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from hypothesis import given, settings, strategies as st
import pytest

from chaosfolk import engine


def make_horde(tmp_path):
    engine.charger_moteur()
    opts = engine.construire_parseur().parse_args(["serve", "--url", "http://localhost", "--folder", str(tmp_path)])
    return engine.Horde(opts)


def fake_world(horde, status="fini", hid="h01"):
    async def save_state(path):
        state = {"cookies": [], "origins": [{"origin": "http://localhost", "localStorage": []}]}
        engine.ecrire_json(path, state)
        return state

    context = SimpleNamespace(on=lambda *_args: None, close=AsyncMock(), storage_state=AsyncMock(side_effect=save_state))
    world = engine.Monde(hid, context, horde.url, journal=horde.journal)
    world.statut = status
    world.erreurs_page.append("Synthetic error")
    world.requetes["GET localhost/api"] = 3
    horde.humains[world.id] = world
    horde.verrous[world.id] = asyncio.Lock()
    return world, context


@pytest.mark.parametrize("status", ["fini", "abandon"])
def test_release_keeps_counts_and_storage_state_and_is_idempotent(tmp_path, status):
    horde = make_horde(tmp_path)
    world, context = fake_world(horde, status)

    async def run():
        page = object()
        world.pages.append(page)
        world.refs[page] = {"n": 5}
        world.ecrans[page] = ["Screen"]
        world.dernier_complet = (page, ["Screen"])
        assert (await horde.liberer_humain({"h": "h01"}))["ok"]
        assert (await horde.liberer_humain({"h": "h01"}))["ok"]
        assert world.closed and world.ctx is None
        assert world.pages == [] and world.refs == {} and world.ecrans == {}
        assert world.dernier_complet is None
        assert world.erreurs_page == ["Synthetic error"]
        assert world.requetes == {"GET localhost/api": 3}
        assert world.released_state.is_file()
        copied = tmp_path / "copied-state.json"
        assert (await horde.sauver_etat({"h": "h01", "fichier": str(copied)}))["ok"]
        assert json.loads(copied.read_text()) == json.loads(world.released_state.read_text())
        assert not (await horde.inspecter({"h": "h01", "js": "document.title"}))["ok"]
        assert not (await horde.auditer({"h": "h01"}))["ok"]

    try:
        asyncio.run(run())
        context.close.assert_awaited_once()
        assert [e["type"] for e in engine.lire_journal(tmp_path)] == ["browser-released"]
        assert not horde.autorise({"cmd": "release", "jeton": horde.jeton})
        assert horde.autorise({"cmd": "release", "jeton": horde.jeton_chef})
    finally:
        horde.journal_f.close()


@pytest.mark.parametrize("status,phase,target", [
    ("en cours", None, None), ("fini", "active", "h01"), ("fini", "programmee", None),
    ("fini", "admission", "h01"), ("fini", "redemarrage", None),
])
def test_release_refuses_active_users_and_pending_or_active_faults(tmp_path, status, phase, target):
    horde = make_horde(tmp_path)
    _, context = fake_world(horde, status)
    if phase:
        horde.pannes = [{"id": "p1", "h": target, "phase": phase}]
    try:
        assert not asyncio.run(horde.liberer_humain({"h": "h01"}))["ok"]
        context.close.assert_not_awaited()
        context.storage_state.assert_not_awaited()
    finally:
        horde.journal_f.close()


def test_failed_storage_capture_keeps_browser_available(tmp_path):
    horde = make_horde(tmp_path)
    world, context = fake_world(horde)
    context.storage_state.side_effect = OSError("disk full")
    try:
        with pytest.raises(OSError, match="disk full"):
            asyncio.run(horde.liberer_humain({"h": "h01"}))
        assert not world.closed and not world.releasing
        context.close.assert_not_awaited()
    finally:
        horde.journal_f.close()


def test_close_joins_background_and_dialog_tasks_before_releasing_context(tmp_path):
    horde = make_horde(tmp_path)
    world, context = fake_world(horde)

    async def run():
        started = asyncio.Event()
        stopped = []

        async def operation(name):
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.append(name)

        world.lancer(operation("download"))
        world.tache_suspendue = asyncio.create_task(operation("dialog"))
        await started.wait()
        await world.fermer()
        assert sorted(stopped) == ["dialog", "download"]
        assert world.taches == set() and world.tache_suspendue is None
        assert len(asyncio.all_tasks()) == 1
        await world.fermer()

    try:
        asyncio.run(run())
        context.close.assert_awaited_once()
    finally:
        horde.journal_f.close()


def test_release_waits_for_download_and_rejects_new_faults_during_storage_capture(tmp_path):
    horde = make_horde(tmp_path)
    world, context = fake_world(horde)
    original_save = context.storage_state.side_effect

    async def run():
        download = asyncio.create_task(asyncio.sleep(60))
        world.taches.add(download)
        assert not (await horde.liberer_humain({"h": "h01"}))["ok"]
        download.cancel()
        await asyncio.gather(download, return_exceptions=True)

        async def save_state(path):
            with pytest.raises(ValueError, match="released"):
                await horde.programmer_panne({"type": "offline", "humains": "h01"})
            return await original_save(path)

        context.storage_state.side_effect = save_state
        assert (await horde.liberer_humain({"h": "h01"}))["ok"]
        with pytest.raises(ValueError, match="released"):
            await horde.programmer_panne({"type": "offline", "humains": "h01"})

    try:
        asyncio.run(run())
    finally:
        horde.journal_f.close()


@pytest.mark.browser
def test_release_closes_only_finished_browser_and_keeps_journal_and_other_context(tmp_path):
    from playwright.async_api import async_playwright

    horde = make_horde(tmp_path)

    async def run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            try:
                for hid in ("h01", "h02"):
                    world = await engine.nouveau_monde(browser, hid, {}, horde.url, tmp_path, journal=horde.journal)
                    page = await world.nouvelle_page()
                    await page.set_content(f"<title>{hid}</title><button>Ready</button>")
                    horde.humains[hid] = world
                    horde.verrous[hid] = asyncio.Lock()
                horde.humains["h01"].statut = "fini"
                horde.journal({"type": "action", "h": "h01", "n": 1, "action": "done", "ecran": ["Ready"]})
                assert (await horde.liberer_humain({"h": "h01"}))["ok"]
                assert len(browser.contexts) == 1
                assert await horde.humains["h02"].page.title() == "h02"
                assert engine.lire_journal(tmp_path)[0]["ecran"] == ["Ready"]
                snapshot = horde.humains["h01"].released_state
                assert snapshot.is_file()
                copy = tmp_path / "copy.json"
                assert (await horde.sauver_etat({"h": "h01", "fichier": str(copy)}))["ok"]
                assert json.loads(copy.read_text()) == json.loads(snapshot.read_text())
            finally:
                await browser.close()

    try:
        asyncio.run(run())
    finally:
        horde.journal_f.close()


@contextmanager
def isolated_horde():
    # One fresh journal per generated history, without launching a browser.
    with TemporaryDirectory() as folder:
        horde = make_horde(Path(folder))
        try:
            yield horde
        finally:
            horde.journal_f.close()


@settings(deadline=None)
@given(status=st.sampled_from(["fini", "abandon"]), failures=st.integers(1, 3))
def test_release_retries_only_the_failed_close(status, failures):
    with isolated_horde() as horde:
        world, ctx = fake_world(horde, status)
        ctx.close.side_effect = [OSError("close failed") for _ in range(failures)] + [None]
        request = {"cmd": "release", "h": world.id}

        async def run():
            for _ in range(failures):
                with pytest.raises(OSError, match="close failed"):
                    await horde.traiter(request)
                assert not world.closed and not world.releasing
                assert world.released_state.is_file()
                assert len(engine.lire_journal(horde.dossier)) == 1
            saved = world.released_state
            assert (await horde.traiter(request))["ok"]
            assert (await horde.traiter(request))["ok"]
            assert world.closed and world.released_state == saved
            assert list(saved.parent.iterdir()) == [saved]
            copy = horde.dossier / "copy.json"
            assert (await horde.traiter({"cmd": "save-state", "h": world.id, "fichier": str(copy)}))["ok"]
            assert json.loads(copy.read_text()) == json.loads(saved.read_text())

        asyncio.run(run())
        ctx.storage_state.assert_awaited_once()
        assert ctx.close.await_count == failures + 1
        event, = engine.lire_journal(horde.dossier)
        assert event["type"] == "browser-released" and event["h"] == world.id
        assert horde.dossier / event["state"] == world.released_state


@settings(deadline=None)
@given(attempts=st.integers(1, 4))
def test_busy_save_preserves_the_lock_and_the_previous_file(attempts):
    with isolated_horde() as horde:
        world, ctx = fake_world(horde, "en cours")
        target = horde.dossier / "copy.json"
        target.write_text("previous")
        lock = horde.verrous[world.id]
        request = {"cmd": "save-state", "h": world.id, "fichier": str(target)}
        wait_for = asyncio.wait_for

        async def expire(operation, timeout):
            assert timeout == 10
            return await wait_for(operation, 0)

        async def run():
            async with lock:
                with patch.object(asyncio, "wait_for", expire):
                    for _ in range(attempts):
                        result = await horde.traiter(request)
                        assert not result["ok"] and "occupé" in result["texte"]
                        assert lock.locked() and target.read_text() == "previous"
                        ctx.storage_state.assert_not_awaited()
            assert (await horde.traiter(request))["ok"]
            assert not lock.locked() and json.loads(target.read_text())["cookies"] == []
            ctx.storage_state.assert_awaited_once()

        asyncio.run(run())


@settings(max_examples=12, deadline=None)
@given(actions=st.lists(st.sampled_from(["look", "think", "flag"]), min_size=1, max_size=6))
def test_failed_flush_keeps_the_last_action_in_the_journal(actions):
    with isolated_horde() as horde:
        world, _ = fake_world(horde, "en cours")

        async def act(verb):
            return await horde.traiter({"cmd": "action", "h": world.id, "action": verb, "args": {"texte": "note"}})

        async def run():
            for action in actions[:-1]:
                assert (await act(action))["ok"]
            # Let the real EvidenceStore.flush record a commit failure.
            connection = Mock()
            connection.commit.side_effect = OSError("commit failed")
            world.evidence.connection = connection
            with pytest.raises(RuntimeError, match="commit failed"):
                await act(actions[-1])
            await asyncio.gather(*world.taches)
            assert world.closed
            connection.close.assert_called_once()

        asyncio.run(run())
        *events, error = engine.lire_journal(horde.dossier)
        assert error["type"] == "evidence-storage-error" and error["collection_stopped"]
        assert [(e["type"], e["action"], e["n"]) for e in events] == [
            ("action", action, n) for n, action in enumerate(actions, 1)
        ]


@settings(max_examples=12, deadline=None)
@given(peers=st.lists(st.integers(1, 1000), min_size=1, max_size=5), data=st.data())
def test_network_keeps_peers_when_evidence_is_unavailable(peers, data):
    failed = data.draw(st.integers(0, len(peers)), label="unavailable user")
    counts = peers[:failed] + [0] + peers[failed:]
    with isolated_horde() as horde:
        for index, count in enumerate(counts):
            world, _ = fake_world(horde, hid=f"h{index:02}")
            if count:
                world.requetes["GET localhost/api"] = count
            else:
                world.evidence.failure = OSError("disk unavailable")
        result = asyncio.run(horde.traiter({"cmd": "network"}))
        assert result["ok"]
        lines = result["texte"].splitlines()
        assert len(lines) == len(counts)
        by_user = {line.split()[0]: line for line in lines}
        for index, count in enumerate(counts):
            line = by_user[f"h{index:02}"]
            if count:
                assert line.split()[1:] == [str(count), "GET", "localhost/api"]
            else:
                assert "disk unavailable" in line


def test_release_retries_journal_before_closing_without_recapturing():
    with isolated_horde() as horde:
        world, ctx = fake_world(horde)
        request = {"cmd": "release", "h": world.id}

        async def run():
            with patch.object(horde, "journal", side_effect=OSError("cannot write")):
                with pytest.raises(OSError, match="cannot write"):
                    await horde.traiter(request)
            ctx.close.assert_not_awaited()
            assert not world.releasing and world.released_state.is_file()
            assert (await horde.traiter(request))["ok"]

        asyncio.run(run())
        ctx.storage_state.assert_awaited_once()
        ctx.close.assert_awaited_once()
        event, = engine.lire_journal(horde.dossier)
        assert horde.dossier / event["state"] == world.released_state


def test_release_keeps_browser_if_the_snapshot_became_unreadable():
    with isolated_horde() as horde:
        world, ctx = fake_world(horde)
        ctx.close.side_effect = [OSError("close failed"), None]
        request = {"cmd": "release", "h": world.id}

        async def run():
            with pytest.raises(OSError, match="close failed"):
                await horde.traiter(request)
            saved = world.released_state.read_bytes()
            world.released_state.write_bytes(b"partial")
            result = await horde.traiter(request)
            assert not result["ok"] and "unreadable" in result["texte"]
            assert not world.releasing and not world.closed
            ctx.close.assert_awaited_once()
            world.released_state.write_bytes(saved)
            assert (await horde.traiter(request))["ok"]

        asyncio.run(run())
        ctx.storage_state.assert_awaited_once()
        assert len(engine.lire_journal(horde.dossier)) == 1


@pytest.mark.parametrize("replacement", [{"ready": True}, {"cookies": [], "origins": []}])
def test_release_requires_the_original_snapshot_before_retry_or_copy(replacement):
    with isolated_horde() as horde:
        world, ctx = fake_world(horde)
        ctx.close.side_effect = [OSError("close failed"), None]
        release = {"cmd": "release", "h": world.id}
        dest = horde.dossier / "copy.json"
        copy = {"cmd": "save-state", "h": world.id, "fichier": str(dest)}

        async def run():
            with pytest.raises(OSError, match="close failed"):
                await horde.traiter(release)
            path = world.released_state
            original = json.loads(path.read_text())
            engine.ecrire_json(path, replacement)
            assert not (await horde.traiter(release))["ok"]
            assert not world.closed and not world.releasing
            ctx.close.assert_awaited_once()

            # An equivalent backup (different formatting/key order) is fine.
            path.write_text(json.dumps(dict(reversed(original.items())), indent=4))
            assert (await horde.traiter(release))["ok"]
            assert world.closed
            dest.write_text("keep this")
            engine.ecrire_json(path, replacement)
            assert not (await horde.traiter(copy))["ok"]
            assert dest.read_text() == "keep this"
            engine.ecrire_json(path, original)
            assert (await horde.traiter(copy))["ok"]
            assert json.loads(dest.read_text()) == original

        asyncio.run(run())
        ctx.storage_state.assert_awaited_once()
        assert len(engine.lire_journal(horde.dossier)) == 1
