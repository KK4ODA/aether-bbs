"""
tests/test_mbl_forwarding.py

MBL/RLI bulletin forwarding (issue #28): the line reader, the S command
parser, a scripted BPQ-like neighbour in both directions, and two Aether
BBSs forwarding to each other with MBL over TCP and on the air.
"""

import queue
import socket
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from core.config import ForwardingNeighbourConfig  # noqa: E402
from core.events import EventBus  # noqa: E402
from test_aether import _wait  # noqa: E402
from test_rf_forwarding import FakeModemWithPeer, _setup, _stores  # noqa: E402


# ── Pieces ─────────────────────────────────────────────────────────────

def test_parse_sid():
    from bbs.mbl import our_sid, parse_sid
    assert parse_sid("[BPQ-6.0.24.1-B2FWIHJM$]") == "B2FWIHJM$"
    assert parse_sid("[XR-505c-HM$]\r") == "HM$"
    assert parse_sid("de N0BBS>") is None
    assert parse_sid("[not a sid]") is None
    sid = our_sid()
    assert sid.startswith("[AETHER-") and parse_sid(sid) == "H$"


def test_parse_send():
    from bbs.mbl import parse_send
    assert parse_send("SB WX @ USA < W1AW $99_N0BBS") == (
        "B", "WX", "USA", "W1AW", "99_N0BBS")
    # any order, marks with or without a space, no @
    assert parse_send("SP N0XYZ $5301_PN0FWD <PN0FWD") == (
        "P", "N0XYZ", "", "PN0FWD", "5301_PN0FWD")
    assert parse_send("SB ALL < W1AW @WW $ 12AB") == ("B", "ALL", "WW", "W1AW", "12AB")


