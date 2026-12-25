"""
bbs/mbl.py

MBL/RLI ASCII bulletin forwarding with BIDs: the forwarding that BPQ,
XRouter, FBB and JNOS all accept from a partner (issue #28).

A session opens with an SID exchange.  The called BBS sends its SID
(``[AETHER-1.4.0-H$]``), a line of welcome and a prompt ending in ``>``.
The caller answers with its own SID, and the called side answers that
with a bare ``>``.  The caller then offers each bulletin with an S
command and sends the ones accepted::

    > SB WX @ WW < KK4ODA $1A2B3C4D5E6F
    < OK                                   or NO - BID
    > Subject line
    > R:261225/1600Z @:KK4ODA AETHER1.4.0 $:1A2B3C4D5E6F
    >
    > body lines
    > /EX
    < >

With nothing left to offer, the caller sends ``F>`` and the called side
offers its own bulletins the same way; the caller answers each with
``F>``.  The side that receives ``F>`` with nothing to send writes
``*** DONE`` and the session ends.

Bulletins only: an SP or ST offer is refused, and nothing but bulletins
is ever offered.  There is no compression (FBB B0/B1/B2) and no FBB
blocked protocol: BPQ refuses uncompressed FBB from non-BPQ partners,
while every partner accepts MBL.
"""

import hmac
import logging
import re
import socket
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from core.version import get_version

log = logging.getLogger(__name__)

LINE_TIMEOUT = 120.0     # seconds to wait for a line over TCP
LOGIN_TIMEOUT = 90.0     # seconds for the login and SID before giving up
PROMPT_QUIET = 1.5       # a partial line this long unchanged is a prompt
MAX_BID = 12             # FBB, BPQ and Winlink all limit BIDs to 12
MAX_FIELD = 6            # to (category) and from fields
MAX_SUBJECT = 60         # BPQ keeps 59 characters and the CR
MAX_PREAMBLE = 40        # lines of welcome text tolerated before a SID

_LOGIN_PROMPT = re.compile(r"(callsign|call|login|user(name)?)\s*:?\s*$")
_PASSWORD_PROMPT = re.compile(r"pass(word)?\s*:?\s*$")


def our_sid() -> str:
    """This BBS's SID: H (hierarchical addresses) and $ (BIDs)."""
    version = get_version().replace("-", ".")
    return f"[AETHER-{version}-H$]"


def parse_sid(line: str) -> Optional[str]:
    """The feature letters of an SID line, or None when *line* is not one.
    The features follow the last ``-``: ``[BPQ-6.0.24.1-B2FWIHJM$]``."""
    text = line.strip()
    if not (text.startswith("[") and text.endswith("]")) or "-" not in text:
        return None
    return text[1:-1].rsplit("-", 1)[1].upper()


def base_call(call: str) -> str:
    """A callsign without its SSID: mailbox callsigns carry none."""
    return call.strip().upper().split("-")[0]


