"""/exec and /privacy: the public pages Google's OAuth verification reads
(routes_legal.py). Google rejects the app unless the homepage names it EXEC
and states its purpose, and the privacy policy sits at a different URL."""


def test_exec_homepage_is_public_and_names_the_app(client):
    r = client.get("/exec")
    assert r.status_code == 200
    assert "<h1 class=\"legal-title\">EXEC</h1>" in r.text
    assert 'href="/privacy"' in r.text
    assert "Google Calendar" in r.text


def test_privacy_policy_is_public_and_states_limited_use(client):
    r = client.get("/privacy")
    assert r.status_code == 200
    assert "calendar.events" in r.text
    assert "Limited Use" in r.text
    assert "Anthropic" in r.text
