"""第 19 轮加固回归：成员/群/最近群聊容量、持久化清洗、OneBot 主机校验与请求安全。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bigrobot_relations_core.store import (
    MAX_GROUPS,
    MAX_LAST_SPEAKERS,
    MAX_MEMBERS,
    MAX_RECENT_GROUPS,
    MAX_RECENT_MESSAGES,
    RelationsStore,
)
from main import BigRobotRelationsPlugin, _normalize_onebot_host


def test_ensure_member_and_remember_member_respect_max_members():
    s = RelationsStore()
    for i in range(MAX_MEMBERS + 20):
        s.add_note("g1", str(i), f"特点{i}")
    assert MAX_MEMBERS - 50 < len(s.members) <= MAX_MEMBERS
    assert len(s.members) < MAX_MEMBERS + 1
    s.remember_member("g1", "new-user", "新人")
    assert len(s.members) <= MAX_MEMBERS
    assert s.get_member("g1", "new-user") is not None
    assert s.get_member("g1", "0") is None


def test_groups_and_recent_groups_caps_stay_exact():
    s = RelationsStore()
    for i in range(MAX_GROUPS + 7):
        s._ensure_group(f"g{i}", name=f"群{i}")
    assert MAX_GROUPS - 50 < len(s.groups) <= MAX_GROUPS
    assert "g0" not in s.groups and f"g{MAX_GROUPS + 6}" in s.groups
    for i in range(MAX_RECENT_GROUPS):
        assert s.record_recent_message(f"g{i}", "1", "小林", f"消息{i}") is True
    assert len(s.recent) == MAX_RECENT_GROUPS
    assert s.record_recent_message("brand-new", "1", "小林", "新群消息") is True
    # 修复 off-by-one：80 个群再加 1 个应仍保留 80 个，而不是一次删掉两个群
    assert len(s.recent) == MAX_RECENT_GROUPS
    assert "brand-new" in s.recent and "g0" not in s.recent
    assert s.build_recent_block("brand-new")


def test_load_dict_caps_and_whitelists_everything():
    members = {}
    for i in range(MAX_MEMBERS + 5):
        members[f"g:{i}"] = {
            "user_id": str(i), "scope_id": "g", "name": f"用户{i}", "updated": i,
            "aliases": [f"a{k}" for k in range(10)], "notes": [f"n{k}" for k in range(20)],
            "extra": "drop-me", "title": 123, "msg_count": "oops", "first_seen": float("nan"),
        }
    groups = {f"g{i}": {"name": "群", "notes": ["x"] * 20, "updated": i, "extra": 1} for i in range(MAX_GROUPS + 5)}
    last = {f"group_{i}": {"user_id": str(i), "name": "人", "at": i} for i in range(MAX_LAST_SPEAKERS + 10)}
    recent = {
        f"g{i}": [{"name": "人", "text": f"消息{k}", "kind": "text", "ts": i} for k in range(MAX_RECENT_MESSAGES + 5)]
        for i in range(MAX_RECENT_GROUPS + 5)
    }
    s = RelationsStore()
    s.load_dict({
        "members": members, "groups": groups, "last_speaker": last, "recent": recent,
        "stats": {"names_seen": True, "notes_added": -3, "aliases_added": "8", "recalls": 5},
    })
    assert len(s.members) == MAX_MEMBERS and len(s.groups) == MAX_GROUPS
    assert len(s.last_speaker) == MAX_LAST_SPEAKERS and len(s.recent) == MAX_RECENT_GROUPS
    assert set(s.members["g:5"]) == {
        "user_id", "scope_id", "name", "aliases", "notes", "updated", "first_seen", "last_seen", "msg_count",
    }
    m = s.members["g:5"]
    assert len(m["aliases"]) == 3 and len(m["notes"]) == 12
    assert m["first_seen"] == 0.0 and m["msg_count"] == 0
    assert "title" not in m and "extra" not in m
    assert len(s.groups["g5"]["notes"]) == 8 and "extra" not in s.groups["g5"]
    assert len(s.recent["g5"]) == MAX_RECENT_MESSAGES
    assert s.stats["names_seen"] == 0 and s.stats["notes_added"] == 0
    assert s.stats["aliases_added"] == 0 and s.stats["recalls"] == 5


def test_forget_member_keeps_other_users_last_speaker():
    s = RelationsStore()
    s.remember_member("100", "2001", "小林")
    s.remember_member("100", "2002", "小周")
    s.set_last_speaker("group_100", "2002", "小周")
    assert s.forget_member("100", "2001") is True
    assert s.last_speaker["group_100"]["user_id"] == "2002"
    s.set_last_speaker("group_100", "2002", "小周")
    s.forget_member("100", "2002")
    assert "group_100" not in s.last_speaker


@pytest.mark.parametrize("raw,expected", [
    ("", ""), ("0.0.0.0", "127.0.0.1"), ("::", "127.0.0.1"), ("[::]", "127.0.0.1"),
    ("::1", "[::1]"), ("[::1]", "[::1]"), ("2001:db8::1", "[2001:db8::1]"),
    ("127.0.0.1", "127.0.0.1"), ("localhost", "localhost"), ("Example.COM", "Example.COM"),
    ("a\\b", ""), ("a\nb", ""), ("a\x00b", ""), ("a%2fb", ""), ("[::1", ""), ("::1]", ""),
    ("[1::2::3]", ""), ("[fe80::1%25eth0]", ""), ("a..b", ""), ("-bad.com", ""),
    ("bad-.com", ""), ("a_b.com", ""), ("x" * 64 + ".com", ""), (("a" * 60 + ".") * 5, ""),
])
def test_normalize_onebot_host_accepts_only_safe_hosts(raw, expected):
    assert _normalize_onebot_host(raw) == expected


class _Recorder(BaseHTTPRequestHandler):
    hits: list = []
    status = 200
    location = ""
    payload = {"retcode": 0, "data": {"messages": []}}

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        type(self).hits.append({
            "path": self.path,
            "auth": self.headers.get("Authorization"),
            "body": body.decode("utf-8", "replace"),
            "host": self.headers.get("Host"),
        })
        self.send_response(self.status)
        if self.location:
            self.send_header("Location", self.location)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(self.payload).encode("utf-8"))

    def log_message(self, *args):
        pass


def _start_server(status=200, location="", payload=None):
    cls = type("Handler", (_Recorder,), {
        "hits": [], "status": status, "location": location,
        "payload": payload if payload is not None else {"retcode": 0, "data": {"messages": []}},
    })
    srv = ThreadingHTTPServer(("127.0.0.1", 0), cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, cls, srv.server_address[1]


def _plugin_for(url, token="secret-token"):
    p = BigRobotRelationsPlugin()
    p._state_loaded = True
    p._resolve_onebot_http = lambda: (url, token)
    return p


def test_fetch_group_history_does_not_follow_redirect_and_never_leaks_token():
    target_srv, target_cls, target_port = _start_server(200)
    redirect_srv, redirect_cls, redirect_port = _start_server(
        302, location=f"http://127.0.0.1:{target_port}/steal"
    )
    try:
        p = _plugin_for(f"http://127.0.0.1:{redirect_port}")
        with pytest.raises(RuntimeError, match="302"):
            p._fetch_group_history_sync("123456", 5)
        assert target_cls.hits == [], "不得跟随重定向把带 token 的请求发到第二台服务器"
        assert len(redirect_cls.hits) == 1
        hit = redirect_cls.hits[0]
        assert hit["path"] == "/get_group_msg_history"
        assert hit["auth"] == "Bearer secret-token"
        assert json.loads(hit["body"]) == {"group_id": 123456, "count": 5}
    finally:
        redirect_srv.shutdown()
        target_srv.shutdown()


def test_fetch_group_history_ignores_env_proxy_and_parses_json(monkeypatch):
    srv, cls, port = _start_server(200, payload={"retcode": 0, "data": {"messages": []}})
    try:
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("no_proxy", "")
        p = _plugin_for(f"http://127.0.0.1:{port}", token="")
        result = p._fetch_group_history_sync("123456", 3)
        assert result["ok"] is True and result["count"] == 0
        assert len(cls.hits) == 1 and cls.hits[0]["auth"] is None
    finally:
        srv.shutdown()