class SocketLines:
    """Lines from a TCP connection to a BBS or a node's telnet port.

    Lines end in CR, LF or CR LF; a blank line is kept, since it belongs
    to a message body.  Telnet commands (IAC ...) are dropped.  With
    *prompt_after*, text that waits that long without a line end is
    returned as a line too: login prompts such as ``user:`` have none.
    """

    def __init__(self, sock: socket.socket, name: str = ""):
        self._sock = sock
        self._name = name
        self._buf = bytearray()
        self._skip_lf = False
        self._iac = 0
        self.closed = False

    def send(self, line: str):
        self.send_raw(line + "\r")

    def send_raw(self, text: str):
        log.debug(f"MBL→{self._name}: {text.rstrip()}")
        try:
            self._sock.sendall(text.encode("latin-1", errors="replace"))
        except OSError:
            self.closed = True

    def recv(self, timeout: float = LINE_TIMEOUT,
             prompt_after: Optional[float] = None) -> Optional[str]:
        deadline = time.monotonic() + timeout
        while True:
            line = self._take_line()
            if line is not None:
                log.debug(f"MBL←{self._name}: {line}")
                return line
            if self.closed:
                return self._take_rest()
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            wait = min(left, prompt_after) if (prompt_after and self._buf) else left
            try:
                self._sock.settimeout(wait)
                chunk = self._sock.recv(4096)
            except socket.timeout:
                if prompt_after and self._buf:
                    return self._take_rest()
                continue
            except OSError:
                self.closed = True
                continue
            if not chunk:
                self.closed = True
                continue
            self._feed(chunk)

    def _feed(self, data: bytes):
        for b in data:
            if self._iac == 0:
                if b == 255:
                    self._iac = 1
                else:
                    self._buf.append(b)
            elif self._iac == 1:          # after IAC
                if b == 255:              # an escaped 0xFF
                    self._buf.append(b)
                    self._iac = 0
                elif 251 <= b <= 254:     # WILL, WONT, DO, DONT + option
                    self._iac = 2
                elif b == 250:            # SB ... IAC SE
                    self._iac = 3
                else:
                    self._iac = 0
            elif self._iac == 2:
                self._iac = 0
            elif self._iac == 3:
                if b == 255:
                    self._iac = 4
            else:
                self._iac = 0 if b == 240 else 3

    def _take_line(self) -> Optional[str]:
        if self._skip_lf and self._buf:
            if self._buf[0] == 10:
                del self._buf[0]
            self._skip_lf = False
        cuts = [i for i in (self._buf.find(b"\r"), self._buf.find(b"\n")) if i >= 0]
        if not cuts:
            return None
        cut = min(cuts)
        end = self._buf[cut]
        line = bytes(self._buf[:cut])
        del self._buf[:cut + 1]
        if end == 13:                     # CR: an LF straight after is the same end
            if self._buf:
                if self._buf[0] == 10:
                    del self._buf[0]
            else:
                self._skip_lf = True
        return line.decode("latin-1")

    def _take_rest(self) -> Optional[str]:
        if not self._buf:
            return None
        text = bytes(self._buf).decode("latin-1")
        self._buf.clear()
        log.debug(f"MBL←{self._name}: {text} (no line end)")
        return text


def neighbour_password(config, neighbour) -> str:
    """The neighbour's password, decrypted ("" when there is none)."""
    stored = getattr(neighbour, "password", "") or ""
    if not stored:
        return ""
    from core.crypto import ENC_PREFIX, decrypt_value
    if not stored.startswith(ENC_PREFIX):
        return stored
    try:
        return decrypt_value(stored, config.security.machine_secret)
    except Exception as e:
        log.error(f"Forwarding: cannot decrypt the password for "
                  f"{neighbour.bbs_callsign}: {e}")
        return ""


