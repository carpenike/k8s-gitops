"""Alertmanager relay: an Alertmanager webhook in, one bot's Hermes `alerts` route out.

Alertmanager's webhook receiver can send a bearer token but cannot sign a
body, and a Hermes webhook route accepts only HMAC-SHA256 schemes. So
`POST /hooks/alertmanager` checks the bearer token (ALERTMANAGER_HOOK_TOKEN,
constant-time), reads the v4 payload, and posts the bot named by ALERTS_BOT a
plain-text rendering signed with Hermes' generic V2 scheme, using the same
HERMES_WEBHOOK_SECRET and the same Service and port as the task-board relay
(relay.py), at the path /webhooks/alerts.

Every forward starts an LLM turn on the bot, so the relay forwards as little
as keeps the bot's picture right. Per group (by `groupKey`), in memory:

  - Firing: forwarded when the bot has not been told the group is firing (new
    group, or its last forward was a resolve), or when it has a firing
    fingerprint the bot has not seen. Anything else is a repeat:
    200 `{"status": "duplicate"}`.
  - Resolved: held, not forwarded (200 `{"status": "held"}`). Once the group
    has stayed resolved for ALERTS_RESOLVE_QUIET_SECONDS it is forwarded, by a
    sweep that runs every ALERTS_SWEEP_SECONDS and before each request. A
    firing notice inside that window cancels the hold: the flap never reaches
    the bot, which still has the incident open (200 `{"status": "flap"}`, or
    forwarded when it brings a new fingerprint). A quiet window of 0 forwards
    resolved notices at once.
  - A storm cap: at most ALERTS_MAX_PER_HOUR firing forwards in any hour.
    Past it a firing group is not forwarded (200 `{"status":
    "rate_limited"}`) and its resolve is dropped too, since the bot never
    heard of it; a later notice for the group is tried again. Alertmanager's
    own receivers (OnCall, Pushover) still get every alert.

Resolved and rate-limited groups go after 24 hours, and at most 1000 groups
are kept (least recently changed first). A restart forgets the state and any
held resolve, so the forwarded event's
`webhook-id` is derived from what was forwarded: the group key and the exact
bytes of the event. Hermes drops a delivery id it has already seen with the
same bytes, which catches a repeat across a restart. It refuses the same id
with different bytes (503 `admission_conflict`) on every retry, for good, so
the id must change whenever the bytes do; see `delivery_id`.

A forward the bot does not accept (transport error or a non-2xx answer) is a
502, and the group is not recorded as forwarded, so Alertmanager's own retry
delivers it.

Everything in the payload is data from whatever raised the alert: control and
format characters are stripped, each value and the whole body are capped, and
nothing in it selects a URL, a header or a bot.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
import unicodedata
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from openproject_mcp.config import Settings
from openproject_mcp.relay import _LOGIN, hermes_headers

log = logging.getLogger(__name__)

HOOK_PATH = "/hooks/alertmanager"
EVENT_TYPE = "alertmanager"
MAX_BODY = 262_144
#: The rendered `body` the bot gets, in UTF-8 bytes, marker included.
BODY_LIMIT = 8192
TRUNCATED = "\u2026truncated"
SUBJECT_LIMIT = 200
LABEL_VALUE_LIMIT = 256
ANNOTATION_VALUE_LIMIT = 2048
URL_LIMIT = 512
#: Dedup state bounds.
MAX_GROUPS = 1000
RESOLVED_TTL = 24 * 3600
#: The window ALERTS_MAX_PER_HOUR counts over.
RATE_WINDOW = 3600
STATUSES = ("firing", "resolved")
#: Shown first, in this order; any other label follows, sorted.
LABEL_ORDER = ("namespace", "pod", "container", "job", "instance", "service", "node", "cluster")
ANNOTATION_ORDER = (("summary", "summary"), ("description", "description"),
                    ("runbook_url", "runbook"))
SEVERITY_RANK = {"critical": 5, "error": 4, "high": 4, "warning": 3, "medium": 3,
                 "info": 2, "low": 2, "none": 1}
#: Alertmanager's zero time: an alert that has not ended.
_ZERO_TIME = "0001-01-01T00:00:00Z"


def clean(value: Any, limit: int) -> str:
    """One line of text: control and format characters become spaces, capped at `limit`."""
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        # Cc: C0/C1 controls (incl. newlines and tabs); Cf: zero-width and bidi
        # overrides; Zl/Zp: line and paragraph separators.
        out.append(" " if cat in ("Cc", "Cf", "Zl", "Zp") else ch)
    text = " ".join("".join(out).split())
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def bearer_ok(expected: str, header: str | None) -> bool:
    """`Authorization: Bearer <expected>`, compared in constant time."""
    if not expected or not header:
        return False
    scheme, _, token = header.strip().partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(token.strip().encode(), expected.encode())


@dataclass(frozen=True)
class Alert:
    status: str
    fingerprint: str
    starts_at: str
    labels: dict[str, str]
    annotations: dict[str, str]
    ends_at: str
    generator_url: str


@dataclass(frozen=True)
class Notification:
    group_key: str
    status: str
    receiver: str
    external_url: str
    common_labels: dict[str, str]
    group_labels: dict[str, str]
    truncated_alerts: int
    alerts: tuple[Alert, ...]

    @property
    def firing(self) -> tuple[Alert, ...]:
        return tuple(a for a in self.alerts if a.status == "firing")

    def forwarded(self) -> tuple[Alert, ...]:
        """The alerts this status is about: the firing ones, or all for a resolved group."""
        return self.firing if self.status == "firing" else self.alerts


def _str_map(value: Any, limit: int) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    return {clean(k, 128): clean(v, limit) for k, v in value.items() if clean(k, 128)}


def parse(event: Any) -> Notification | None:
    """An Alertmanager webhook v4 payload, or None if it is not one."""
    if not isinstance(event, dict) or event.get("version") != "4":
        return None
    group_key, status, raw_alerts = event.get("groupKey"), event.get("status"), event.get("alerts")
    if not (isinstance(group_key, str) and group_key) or status not in STATUSES:
        return None
    if not isinstance(raw_alerts, list) or not raw_alerts:
        return None
    alerts: list[Alert] = []
    for raw in raw_alerts:
        if not isinstance(raw, dict) or raw.get("status") not in STATUSES:
            return None
        labels = _str_map(raw.get("labels"), LABEL_VALUE_LIMIT)
        if labels is None:
            return None
        annotations = _str_map(raw.get("annotations") or {}, ANNOTATION_VALUE_LIMIT) or {}
        fingerprint = raw.get("fingerprint")
        if not (isinstance(fingerprint, str) and fingerprint.strip()):
            # Alertmanager always sends one; derive a stable stand-in if not.
            fingerprint = hashlib.sha256(
                json.dumps(sorted(labels.items())).encode()
            ).hexdigest()[:16]
        alerts.append(Alert(
            status=raw["status"],
            fingerprint=clean(fingerprint, 64),
            starts_at=clean(raw.get("startsAt"), 64),
            labels=labels,
            annotations=annotations,
            ends_at=clean(raw.get("endsAt"), 64),
            generator_url=clean(raw.get("generatorURL"), URL_LIMIT),
        ))
    truncated = event.get("truncatedAlerts")
    return Notification(
        group_key=group_key,
        status=status,
        receiver=clean(event.get("receiver"), 128),
        external_url=clean(event.get("externalURL"), URL_LIMIT),
        common_labels=_str_map(event.get("commonLabels"), LABEL_VALUE_LIMIT) or {},
        group_labels=_str_map(event.get("groupLabels"), LABEL_VALUE_LIMIT) or {},
        truncated_alerts=truncated if isinstance(truncated, int) and truncated > 0 else 0,
        alerts=tuple(alerts),
    )


def delivery_id(n: Notification, body: bytes) -> str:
    """`am-` + sha256 of the group key and `body`, the exact bytes forwarded.

    Hermes binds a delivery id to the payload it first admitted and answers any
    later delivery under that id with other bytes 503 `admission_conflict`, on
    every retry. An id built from a summary of the notice (group, status, each
    alert's fingerprint and start time) is not enough: the body also renders
    `ends:`, annotations, and a firing group's resolved alerts, and Alertmanager
    can keep an alert's start time across resolve -> fire -> resolve, so two
    different resolved notices shared one id and Alertmanager retried the second
    every few seconds. Hashing the bytes makes one id one body by construction.

    A byte-identical re-send (Alertmanager's retry, a repeat_interval re-send
    after a restart) keeps its id and Hermes drops it. One whose text changed
    (an annotation quoting `$value`, say) is a new delivery: a second notice to
    the bot rather than a refusal that never ends.
    """
    key = json.dumps([n.group_key, hashlib.sha256(body).hexdigest()], separators=(",", ":"))
    return "am-" + hashlib.sha256(key.encode()).hexdigest()


def severity(n: Notification) -> str:
    """commonLabels.severity, else the highest one among the alerts, else `unknown`."""
    common = n.common_labels.get("severity", "")
    if common:
        return common
    seen = {a.labels.get("severity", "") for a in n.forwarded()} - {""}
    if not seen:
        return "unknown"
    return max(sorted(seen), key=lambda s: SEVERITY_RANK.get(s.lower(), 0))


def subject(n: Notification) -> str:
    """`[FIRING] KubePodCrashLooping (warning) x3`."""
    name = (n.common_labels.get("alertname") or n.group_labels.get("alertname")
            or "multiple alerts")
    count = len(n.forwarded())
    return clean(f"[{n.status.upper()}] {name} ({severity(n)}) x{count}", SUBJECT_LIMIT)


def _render_alert(a: Alert) -> list[str]:
    head = f"[{a.status}] {a.labels.get('alertname', '(no alertname)')}"
    if a.labels.get("severity"):
        head += f" severity={a.labels['severity']}"
    rest = [k for k in LABEL_ORDER if k in a.labels]
    rest += sorted(k for k in a.labels if k not in LABEL_ORDER and k not in ("alertname",
                                                                            "severity"))
    lines = [head]
    if rest:
        lines.append("  labels: " + " ".join(f"{k}={a.labels[k]}" for k in rest))
    for key, title in ANNOTATION_ORDER:
        if a.annotations.get(key):
            lines.append(f"  {title}: {a.annotations[key]}")
    when = f"  starts: {a.starts_at or '?'}"
    if a.ends_at and a.ends_at != _ZERO_TIME and a.status == "resolved":
        when += f"  ends: {a.ends_at}"
    lines.append(when)
    if a.generator_url:
        lines.append(f"  source: {a.generator_url}")
    return lines


def _fit(text: str, limit: int) -> str:
    """Cut `text` to at most `limit` UTF-8 bytes, on a character boundary."""
    data = text.encode()
    if len(data) <= limit:
        return text
    return data[:limit].decode(errors="ignore")


def render(n: Notification, limit: int = BODY_LIMIT) -> str:
    """Plain text, one block per alert (firing first), at most `limit` UTF-8 bytes."""
    group = " ".join(f"{k}={v}" for k, v in sorted(n.group_labels.items()))
    header = f"Alertmanager group {n.status}: {len(n.alerts)} alert(s)"
    if group:
        header += f", grouped by {group}"
    if n.truncated_alerts:
        header += f"; {n.truncated_alerts} more not sent by Alertmanager (max_alerts)"
    blocks = [header]
    # A fixed order, so the same alerts in another order are the same bytes (and
    # the same delivery id).
    ordered = sorted(n.alerts, key=lambda a: (a.status != "firing", a.fingerprint, a.starts_at))
    for a in ordered:
        blocks.append("\n".join(_render_alert(a)))
    text = "\n\n".join(blocks)
    if len(text.encode()) <= limit:
        return text
    marker = "\n" + TRUNCATED
    return _fit(text, limit - len(marker.encode())).rstrip() + marker


def forward_payload(n: Notification, bot: str) -> dict[str, Any]:
    """What the bot's Hermes route gets.

    Its filters key on `event_type`, `bot`, `status`, and need `subject` and
    `body`; the shape mirrors the board relay's `event_type` + `bot`.
    """
    return {
        "event_type": EVENT_TYPE,
        "bot": bot,
        "subject": subject(n),
        "body": render(n),
        "priority": severity(n),
        "status": n.status,
        "group_key": clean(n.group_key, 512),
        "external_url": n.external_url,
    }


def enabled(s: Settings) -> bool:
    """On once there is a token to check, a key to sign with, and a valid bot."""
    return bool(s.alertmanager_hook_token and s.hermes_webhook_secret
                and _LOGIN.match(s.alerts_bot))


#: What the relay last told the bot about a group.
FIRING, RESOLVED, SUPPRESSED = "firing", "resolved", "suppressed"


@dataclass
class _Group:
    #: FIRING or RESOLVED: the last status forwarded. SUPPRESSED: the storm cap
    #: kept a firing notice from the bot, so it knows nothing of this group.
    status: str
    #: Firing fingerprints forwarded since the group last resolved for the bot.
    fingerprints: frozenset[str]
    updated: float
    #: A resolved notice held until the group has been quiet long enough.
    pending: Notification | None = None
    pending_since: float = 0.0


class AlertRelay:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self._clock = clock
        self._groups: OrderedDict[str, _Group] = OrderedDict()
        #: When each firing forward went out, for the storm cap.
        self._sent: deque[float] = deque()
        # One notification at a time: a concurrent repeat must see the first
        # one's outcome, not race it to the bot.
        self._lock = asyncio.Lock()
        self._client = httpx.AsyncClient(timeout=10.0, transport=transport)
        self._sweeper: asyncio.Task[None] | None = None

    @property
    def enabled(self) -> bool:
        return enabled(self.settings)

    @property
    def url(self) -> str:
        return self.settings.alerts_url.format(bot=self.settings.alerts_bot)

    def _prune(self, now: float) -> None:
        stale = [k for k, g in self._groups.items()
                 if g.status in (RESOLVED, SUPPRESSED) and g.pending is None
                 and now - g.updated > RESOLVED_TTL]
        for key in stale:
            del self._groups[key]
        while len(self._groups) > MAX_GROUPS:
            self._groups.popitem(last=False)

    def _put(self, key: str, group: _Group) -> None:
        """Store `group` as the most recently changed, then prune."""
        self._groups.pop(key, None)
        self._groups[key] = group
        self._prune(group.updated)

    def is_new(self, n: Notification) -> bool:
        """Whether this firing notification tells the bot something (module docstring)."""
        seen = self._groups.get(n.group_key)
        if seen is None or seen.status != FIRING:
            return True
        return not {a.fingerprint for a in n.firing} <= seen.fingerprints

    def record(self, n: Notification) -> None:
        """Mark this notification as forwarded."""
        now = self._clock()
        seen = self._groups.get(n.group_key)
        fingerprints = frozenset(a.fingerprint for a in n.firing)
        if seen is not None and seen.status == n.status == FIRING:
            fingerprints |= seen.fingerprints
        self._put(n.group_key, _Group(n.status, fingerprints, now))

    def _rate_limited(self, now: float) -> bool:
        cap = self.settings.alerts_max_per_hour
        while self._sent and now - self._sent[0] >= RATE_WINDOW:
            self._sent.popleft()
        return cap > 0 and len(self._sent) >= cap

    async def _forward(self, n: Notification) -> int:
        """Post `n` to the bot; the HTTP status, or -1 for no answer."""
        ref = _ref(n)
        payload = json.dumps(forward_payload(n, self.settings.alerts_bot),
                             separators=(",", ":")).encode()
        headers = hermes_headers(self.settings.hermes_webhook_secret, payload,
                                 delivery_id(n, payload))
        try:
            resp = await self._client.post(self.url, content=payload, headers=headers)
            code = resp.status_code
        except httpx.HTTPError as exc:
            log.warning("alerts: group %s %s -> %s failed: %s", ref, n.status,
                        self.settings.alerts_bot, exc.__class__.__name__)
            return -1
        if 200 <= code < 300:
            log.info("alerts: group %s %s (%d alerts) -> %s: HTTP %s", ref, n.status,
                     len(n.forwarded()), self.settings.alerts_bot, code)
        else:
            log.warning("alerts: group %s %s -> %s: HTTP %s", ref, n.status,
                        self.settings.alerts_bot, code)
        return code

    async def flush_due(self) -> int:
        """Forward the held resolves whose quiet window has passed; how many went out.

        One that the bot does not accept stays held and is tried on the next sweep.
        """
        async with self._lock:
            return await self._flush_due()

    async def _flush_due(self) -> int:
        now = self._clock()
        quiet = self.settings.alerts_resolve_quiet_seconds
        due = [(k, g) for k, g in self._groups.items()
               if g.pending is not None and now - g.pending_since >= quiet]
        sent = 0
        for key, group in due:
            n = group.pending
            assert n is not None
            if 200 <= await self._forward(n) < 300:
                self._put(key, _Group(RESOLVED, frozenset(), self._clock()))
                sent += 1
        return sent

    async def _sweep_loop(self) -> None:
        interval = self.settings.alerts_sweep_seconds
        while True:
            await asyncio.sleep(interval)
            try:
                await self.flush_due()
            except Exception:  # noqa: BLE001 - keep sweeping; the next request retries too
                log.exception("alerts: sweep failed")

    def _ensure_sweeper(self) -> None:
        """Start the background sweep once there is a running loop (the first request)."""
        if (self._sweeper is None and self.settings.alerts_sweep_seconds > 0
                and self.settings.alerts_resolve_quiet_seconds > 0):
            self._sweeper = asyncio.get_running_loop().create_task(self._sweep_loop())

    async def _read(self, request: Request) -> bytes | None:
        """The body, or None once it passes MAX_BODY (it is not read further)."""
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return None
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    async def handle(self, request: Request) -> Response:
        if not self.enabled:
            return JSONResponse({"error": "alert relay not configured"}, status_code=503)
        if not bearer_ok(self.settings.alertmanager_hook_token,
                         request.headers.get("authorization")):
            log.warning("alerts: refused a request with a missing or wrong bearer token")
            return JSONResponse({"error": "unauthorized"}, status_code=401,
                                headers={"www-authenticate": 'Bearer realm="alertmanager"'})
        try:
            body = await self._read(request)
        except ValueError:
            body = None
        if body is None:
            return JSONResponse({"error": "body too large"}, status_code=413)
        try:
            event = json.loads(body)
        except ValueError:
            return JSONResponse({"error": "not JSON"}, status_code=400)
        n = parse(event)
        if n is None:
            return JSONResponse({"error": "not an Alertmanager v4 payload"}, status_code=400)

        self._ensure_sweeper()
        async with self._lock:
            await self._flush_due()
            if n.status == RESOLVED:
                return await self._resolved(n)
            return await self._firing(n)

    async def _resolved(self, n: Notification) -> Response:
        ref, now = _ref(n), self._clock()
        seen = self._groups.get(n.group_key)
        if seen is not None and seen.status == SUPPRESSED:
            # The bot never heard this group was firing; nothing to close.
            del self._groups[n.group_key]
            log.info("alerts: group %s resolved: never forwarded, dropped", ref)
            return JSONResponse({"status": "duplicate"})
        if seen is not None and seen.status == RESOLVED and seen.pending is None:
            log.info("alerts: group %s resolved: duplicate, dropped", ref)
            return JSONResponse({"status": "duplicate"})
        if self.settings.alerts_resolve_quiet_seconds <= 0:
            return await self._send(n)
        # Unknown (a restart since it fired) or firing for the bot: hold it. A
        # later resolved notice replaces the held one (newer `ends:`), keeping
        # the time the group first went quiet.
        group = seen or _Group(FIRING, frozenset(), now)
        held_since = group.pending_since if group.pending is not None else now
        self._put(n.group_key, _Group(group.status, group.fingerprints, now, n, held_since))
        log.info("alerts: group %s resolved: held for %ss of quiet", ref,
                 self.settings.alerts_resolve_quiet_seconds)
        return JSONResponse({"status": "held"})

    async def _firing(self, n: Notification) -> Response:
        ref, now = _ref(n), self._clock()
        seen = self._groups.get(n.group_key)
        flap = seen is not None and seen.pending is not None
        if flap:
            assert seen is not None
            # Fired again before the quiet window ended: the bot never hears of
            # the resolve, and its incident stays open.
            seen.pending = None
            seen.updated = now
            log.info("alerts: group %s firing again inside the quiet window: held resolve "
                     "cancelled", ref)
        if not self.is_new(n):
            log.info("alerts: group %s firing: %s, dropped", ref,
                     "flap" if flap else "duplicate")
            return JSONResponse({"status": "flap" if flap else "duplicate"})
        if self._rate_limited(now):
            if seen is None or seen.status == SUPPRESSED:
                self._put(n.group_key, _Group(SUPPRESSED, frozenset(), now))
            log.warning("alerts: group %s firing: over ALERTS_MAX_PER_HOUR=%d, not forwarded",
                        ref, self.settings.alerts_max_per_hour)
            return JSONResponse({"status": "rate_limited"})
        return await self._send(n)

    async def _send(self, n: Notification) -> Response:
        code = await self._forward(n)
        if not 200 <= code < 300:
            # Not recorded: Alertmanager retries a failed notification.
            return JSONResponse({"error": "bot did not accept the alert",
                                 "bot_status": code}, status_code=502)
        if n.status == FIRING:
            self._sent.append(self._clock())
        self.record(n)
        return JSONResponse({"status": "forwarded"}, status_code=202)

    async def aclose(self) -> None:
        if self._sweeper is not None:
            self._sweeper.cancel()
        await self._client.aclose()


def _ref(n: Notification) -> str:
    """A short, stable reference to a group for the log (the key can be long)."""
    return hashlib.sha256(n.group_key.encode()).hexdigest()[:12]
