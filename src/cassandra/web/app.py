"""The dashboard: its web API (#127) and the page that uses it (#129 onwards)."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Body, Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from cassandra import config
from cassandra.rules.limits import Limits
from cassandra.web.clock import Clock
from cassandra.web.db import Database
from cassandra.web.service import MinuteService
from cassandra.web.sources import Sources

TUNED = config.REPO_ROOT / "reports" / "replay.json"
STATIC = Path(__file__).parent / "static"
ALERT_ACTIONS = ("acknowledge", "reopen", "assign", "snooze")


def audit_filters(source: str = Query("all", pattern="^(all|rules|operators)$"),
                  action: str | None = None, trigger: str | None = None,
                  node: int | None = None, rack: int | None = None,
                  q: str | None = Query(None, max_length=80)) -> dict:
    return {"source": source, "action": action, "trigger": trigger, "node": node,
            "rack": rack, "text": q}


AuditFilters = Annotated[dict, Depends(audit_filters)]
JsonBody = Annotated[dict, Body()]
Reason = Annotated[str, Query(min_length=3, max_length=200)]


def default_service() -> MinuteService:
    """The live service on the real data. Limits start at the values chosen on the tuning
    days (reports/replay.json) until an operator changes them."""
    db = Database(config.processed_dir() / "web" / "cassandra.db")
    if db.limits() is None:
        db.save_limits(Limits.from_dict(json.loads(TUNED.read_text())["chosen"]))
    return MinuteService(Sources.load(), Clock(), db)


def create_app(service: MinuteService | None = None) -> FastAPI:
    holder = {"service": service}

    def svc() -> MinuteService:
        if holder["service"] is None:
            holder["service"] = default_service()
        return holder["service"]

    @asynccontextmanager
    async def lifespan(_app):
        svc().advance()          # catch the rule engine up before the first request
        svc().warm()
        svc().history("all")     # work out and save the finished days once
        yield

    app = FastAPI(title="Cassandra", docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.get("/api/status")
    def status():
        return svc().status()

    @app.get("/api/fleet")
    def fleet():
        return svc().fleet()

    @app.get("/api/node/{node}")
    def node(node: int, minutes: int = Query(180, ge=10, le=1440)):
        if not 0 <= node < config.N_NODES:
            raise HTTPException(404, f"no node {node}")
        return svc().node(node, minutes)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/alerts")
    def alerts():
        return svc().alerts()

    @app.post("/api/alerts/{node}/{start}/{action}")
    def update_alert(node: int, start: int, action: str, assignee: str | None = None,
                     minutes: int = Query(30, ge=5, le=240)):
        if action not in ALERT_ACTIONS:
            raise HTTPException(404, f"no action {action}")
        try:
            # who did it comes from the signed-in user once login is added (M3)
            svc().update_alert(node, start, "operator", action, assignee, minutes)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.get("/api/history")
    def history(period: str = Query("all", pattern="^(all|7d|today)$")):
        return svc().history(period)

    @app.get("/api/history.csv")
    def history_csv(period: str = Query("all", pattern="^(all|7d|today)$")):
        name = f"cassandra-history-{period}.csv"
        return PlainTextResponse(svc().history_csv(period), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/audit")
    def audit(f: AuditFilters, limit: int = Query(50, ge=1, le=500),
              before: int | None = None):
        return svc().audit(**f, limit=limit, before=before)

    @app.get("/api/audit.csv")
    def audit_csv(f: AuditFilters):
        return PlainTextResponse(svc().audit_csv(**f), media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="cassandra-audit.csv"'})

    @app.get("/api/delayed-jobs")
    def delayed_jobs(limit: int = Query(10, ge=1, le=100)):
        return svc().delayed_jobs(limit)

    # --- controls (#131). Who made a change comes from the signed-in user once login is
    # added (M3); until then every change is recorded as "operator".
    def guard(fn, *args):
        try:
            fn(*args)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    # --- overrides (#59) ---------------------------------------------------------------
    def guarded(fn, *args):
        try:
            return fn(*args) or {"ok": True}
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/overrides/hold/{node}/release")
    def release_hold(node: int, reason: Reason):
        return guarded(svc().release_hold, node, "operator", reason)

    @app.post("/api/overrides/cooling/{rack}/cancel")
    def cancel_cooling(rack: int, reason: Reason):
        return guarded(svc().cancel_cooling, rack, "operator", reason)

    @app.post("/api/overrides/proposals/{qid}/{decision}")
    def decide(qid: int, decision: str):
        if decision not in ("approve", "dismiss"):
            raise HTTPException(404, "approve or dismiss")
        return guarded(svc().decide_proposal, qid, decision == "approve", "operator")

    @app.get("/api/model")
    def model():
        return svc().model()

    @app.get("/api/hall")
    def hall(at: int | None = Query(None, ge=0), span: str = "24h"):
        try:
            return svc().hall(at, span)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/facility")
    def facility():
        return svc().facility()

    @app.get("/api/tuning")
    def tuning():
        """What each rule setting did on the tuning days (1-10 Jan), from the replay (#11)."""
        r = json.loads(TUNED.read_text())
        return {"chosen": r["chosen"], "max_waited_share": r["max_waited_share"],
                "settings": [{"persist_min": x["limits"]["persist_min"],
                              "job_start_threshold": x["limits"]["job_start_threshold"],
                              "acted_share": x["events_with_action_share"],
                              "waited_share": x["delay"]["jobs_waited_share"]} for x in r["tune"]]}

    @app.get("/api/controls")
    def controls():
        return svc().controls_view()

    @app.post("/api/controls/mode/{mode}")
    def set_mode(mode: str):
        return guard(svc().set_mode, mode, "operator")

    @app.post("/api/controls/limits")
    def set_limits(values: JsonBody):
        problems = svc().set_limits(values, "operator")
        if problems:
            raise HTTPException(400, {"problems": problems})
        return {"ok": True}

    @app.post("/api/controls/exclusions/{node}")
    def exclude(node: int, reason: str = Query(..., min_length=3, max_length=200),
                minutes: int | None = Query(None, ge=5, le=60 * 24 * 30)):
        if not 0 <= node < config.N_NODES:
            raise HTTPException(404, f"no node {node}")
        return guard(svc().exclude, node, "operator", reason, minutes)

    @app.delete("/api/controls/exclusions/{node}")
    def include(node: int):
        return guard(svc().include, node, "operator")

    @app.post("/api/controls/maintenance")
    def add_maintenance(start: str, end: str,
                        reason: str = Query(..., min_length=3, max_length=200),
                        rack: int | None = Query(None, ge=0, le=48)):
        return guard(svc().add_maintenance, start, end, rack, reason, "operator")

    @app.delete("/api/controls/maintenance/{wid}")
    def remove_maintenance(wid: int):
        return guard(svc().remove_maintenance, wid, "operator")

    @app.post("/api/controls/notify")
    def set_notify(rules: JsonBody):
        return guard(svc().set_notify, rules, "operator")

    @app.get("/api/decisions")
    def decisions(limit: int = Query(100, ge=1, le=1000), action: str | None = None,
                  node: int | None = None, rack: int | None = None):
        return svc().decisions(limit, action, node, rack)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