def password_matches(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


class MBLSession:
    """One MBL forwarding session, as the caller or as the called BBS.

    *fwd* is the BulletinForwarder whose store and checks are used.
    *send(line)* writes one line; *recv(timeout)* returns the next line,
    or None when the link is gone or nothing came.
    """

    def __init__(self, fwd, neighbour, send: Callable[[str], None],
                 recv: Callable[..., Optional[str]], caller: bool,
                 line_timeout: float = LINE_TIMEOUT):
        self._fwd = fwd
        self._n = neighbour
        self._send = send
        self._recv = recv
        self._caller = caller
        self._timeout = line_timeout
        # the prompt this side answers each offer or message with
        self._prompt = "F>" if caller else ">"
        self.sent = 0
        self.received = 0

    @property
    def _call(self) -> str:
        return self._n.bbs_callsign

    # ── Opening ───────────────────────────────────────────────────────

    def run_caller(self, preamble_recv: Optional[Callable[[], Optional[str]]] = None,
                   login: Optional["Login"] = None) -> bool:
        """Call side: wait for the neighbour's SID and prompt (logging in
        first on a telnet port), then forward both ways.  True when the
        session ran to its end."""
        features = self._await_sid(preamble_recv or self._line, login)
        if features is None:
            return False
        if "$" not in features:
            log.warning(f"MBL forwarding with {self._call}: its SID has no $ "
                        f"(BIDs); not forwarding")
            self._send("*** BIDs ($) required")
            return False
        self._send(our_sid())
        if self._wait_prompt() is None:
            return False
        if not self._send_phase(final=False):
            return False
        return self._receive_phase()

    def run_called(self) -> bool:
        """Called side: SID, welcome and prompt, then the caller's SID."""
        me = self._fwd._config.station.bbs_callsign
        self._send(our_sid())
        self._send(f"Aether BBS {get_version()} bulletin forwarding")
        self._send(f"de {base_call(me)}>")
        features = None
        for _ in range(MAX_PREAMBLE):
            line = self._line()
            if line is None:
                return False
            features = parse_sid(line)
            if features is not None:
                break
        if features is None:
            log.warning(f"MBL forwarding with {self._call}: no SID")
            return False
        if "$" not in features:
            self._send("*** BIDs ($) required")
            return False
        self._send(">")
        return self._receive_phase()

    def _await_sid(self, recv, login) -> Optional[str]:
        """Read welcome text until the SID and the prompt after it."""
        features = None
        deadline = time.monotonic() + LOGIN_TIMEOUT
        while time.monotonic() < deadline:
            line = recv()
            if line is None:
                if login and login.closed():
                    break
                # quiet: a node that wants the mailbox command
                if features is None and login and login.on_quiet(self._send):
                    continue
                if not login:
                    break
                continue
            sid = parse_sid(line)
            if sid is not None:
                features = sid
                continue
            text = line.strip()
            if features is not None and text.endswith(">"):
                return features
            if features is None and login:
                login.on_line(text, self._send)
        log.warning(f"MBL forwarding with {self._call}: no SID and prompt "
                    f"from the neighbour" + (" (is the login right?)" if login else ""))
        return None

    # ── Offering our bulletins ────────────────────────────────────────

    def _send_phase(self, final: bool) -> bool:
        """Offer each bulletin; then hand over with F> (or end with
        *** DONE when *final*).  False when the link was lost."""
        for row in self._fwd._outbound_for(self._n):
            if not self._offer(row):
                return False
        if final:
            self._send("*** DONE")
            return True
        self._send("F>")
        return True

    def _offer(self, row) -> bool:
        bid = row["id"]
        if len(bid) > MAX_BID:
            log.warning(f"MBL: MID {bid} is longer than {MAX_BID} characters "
                        f"and cannot be a BID; not offered to {self._call}")
            return True
        category = (row.get("area") or row["to_call"]).upper()[:MAX_FIELD]
        sender = base_call(row["from_call"])[:MAX_FIELD]
        dist = (getattr(self._n, "distribution", "") or "WW").strip().upper()
        self._send(f"SB {category} @ {dist} < {sender} ${bid}")
        reply = self._line()
        if reply is None:
            return False
        answer = reply.strip().upper()
        if answer.startswith("OK"):
            for line in self._message_lines(row):
                self._send(line)
            self._send("/EX")
            if self._wait_prompt() is None:
                log.warning(f"MBL: {self._call} did not confirm {bid}; "
                            f"it will be offered again")
                return False
            self._fwd._bbs.mark_seen(bid, self._call)
            self._fwd._bbs.log_forward(self._call, "sent", bid)
            self.sent += 1
            log.info(f"Forwarded MID={bid} → {self._call} (MBL)")
            return True
        if answer.startswith(("NO", "REJ")):
            # it has it already, or does not take it: either way, done
            self._fwd._bbs.mark_seen(bid, self._call)
        else:   # LATER, or something unknown: offered again next time
            log.info(f"MBL: {self._call} answered {reply.strip()!r} to {bid}")
        return self._wait_prompt() is not None

    def _message_lines(self, row) -> list[str]:
        body = row["body"]
        if isinstance(body, bytes):
            body = body.decode("utf-8", errors="replace")
        subject = (row.get("subject") or "").strip() or "(no subject)"
        stamp = datetime.now(timezone.utc).strftime("%y%m%d/%H%MZ")
        me = base_call(self._fwd._config.station.bbs_callsign)
        rline = f"R:{stamp} @:{me} AETHER{get_version()} $:{row['id']}"
        lines = [subject[:MAX_SUBJECT], rline]
        body_lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if not body.startswith("R:"):
            lines.append("")        # a blank line ends the R: lines
        for line in body_lines:
            line = line.replace("\x1a", "")
            if line.strip().upper() == "/EX":
                line = " " + line   # would end the message early
            lines.append(line)
        return lines

    # ── Receiving theirs ──────────────────────────────────────────────

    def _receive_phase(self) -> bool:
        while True:
            line = self._line()
            if line is None:
                return False
            text = line.strip()
            up = text.upper()
            if not text or text.startswith(";"):
                continue
            if up.startswith("***"):          # *** DONE, or an error
                if up != "*** DONE":
                    log.warning(f"MBL forwarding with {self._call}: {text}")
                return up == "*** DONE"
            if up.startswith("F>"):
                return self._send_phase(final=True)
            if up in ("FQ", "BYE", "B"):
                return True
            if re.match(r"^S[BPT](\s|$)", up):
                if not self._receive(text):
                    return False
                self._send(self._prompt)
                continue
            if text.endswith(">"):
                continue                      # a stray prompt
            log.info(f"MBL forwarding with {self._call}: ignored {text!r}")

    def _receive(self, command: str) -> bool:
        """Answer one S command and take the message if accepted.  False
        when the link was lost."""
        kind, to, at, sender, bid = parse_send(command)
        refusal = None
        if kind != "B":
            refusal = "NO - BULLETINS ONLY"
        elif not bid or len(bid) > MAX_BID:
            refusal = "NO - NO BID"
        elif not to:
            refusal = "NO - NO ADDRESS"
        elif not self._fwd._should_accept(bid, to, self._n):
            refusal = "NO - BID"
        if refusal:
            self._send(refusal)
            return True
        self._send("OK")
        subject = self._line()
        if subject is None:
            return False
        lines = []
        while True:
            line = self._line()
            if line is None:
                log.warning(f"Bulletin {bid} from {self._call} cut off before "
                            f"/EX; not stored")
                return False
            if "\x1a" in line:
                head = line.split("\x1a", 1)[0]
                if head.strip():
                    lines.append(head)
                break
            if line.strip().upper() == "/EX":
                break
            lines.append(line)
        if self._fwd._store_received(
                from_call=sender or "UNKNOWN", to_call=to, subject=subject.strip(),
                body_text="\n".join(lines), mid=bid, is_urgent=False,
                neighbour=self._n):
            self.received += 1
        return True

    # ── Lines ─────────────────────────────────────────────────────────

    def _line(self) -> Optional[str]:
        return self._recv(timeout=self._timeout)

    def _wait_prompt(self) -> Optional[str]:
        """Skip to the neighbour's next prompt (a line ending in >)."""
        for _ in range(MAX_PREAMBLE):
            line = self._line()
            if line is None:
                return None
            text = line.strip()
            if text.endswith(">"):
                return text
            if text.startswith("***"):
                log.warning(f"MBL forwarding with {self._call}: {text}")
                return None
        return None


def parse_send(command: str):
    """Split ``SB WX @ WW < W1AW $99_N0BBS`` into its fields: kind, to,
    at, from and BID.  ``@``, ``<`` and ``$`` may come in any order,
    with or without a space after them."""
    tokens = command.split()
    kind = tokens[0][1:2].upper() if tokens else ""
    to = tokens[1].upper() if len(tokens) > 1 and tokens[1][0] not in "@<$" else ""
    at = sender = bid = ""
    rest = tokens[2:] if to else tokens[1:]
    i = 0
    while i < len(rest):
        tok = rest[i]
        mark, value = tok[0], tok[1:]
        if mark in "@<$" and not value and i + 1 < len(rest):
            i += 1
            value = rest[i]
        if mark == "@":
            at = value.upper()
        elif mark == "<":
            sender = value.upper()
        elif mark == "$":
            bid = value
        i += 1
    return kind, to, at, sender, bid


class Login:
    """Logs in to a neighbour's telnet port: answers its callsign and
    password prompts, then sends the command that opens its mailbox
    (``BBS`` on BPQ and XRouter) once the node goes quiet."""

    def __init__(self, user: str, password: str, command: str,
                 lines: SocketLines):
        self.user = user
        self.password = password
        self.command = command.strip()
        self._lines = lines
        self.user_sent = False
        self.password_sent = False
        self.command_sent = False

    def closed(self) -> bool:
        return self._lines.closed

    def on_line(self, text: str, send):
        low = text.lower()
        if not self.user_sent and _LOGIN_PROMPT.search(low):
            send(self.user)
            self.user_sent = True
        elif not self.password_sent and _PASSWORD_PROMPT.search(low):
            send(self.password)
            self.password_sent = True

    def on_quiet(self, send) -> bool:
        if self.command and not self.command_sent and self.user_sent:
            send(self.command)
            self.command_sent = True
            return True
        return False