class _FakeSock:
    """Hands SocketLines its data in the chunks given."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = b""

    def settimeout(self, t):
        self.timeout = t

    def recv(self, n):
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if chunk is None:
            raise socket.timeout()
        return chunk

    def sendall(self, data):
        self.sent += data


def test_socket_lines_split_on_any_line_end():
    from bbs.mbl import SocketLines
    lines = SocketLines(_FakeSock([b"one\r", b"\ntwo\nthree\r\r", b"four\r\n"]))
    got = [lines.recv(1) for _ in range(5)]
    # CR LF split across reads is one line end; CR CR is a blank line
    assert got == ["one", "two", "three", "", "four"]
    assert lines.recv(1) is None and lines.closed


def test_socket_lines_drop_telnet_commands_and_return_prompts():
    from bbs.mbl import SocketLines
    iac = bytes([255, 251, 1, 255, 253, 3])     # IAC WILL ECHO, IAC DO SGA
    lines = SocketLines(_FakeSock([iac + b"user:", None, b"ok\r"]))
    # a prompt with no line end comes back once the line goes quiet
    assert lines.recv(5, prompt_after=0.1) == "user:"
    assert lines.recv(5) == "ok"


def test_message_body_keeps_r_lines_and_escapes_ex(tmp_path):
    from bbs.bulletins import BulletinForwarder
    from bbs.mbl import MBLSession
    cfg, store, bbs = _stores(tmp_path, "a")
    cfg.station.bbs_callsign = "KK4ODA-10"
    fwd = BulletinForwarder(cfg, store, bbs, EventBus())
    s = MBLSession(fwd, ForwardingNeighbourConfig(bbs_callsign="N0BBS"),
                   lambda line: None, lambda timeout=0: None, caller=True)
    own = s._message_lines({"id": "AB12", "subject": "Hi", "body": b"a\n/ex\nb"})
    assert own[0] == "Hi" and own[1].startswith("R:") and "@:KK4ODA " in own[1]
    assert own[2:] == ["", "a", " /ex", "b"]
    relayed = s._message_lines({"id": "9_W1AW", "subject": "x",
                                "body": "R:261224/0900Z @:W1AW\n\ntext"})
    assert relayed[1].startswith("R:") and relayed[2].startswith("R:261224")


# ── A scripted BPQ neighbour ───────────────────────────────────────────

class ScriptedPeer:
    """A TCP peer that runs *script(conn_io)* on the first connection."""

    def __init__(self, script):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.error = None
        self.done = threading.Event()
        self._script = script
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            conn, _ = self.sock.accept()
            conn.settimeout(10)
            self._script(_PeerIO(conn))
        except Exception as e:      # reported by the test
            self.error = e
        finally:
            self.done.set()

    def close(self):
        self.sock.close()


class _PeerIO:
    def __init__(self, conn):
        self.conn = conn
        self.buf = b""
        self.heard = []

    def say(self, text, end="\r"):
        self.conn.sendall((text + end).encode())

    def line(self) -> str:
        while b"\r" not in self.buf:
            chunk = self.conn.recv(4096)
            if not chunk:
                raise EOFError(f"closed; heard {self.heard}")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\r", 1)
        text = line.decode().lstrip("\n")
        self.heard.append(text)
        return text

    def expect(self, prefix) -> str:
        text = self.line()
        assert text.startswith(prefix), f"expected {prefix!r}, got {text!r}"
        return text

    def until(self, end) -> list:
        lines = []
        while True:
            text = self.line()
            if text.upper() == end.upper():
                return lines
            lines.append(text)


def _caller_setup(tmp_path, port, **kw):
    from bbs.bulletins import BulletinForwarder
    cfg, store, bbs = _stores(tmp_path, "a")
    cfg.station.bbs_callsign = "KK4ODA-10"
    fwd = BulletinForwarder(cfg, store, bbs, EventBus())
    nbr = ForwardingNeighbourConfig(bbs_callsign="N0BBS", host="127.0.0.1",
                                    port=port, protocol="MBL", **kw)
    return fwd, nbr, store, bbs


def test_calling_a_bpq_bbs_over_telnet(tmp_path):
    """Log in to a BPQ telnet port, send ours, take theirs, refuse an SP."""
    seen = {}

    def bpq(io):
        io.say("user:", end="")
        seen["user"] = io.line()
        io.say("password:", end="")
        seen["password"] = io.line()
        io.say("Connected to N0BBS's Telnet Server\r\n", end="")
        seen["command"] = io.line()
        io.say("[BPQ-6.0.24.1-B2FWIHJM$]")
        io.say("Hello KK4ODA. Latest Message is 1234")
        io.say("de N0BBS>\r\n", end="")
        seen["sid"] = io.expect("[AETHER-")
        io.say(">")
        seen["offer"] = io.expect("SB ")
        io.say("OK")
        seen["message"] = io.until("/EX")
        io.say(">")
        io.expect("F>")
        io.say("SB WX @ USA < W1AW $99_N0BBS")
        io.expect("OK")
        for text in ("Weather net tonight", "R:261225/1601Z 99@N0BBS.#MN.USA.NOAM BPQ6",
                     "", "Net at 2000Z", "/ex"):
            io.say(text)
        io.expect("F>")
        io.say("SP N0XYZ @ N0BBS < W1AW $100_N0BBS")
        seen["refusal"] = io.expect("NO")
        io.expect("F>")
        io.say("*** DONE")
        io.conn.close()

    peer = ScriptedPeer(bpq)
    try:
        fwd, nbr, store, bbs = _caller_setup(
            tmp_path, peer.port, password="secret", login_command="BBS")
        mid = bbs.save_bulletin("KK4ODA-1", "ALL", "Test bulletin", b"line 1\nline 2",
                                area="ALL")
        fwd._forward_with(nbr)
        assert peer.done.wait(10)
        assert peer.error is None, peer.error
    finally:
        peer.close()

    assert seen["user"] == "KK4ODA" and seen["password"] == "secret"
    assert seen["command"] == "BBS"
    assert seen["offer"] == f"SB ALL @ WW < KK4ODA ${mid}"
    msg = seen["message"]
    assert msg[0] == "Test bulletin" and msg[1].startswith("R:")
    assert msg[2:] == ["", "line 1", "line 2"]
    assert seen["refusal"].startswith("NO")
    assert bbs.already_seen(mid, "N0BBS")

    got = store.get_message("99_N0BBS")
    assert got and got["is_bulletin"] and got["area"] == "WX"
    assert got["subject"] == "Weather net tonight" and got["from_call"] == "W1AW"
    body = got["body"].decode() if isinstance(got["body"], bytes) else got["body"]
    assert body.startswith("R:261225/1601Z") and "Net at 2000Z" in body
    assert not store.has_message("100_N0BBS")     # personal mail is refused


def test_a_neighbour_without_bids_is_not_forwarded_to(tmp_path):
    def old_bbs(io):
        io.say("[OLD-1.0-H]")
        io.say(">")
        io.expect("***")
        io.conn.close()

    peer = ScriptedPeer(old_bbs)
    try:
        fwd, nbr, store, bbs = _caller_setup(tmp_path, peer.port)
        mid = bbs.save_bulletin("KK4ODA", "ALL", "x", b"y", area="ALL")
        fwd._forward_with(nbr)
        assert peer.done.wait(10) and peer.error is None, peer.error
        assert not bbs.already_seen(mid, "N0BBS")
    finally:
        peer.close()


def _server(tmp_path, **nbr):
    from bbs.bulletins import BulletinForwardingServer
    cfg, store, bbs = _stores(tmp_path, "b")
    cfg.station.bbs_callsign = "KK4ODA-10"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg.bbs.forwarding.server_enabled = True
    cfg.bbs.forwarding.server_port = port
    cfg.bbs.forwarding.server_bind = "127.0.0.1"
    cfg.bbs.forwarding_neighbours = [ForwardingNeighbourConfig(
        bbs_callsign="N0BBS", protocol="MBL", **nbr)]
    server = BulletinForwardingServer(cfg, store, bbs, EventBus())
    server.start()
    return server, port, store, bbs


def _connect(port) -> _PeerIO:
    conn = socket.create_connection(("127.0.0.1", port), timeout=10)
    return _PeerIO(conn)


def test_a_bpq_bbs_calling_this_one(tmp_path):
    """BPQ logs in to the forwarding port, sends a bulletin, takes ours."""
    server, port, store, bbs = _server(tmp_path, password="pw")
    try:
        mine = bbs.save_bulletin("KK4ODA", "WX", "Storm watch", b"Take cover", area="WX")
        io = _connect(port)
        io.say("N0BBS")
        io.conn.settimeout(10)
        prompt = io.conn.recv(100)
        assert b"Password" in prompt
        io.say("pw")
        io.expect("[AETHER-")
        io.expect("Aether BBS")
        io.expect("de KK4ODA>")
        io.say("[BPQ-6.0.24.1-B2FWIHJM$]")
        io.expect(">")
        io.say("SB ALL @ WW < W1AW $77_N0BBS")
        io.expect("OK")
        io.say("Swapfest Saturday")
        io.say("R:261225/1500Z 77@N0BBS BPQ6")
        io.say("")
        io.say("Doors open 8am\x1a")
        io.expect(">")
        io.say("SB ALL @ WW < W1AW $77_N0BBS")     # again: a duplicate
        assert io.expect("NO").startswith("NO")
        io.expect(">")
        io.say("F>")
        offer = io.expect("SB ")
        assert offer == f"SB WX @ WW < KK4ODA ${mine}"
        io.say("NO - BID")
        io.say("F>")
        io.expect("*** DONE")
    finally:
        server.stop()
    got = store.get_message("77_N0BBS")
    body = got["body"].decode() if isinstance(got["body"], bytes) else got["body"]
    assert got["subject"] == "Swapfest Saturday"
    assert body.endswith("Doors open 8am")
    assert bbs.already_seen(mine, "N0BBS")


@pytest.mark.parametrize("login,password", [("W9ZZZ", None), ("N0BBS", "wrong")])
def test_strangers_and_wrong_passwords_are_refused(tmp_path, login, password):
    server, port, store, bbs = _server(tmp_path, password="pw")
    try:
        io = _connect(port)
        io.say(login)
        if password:
            assert b"Password" in io.conn.recv(100)
            io.say(password)
        assert io.expect("***").startswith("***")
    finally:
        server.stop()


def test_aether_bbss_forward_to_each_other_with_mbl_over_tcp(tmp_path):
    """Aether BBS on both ends: A logs in to B's forwarding port."""
    from bbs.bulletins import BulletinForwarder
    server, port, b_store, b_bbs = _server(tmp_path, password="pw")
    server._config.bbs.forwarding_neighbours[0].bbs_callsign = "W1AAA"
    try:
        a_cfg, a_store, a_bbs = _stores(tmp_path, "a")
        a_cfg.station.bbs_callsign = "W1AAA-10"
        a_mid = a_bbs.save_bulletin("W1AAA", "ALL", "from A", b"x", area="ALL")
        b_mid = b_bbs.save_bulletin("KK4ODA", "WX", "from B", b"y", area="WX")
        nbr = ForwardingNeighbourConfig(bbs_callsign="KK4ODA-10", host="127.0.0.1",
                                        port=port, protocol="MBL", password="pw")
        BulletinForwarder(a_cfg, a_store, a_bbs, EventBus())._forward_with(nbr)
        assert _wait(lambda: b_store.has_message(a_mid), 5)
        assert a_store.has_message(b_mid)
    finally:
        server.stop()


