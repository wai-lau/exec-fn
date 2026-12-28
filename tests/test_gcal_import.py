"""Calendar events coming in: what is read, what is skipped, and the card each one becomes.

Google and the model are faked (no network, no live app). The fake calendar answers page by page
and can fail for one calendar, because an import that loses one calendar must still bring in the
others.
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import gcal  # noqa: E402
import googleapiclient.discovery  # noqa: E402
import helpers  # noqa: E402


class FakeCalendar:
    """service.events().list(...).execute() over {calendar id: [page, ...]}; an exception instead
    of the pages is raised. insert() keeps what it was given."""

    def __init__(self, pages):
        self.pages, self.inserted = pages, []

    def events(self):
        return self

    def list(self, calendarId, pageToken=None, **_):
        def execute():
            pages = self.pages[calendarId]
            if isinstance(pages, Exception):
                raise pages
            i = int(pageToken or 0)
            more = {"nextPageToken": str(i + 1)} if i + 1 < len(pages) else {}
            return {"items": pages[i], **more}
        return SimpleNamespace(execute=execute)

    def insert(self, calendarId, body):
        self.inserted.append((calendarId, body))
        return SimpleNamespace(execute=lambda: {"id": "new", "htmlLink": "https://example.com/e"})


def _event(event_id, summary, start, **over):
    key = "dateTime" if "T" in start else "date"
    return {"id": event_id, "summary": summary, "start": {key: start}, "end": {key: start}, **over}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    monkeypatch.setattr(gcal, "DATA_DIR", tmp_path)
    monkeypatch.setattr(gcal, "_gcal_creds", lambda: None)
    helpers._json_cache.clear()

    def calendar(feeds=(), **pages):
        fake = FakeCalendar(pages)
        monkeypatch.setattr(googleapiclient.discovery, "build", lambda *a, **k: fake)
        monkeypatch.setattr(gcal, "calendar_ids", lambda: list(pages))
        monkeypatch.setattr(gcal, "ics_feeds", lambda: list(feeds))
        return fake

    yield SimpleNamespace(calendar=calendar, dir=tmp_path,
                          cards=lambda: helpers._load_rd()["cards"])
    helpers._json_cache.clear()


def _no_model(monkeypatch):
    """Classify without a model: every event gets the defaults."""
    monkeypatch.setattr(gcal, "_haiku_classify_events", lambda events: events)


# ── reading ──────────────────────────────────────────────────────────────────

def test_every_page_is_read_and_a_series_counts_once(world):
    world.calendar(a=[
        [_event("s1", "standup", "2026-12-01T09:00:00-05:00", recurringEventId="S")],
        [_event("s2", "standup", "2026-12-02T09:00:00-05:00", recurringEventId="S"),
         _event("d", "dentist", "2026-12-03")]])
    raw = gcal._fetch_gcal_raw_full()
    assert [(e["id"], e["is_recurring"]) for e in raw] == [("s1", True), ("d", False)]


def test_two_calendars_are_merged_by_date(world):
    world.calendar(a=[[_event("1", "late", "2026-12-09")]],
                   b=[[_event("2", "early", "2026-12-03", description="d" * 400)]])
    raw = gcal._fetch_gcal_raw_full()
    assert [e["id"] for e in raw] == ["2", "1"]
    assert len(raw[0]["description"]) == 300


def test_a_shared_event_on_two_calendars_counts_once(world):
    world.calendar(a=[[_event("1", "Dinner ", "2026-12-03T19:00:00-05:00")]],
                   b=[[_event("2", "dinner", "2026-12-03T19:00:00-05:00"),
                       _event("3", "dinner", "2026-12-04T19:00:00-05:00")]])
    assert [e["id"] for e in gcal._fetch_gcal_raw_full()] == ["1", "3"]
    assert [e["id"] for e in gcal.fetch_calendar_events()] == ["1", "3"]


def test_an_invitation_turned_down_is_skipped(world):
    no = {"attendees": [{"self": True, "responseStatus": "declined"}]}
    theirs = {"attendees": [{"responseStatus": "declined"}]}
    world.calendar(a=[[_event("1", "party", "2026-12-03", **no),
                       _event("2", "lunch", "2026-12-04", **theirs)]])
    assert [e["id"] for e in gcal._fetch_gcal_raw_full()] == ["2"]
    assert [e["id"] for e in gcal.fetch_calendar_events()] == ["2"]


def test_one_calendar_failing_leaves_the_others(world):
    world.calendar(a=RuntimeError("403"), b=[[_event("1", "lunch", "2026-12-04")]])
    assert [e["id"] for e in gcal._fetch_gcal_raw_full()] == ["1"]
    assert [e["id"] for e in gcal.fetch_calendar_events()] == ["1"]


def test_a_feed_adds_only_what_the_calendars_lack(world, monkeypatch):
    world.calendar(feeds=["bad", "good"], a=[[_event("1", "lunch", "2026-12-04")]])

    def feed(url, days):
        if url == "bad":
            raise OSError("no route")
        return [{"id": "f1", "summary": "Lunch", "start": "2026-12-04T00:00:00+00:00"},
                {"id": "f2", "summary": "match", "start": "2026-12-02T00:00:00+00:00"}]
    monkeypatch.setattr(gcal, "_fetch_ics_events", feed)
    assert [e["id"] for e in gcal.fetch_calendar_events()] == ["f2", "1"]    # by date


def test_a_feed_keeps_only_events_in_the_window(monkeypatch):
    now = datetime.now(timezone.utc)

    def vevent(uid, start):
        return f"BEGIN:VEVENT\r\nUID:{uid}\r\nSUMMARY:{uid}\r\n{start}\r\nEND:VEVENT\r\n"
    ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n" + "".join([
        vevent("past", f"DTSTART:{now - timedelta(days=2):%Y%m%dT%H%M%SZ}"),
        vevent("timed", f"DTSTART:{now + timedelta(days=2):%Y%m%dT%H%M%SZ}"),
        vevent("allday", f"DTSTART;VALUE=DATE:{now + timedelta(days=3):%Y%m%d}"),
        vevent("naive", f"DTSTART:{now + timedelta(days=4):%Y%m%dT%H%M%S}"),
        "BEGIN:VEVENT\r\nUID:nostart\r\nEND:VEVENT\r\n",
        vevent("late", f"DTSTART:{now + timedelta(days=40):%Y%m%dT%H%M%SZ}"),
    ]) + "END:VCALENDAR\r\n"

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return ics.encode()
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: Response())
    assert [e["id"] for e in gcal._fetch_ics_events("https://example.com", 30)] == \
        ["timed", "allday", "naive"]


# ── events into cards ────────────────────────────────────────────────────────

def test_an_event_becomes_a_backlog_card(world, monkeypatch):
    _no_model(monkeypatch)
    world.calendar(a=[[_event("g1", "Concert", "2026-12-03T19:30:00-05:00",
                              description="row F", location="the hall"),
                       _event("g2", "Day off", "2026-12-04")]])
    assert gcal.import_gcal_cards() == {"imported": 2, "raw_count": 2, "skipped_dupes": 0}
    concert, day_off = world.cards()
    assert (concert["title"], concert["column"], concert["gcal_id"]) == ("Concert", "rd", "g1")
    assert concert["due_date"] == "2026-12-03T19:30"    # the clock time pins its block later
    assert concert["notes"] == "row F\nlocation: the hall"
    assert (day_off["due_date"], day_off["notes"]) == ("2026-12-04", "")
    assert concert["id"] != day_off["id"]
    assert len(json.loads((world.dir / "gcal_events_raw.json").read_text())) == 2


def test_a_second_import_adds_nothing(world, monkeypatch):
    _no_model(monkeypatch)
    world.calendar(a=[[_event("g1", "Concert", "2026-12-03")]])
    gcal.import_gcal_cards()
    asked = []
    monkeypatch.setattr(gcal, "_haiku_classify_events", lambda ev: asked.extend(ev) or ev)
    assert gcal.import_gcal_cards() == {"imported": 0, "raw_count": 1, "skipped_dupes": 1}
    assert len(world.cards()) == 1 and asked == []      # known events cost no model call


def test_changes_made_while_the_model_answers_are_kept(world, monkeypatch):
    """The classify call runs outside the lock, so the board can change under it."""
    world.calendar(a=[[_event("g1", "Concert", "2026-12-03"), _event("g2", "Gym", "2026-12-04")]])

    def classify(events):
        helpers._save_rd({"columns": [], "cards": [{"id": "x", "title": "mine", "column": "rd"},
                                                   {"id": "y", "gcal_id": "g1", "column": "hq"}]})
        return events
    monkeypatch.setattr(gcal, "_haiku_classify_events", classify)
    assert gcal.import_gcal_cards()["imported"] == 1
    assert [c.get("gcal_id") for c in world.cards()] == [None, "g1", "g2"]


def _model(text):
    def create(**kw):
        if isinstance(text, Exception):
            raise text
        return SimpleNamespace(content=[SimpleNamespace(text=text)])
    return SimpleNamespace(messages=SimpleNamespace(create=create))


DEFAULTS = (True, None, "Interfacing")


@pytest.mark.parametrize("answer, first", [
    ('[{"i":0,"is_reminder":false,"recur_type":"week","category":"Self"}]',
     (False, "week", "Self")),
    ('```json\n[{"i":0,"is_reminder":false}]\n```', (False, None, "Interfacing")),
    ('[{"i":7,"is_reminder":false},{"is_reminder":false}]', DEFAULTS),   # no such event
    ("I can't do that", DEFAULTS),
    (RuntimeError("529 overloaded"), DEFAULTS),
])
def test_whatever_the_model_says_every_event_gets_a_kind(answer, first):
    batch = [{"summary": "a", "start": "2026-12-03"}, {"summary": "b", "start": "2026-12-04"}]
    gcal._haiku_classify_batch(_model(answer), batch)
    kinds = [(e["is_reminder"], e["recur_type"], e["category"]) for e in batch]
    assert kinds == [first, DEFAULTS]


def test_many_events_are_asked_about_in_batches(monkeypatch):
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", lambda: None)
    sizes = []
    monkeypatch.setattr(gcal, "_haiku_classify_batch", lambda _, batch: sizes.append(len(batch)))
    events = [{"summary": str(i)} for i in range(51)]
    assert gcal._haiku_classify_events(events) is events and sizes == [25, 25, 1]


def test_the_model_is_shown_each_event(monkeypatch):
    asked = []
    model = _model("[]")
    model.messages.create = lambda **kw: asked.append(kw["messages"][0]["content"])
    gcal._haiku_classify_batch(model, [
        {"summary": "gym", "start": "2026-12-03T10:00:00", "is_recurring": True,
         "location": "hall"},
        {"summary": "lunch", "start": "2026-12-04"}])
    assert "0: gym [recurring] @ hall (2026-12-03)\n1: lunch (2026-12-04)" in asked[0]


# ── signing in to Google ─────────────────────────────────────────────────────

@pytest.fixture
def sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(gcal, "GCAL_CONFIG_DIR", tmp_path / "gcal")
    monkeypatch.setattr(gcal, "GCAL_TOKEN_PATH", tmp_path / "gcal" / "token.json")
    monkeypatch.setattr(gcal, "GCAL_CREDS_PATH", tmp_path / "gcal" / "credentials.json")
    monkeypatch.setattr(gcal, "_gcal_pending_state", {})
    codes = []
    flow = SimpleNamespace(fetch_token=lambda code: codes.append(code),
                           credentials=SimpleNamespace(to_json=lambda: '{"token": "new"}'))
    return SimpleNamespace(flow=flow, codes=codes, token=gcal.GCAL_TOKEN_PATH)


@pytest.mark.parametrize("pending, state", [
    ({}, ""), ({}, "s"), ({"state": "s"}, "s"),     # nothing started, or no flow kept
    ({"state": "s", "flow": True}, "other"), ({"state": "s", "flow": True}, "")])
def test_a_sign_in_nobody_started_here_is_refused(sign_in, pending, state):
    if "flow" in pending:
        pending = {**pending, "flow": sign_in.flow}
    gcal._gcal_pending_state.update(pending)
    with pytest.raises(RuntimeError):
        gcal.gcal_complete_auth("code", state)
    assert sign_in.codes == [] and not sign_in.token.exists()


def test_a_sign_in_saves_the_token_once(sign_in):
    gcal._gcal_pending_state.update(state="s", flow=sign_in.flow)
    gcal.gcal_complete_auth("code", "s")
    assert sign_in.codes == ["code"] and json.loads(sign_in.token.read_text()) == {"token": "new"}
    with pytest.raises(RuntimeError):       # the same link again
        gcal.gcal_complete_auth("code", "s")


def test_without_credentials_the_error_says_what_is_missing(sign_in):
    with pytest.raises(RuntimeError, match="credentials.json"):
        gcal.gcal_start_auth()
    with pytest.raises(RuntimeError, match="not authenticated"):
        gcal._gcal_creds()


@pytest.mark.parametrize("expired, refresh_token, saved", [
    (True, "r", "new"), (False, "r", "old"), (True, None, "old")])
def test_an_expired_token_is_renewed_and_saved(sign_in, monkeypatch, expired, refresh_token, saved):
    from google.oauth2.credentials import Credentials
    sign_in.token.parent.mkdir()
    sign_in.token.write_text('{"token": "old"}')
    creds = SimpleNamespace(expired=expired, refresh_token=refresh_token, renewed=False,
                            to_json=lambda: '{"token": "new"}')
    creds.refresh = lambda request: setattr(creds, "renewed", True)
    monkeypatch.setattr(Credentials, "from_authorized_user_file", lambda path: creds)
    assert gcal._gcal_creds() is creds
    assert creds.renewed is (saved == "new")
    assert json.loads(sign_in.token.read_text())["token"] == saved


# ── cards into events, and the short list for the morning ────────────────────

@pytest.mark.parametrize("start, end, sent", [
    ("2026-12-31", None, ({"date": "2026-12-31"}, {"date": "2027-01-01"})),
    ("2026-12-03", "2026-12-05", ({"date": "2026-12-03"}, {"date": "2026-12-05"})),
    ("2026-12-03T23:30", None, ("2026-12-03T23:30", "2026-12-04T00:30:00")),
    ("2026-12-03T10:00", "2026-12-03T10:15", ("2026-12-03T10:00", "2026-12-03T10:15")),
])
def test_a_new_event_gets_an_end(world, start, end, sent):
    fake = world.calendar(a=[[]])
    assert gcal.create_gcal_event("t", start, end)["ok"] is True
    body = fake.inserted[0][1]
    want = [w if isinstance(w, dict) else {"dateTime": w, "timeZone": "America/New_York"}
            for w in sent]
    assert [body["start"], body["end"]] == want
    assert "description" not in body


def test_near_days_are_named_and_far_ones_dated(world, monkeypatch):
    near, far = date.today() + timedelta(days=6), date.today() + timedelta(days=7)
    monkeypatch.setattr(gcal, "fetch_calendar_events", lambda: [
        {"id": "1", "summary": "a", "start": near.isoformat()},
        {"id": "2", "summary": "b", "start": f"{near.isoformat()}T09:00:00-05:00"},
        {"id": "3", "summary": "c", "start": f"{far.isoformat()}T12:00:00-05:00"},
        {"id": "4", "summary": "d", "start": "soon"}])
    omens = gcal.fetch_omens()
    assert [e["date"] for e in omens["events"]] == [
        near.strftime("%A"), near.strftime("%A 9AM"), f"{far:%B} {far.day} 12PM", "soon"]
    assert json.loads((world.dir / "omens.json").read_text()) == omens


# ── what is already on the board ─────────────────────────────────────────────

@pytest.mark.parametrize("here", [
    {"title": "gym ", "due_date": "2026-12-08T10:00"},              # the next of a repeating card
    {"title": "Gym", "due_date": None, "scheduled_day": "2026-12-08", "column": "hq"},
    {"title": "Gym", "due_date": "2026-12-08", "column": "archives"}])      # done ahead of time
def test_a_date_of_a_series_already_on_the_board_is_not_added_again(world, monkeypatch, here):
    """Each date of a series has its own id, so the id alone never matched."""
    _no_model(monkeypatch)
    card = {"id": "c1", "column": "rd", "gcal_id": "S_1", **here}
    helpers._save_rd({"columns": [], "cards": [card]})
    world.calendar(a=[[_event("S_8", "Gym", "2026-12-08T10:00:00-05:00", recurringEventId="S")]])
    assert gcal.import_gcal_cards()["imported"] == 0
    assert [c["id"] for c in world.cards()] == ["c1"]


def test_the_same_title_on_another_day_or_with_no_day_is_added(world, monkeypatch):
    _no_model(monkeypatch)
    helpers._save_rd({"columns": [], "cards": [
        {"id": "a", "title": "Gym", "column": "rd", "due_date": "2026-12-01"},
        {"id": "b", "title": "Gym", "column": "rd"}, {"id": "c", "column": "rd"}]})
    world.calendar(a=[[_event("S_8", "Gym", "2026-12-08", recurringEventId="S")]])
    assert gcal.import_gcal_cards()["imported"] == 1


def test_an_imported_card_keeps_its_kind_and_is_logged(world, monkeypatch):
    def classify(events):
        events[0].update(is_reminder=False, recur_type="week", category="Self")
        return events
    monkeypatch.setattr(gcal, "_haiku_classify_events", classify)
    monkeypatch.setattr("time.time", lambda: 1_790_000_000.0)       # all in one millisecond
    world.calendar(a=[[_event(str(i), f"e{i}", f"2026-12-0{i}") for i in (1, 2, 3)]])
    gcal.import_gcal_cards()
    first, second, third = world.cards()
    kind = ("is_reminder", "recur_type", "category", "estimated_time")
    assert [first[k] for k in kind] == [False, "week", "Self", 30]
    assert [second[k] for k in kind] == [True, None, "Interfacing", 30]     # an FYI unless told so
    assert len({c["id"] for c in (first, second, third)}) == 3
    assert [c["order"] for c in (first, second, third)] == [-1, -2, -3]
    assert [(e["action"], e["title"], e["due_date"]) for e in helpers.get_rd_log()] == [
        ("imported", "e3", "2026-12-03"), ("imported", "e2", "2026-12-02"),
        ("imported", "e1", "2026-12-01")]


@pytest.mark.parametrize("read, back, ahead", [
    (gcal.fetch_calendar_events, 5, 30), (gcal._fetch_gcal_raw_full, 0, 365)])
def test_the_days_asked_for(world, read, back, ahead):
    fake, asked = world.calendar(a=[[]]), {}
    fake.list = lambda **kw: asked.update(kw) or SimpleNamespace(execute=lambda: {"items": []})
    read()
    now = datetime.now(timezone.utc)
    for key, days in (("timeMin", -back), ("timeMax", ahead)):
        off = datetime.fromisoformat(asked[key]) - (now + timedelta(days=days))
        assert abs(off) < timedelta(minutes=5)
    assert asked["singleEvents"] is True        # a series comes as its dates, not as one rule


def test_one_event_in_two_calendars_or_twice_in_a_feed_is_read_once(world, monkeypatch):
    world.calendar(feeds=["feed"], a=[[_event("1", "Gym", "2026-12-08")]],
                   b=[[_event("2", "gym", "2026-12-08")]])
    twice = {"id": "3", "summary": "Tea", "start": "2026-12-09", "description": ""}
    monkeypatch.setattr(gcal, "_fetch_ics_events", lambda url, days: [twice, dict(twice, id="4")])
    assert [e["id"] for e in gcal.fetch_calendar_events()] == ["1", "3"]


def test_an_answer_about_an_event_that_is_not_there_is_left_out():
    """The model numbers the events itself, and one number too far must not lose the others."""
    said = ('[{"i": 2, "category": "Hobby"}, {"category": "Hobby"}, {"i": -1, "category": "Hobby"},'
            ' {"i": 0, "category": "Social"}]')
    client = SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kw: SimpleNamespace(content=[SimpleNamespace(text=said)])))
    batch = [{"summary": "a", "start": "2026-12-08"}, {"summary": "b", "start": "2026-12-08"}]
    gcal._haiku_classify_batch(client, batch)
    assert [(e["category"], e["is_reminder"]) for e in batch] == [
        ("Social", True), ("Interfacing", True)]