# ── On the air ─────────────────────────────────────────────────────────

class _MBLModemWithPeer(FakeModemWithPeer):
    def _run_peer(self, caller):
        from bbs.bulletins import BulletinForwardingServer
        cfg, store, bbs = self.peer
        server = BulletinForwardingServer(cfg, store, bbs, EventBus())

        def recv(timeout=10):
            try:
                return self.to_peer.get(timeout=min(timeout, 10))
            except queue.Empty:
                return None

        self.peer_result = server.serve_mbl(
            send=lambda line: self.send_data((line + "\r").encode()),
            recv=recv, neighbour=cfg.bbs.forwarding_neighbours[0])
        self.peer_done.set()


def test_mbl_forwarding_on_the_air(tmp_path, monkeypatch):
    import test_rf_forwarding
    monkeypatch.setattr(test_rf_forwarding, "FakeModemWithPeer", _MBLModemWithPeer)
    fwd, nbr, broker, modem, (a_store, a_bbs), (b_store, b_bbs) = _setup(tmp_path)
    modem.peer[0].bbs.forwarding_neighbours[0].protocol = "MBL"
    nbr.protocol = "MBL"
    try:
        a_mid = a_bbs.save_bulletin("W1AAA", "ALL", "from A", b"x", area="ALL")
        b_mid = b_bbs.save_bulletin("W2BBB", "WX", "from B", b"y", area="WX")
        fwd._forward_with(nbr)
        assert modem.peer_done.wait(10) and modem.peer_result
        assert b_store.has_message(a_mid) and a_store.has_message(b_mid)
    finally:
        broker.disconnect()
