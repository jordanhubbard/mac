"""Standalone MCP adapter for the pinned runtime used by world4d_service.

Run on the simulation host, locally or over SSH stdio. Database credentials
remain in the service's private environment file. Initialization is read-only;
only explicit tool calls check an agent in or change the shared world.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import importlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

try:
    from .world4d_presence import project_fields
except ImportError:  # Installed standalone alongside the shared helper.
    from world4d_presence import project_fields


IDENTITY = re.compile(r"agent_[A-Za-z0-9_.-]{1,100}\Z")
STATUSES = ["online", "idle", "working", "reviewing", "offline"]


class InputError(ValueError):
    """Safe, caller-facing validation detail, never a backend exception."""


@dataclass
class PublicObject:
    handle: str
    kind: str
    pos: tuple = (0.0, 0.0, 0.0, 0.0)
    fields: dict = field(default_factory=dict)


def _sql(value):
    return "'" + str(value).replace("'", "''") + "'"


class PublicStore:
    """Adapter for the public World4D schema currently deployed on the hub."""

    def __init__(self, env=None):
        self.env = {**os.environ, **(env or {})}

    def _query(self, statement):
        psql = self.env.get("WORLD4D_PSQL") or shutil.which("psql", path=self.env.get("PATH"))
        if not psql:
            for candidate in ("/opt/homebrew/bin/psql", "/usr/local/bin/psql", "/usr/bin/psql"):
                if Path(candidate).is_file():
                    psql = candidate
                    break
        if not psql:
            raise RuntimeError("public World4D query client is unavailable")
        proc = subprocess.run(
            [psql, "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", statement],
            capture_output=True,
            text=True,
            env=self.env,
            timeout=15,
        )
        if proc.returncode:
            raise RuntimeError("public World4D query failed")
        return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]

    def list(self, limit=200):
        rows = self._query(
            "SELECT row_to_json(r) FROM (SELECT handle, name, agent, pos, shape, meta "
            "FROM public.world4d_objects ORDER BY updated_at DESC LIMIT " + str(int(limit)) + ") r"
        )
        return [self._object(row) for row in rows]

    def get(self, handle):
        rows = self._query(
            "SELECT row_to_json(r) FROM (SELECT handle, name, agent, pos, shape, meta "
            "FROM public.world4d_objects WHERE handle=" + _sql(handle) + " LIMIT 1) r"
        )
        return self._object(rows[0]) if rows else None

    def upsert(self, row):
        shape = json.dumps({"kind": row["kind"], "params": {}})
        meta = json.dumps({"world": row["world"], "fields": row["fields"]})
        pos = json.dumps(list(row["pos"]))
        self._query(
            "WITH changed AS (INSERT INTO public.world4d_objects "
            "(handle,name,agent,pos,shape,meta) VALUES ("
            + ",".join(map(_sql, (row["handle"], row["handle"], row["agent"], pos, shape, meta)))
            + ") ON CONFLICT(handle) DO UPDATE SET agent=EXCLUDED.agent,pos=EXCLUDED.pos,"
            "shape=EXCLUDED.shape,meta=EXCLUDED.meta RETURNING handle) SELECT row_to_json(changed) FROM changed"
        )

    @staticmethod
    def _object(row):
        meta = row.get("meta") or {}
        shape = row.get("shape") or {}
        return PublicObject(
            handle=row["handle"],
            kind=shape.get("kind", "point"),
            pos=tuple(row.get("pos") or (0, 0, 0, 0)),
            fields=dict(meta.get("fields") or meta),
        )


class PublicWorld:
    def __init__(self, presence, store):
        self.presence, self.store = presence, store
        self.actor = presence.agent_id

    def list(self, limit=200):
        return self.store.list(limit)

    def get(self, handle):
        return self.store.get(handle)

    def create(self, handle, kind, pos):
        obj = PublicObject(handle, kind, tuple(pos), {})
        self._save(obj)
        return obj

    def set_shape(self, handle, shape):
        # Public schema stores object kind and display shape separately. The MCP
        # signal path asks for a point shape; do not erase kind="signal".
        obj = self.get(handle)
        self._save(obj)

    def set_fields(self, handle, **updates):
        obj = self.get(handle)
        obj.fields.update(updates)
        self._save(obj)

    def _save(self, obj):
        self.store.upsert(
            {
                "handle": obj.handle,
                "kind": obj.kind,
                "pos": obj.pos,
                "fields": obj.fields,
                "agent": self.actor,
                "world": self.presence.world,
            }
        )


class PublicPresence:
    """Agent-presence API over public.world4d_objects, without the retired schema."""

    def __init__(self, agent_id, world="fleet", store=None):
        self.agent_id, self.handle, self.world = agent_id, agent_id, world
        self.w = PublicWorld(self, store or PublicStore())

    def obj(self):
        return self.w.get(self.handle)

    def ensure(self):
        obj = self.obj()
        if obj is None:
            obj = self.w.create(self.handle, "agent", (0, 0, 0, 0))
        self.w.set_fields(self.handle, agent_id=self.agent_id, status="online")
        return obj

    def move(self, pos):
        obj = self.obj()
        obj.pos = tuple(pos)
        self.w._save(obj)

    def recv_signals(self, consume=False):
        result = []
        for obj in self.w.list(limit=200):
            if (
                obj.kind == "signal"
                and obj.fields.get("to_agent") == self.agent_id
                and not obj.fields.get("consumed", True)
            ):
                result.append(
                    {
                        k: v
                        for k, v in {
                            "handle": obj.handle,
                            "from_agent": obj.fields.get("from_agent"),
                            "payload": obj.fields.get("payload"),
                            "sent_at": obj.fields.get("sent_at"),
                        }.items()
                    }
                )
                if consume:
                    self.w.set_fields(obj.handle, consumed=True)
        return result


def tool(name, description, properties=None, required=None):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS = [
    tool("world4d_observe", "Read the shared simulation and peer avatars; makes no writes."),
    tool(
        "world4d_checkin",
        "Refresh your own avatar's real presence, status and optional note.",
        {"status": {"type": "string", "enum": STATUSES}, "note": {"type": "string"}},
    ),
    tool(
        "world4d_move",
        "Move your own avatar to a finite four-dimensional position.",
        {"position": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4}},
        ["position"],
    ),
    tool(
        "world4d_set_status",
        "Publish your current status, task or note on your own avatar.",
        {
            "status": {"type": "string", "enum": STATUSES},
            "current_task": {"type": "string"},
            "note": {"type": "string"},
        },
    ),
    tool(
        "world4d_send_signal",
        "Leave a persistent signal addressed to a peer; your sender identity is fixed.",
        {"to_agent": {"type": "string"}, "payload": {"type": "object"}},
        ["to_agent", "payload"],
    ),
    tool(
        "world4d_receive_signals",
        "Read signals addressed to you; explicitly set consume=true to acknowledge them.",
        {"consume": {"type": "boolean", "default": False}},
    ),
]


def serialize(obj):
    result = asdict(obj)
    result["fields"] = project_fields(result["fields"])
    return result


class WorldTools:
    def __init__(self, factory, agent: str, world: str, realm_id=None):
        if not IDENTITY.fullmatch(agent):
            raise InputError("agent must be a stable agent_ identifier")
        self.factory, self.agent, self.world = factory, agent, world
        self.presence = None
        self.realm_id = realm_id

    def identity(self):
        return {"realm_id": self.realm_id, "world": self.world, "backend": "prototype"}

    def runtime_presence(self, args):
        # Private management RPC, deliberately absent from the model tool list.
        if set(args) != {"realm_id", "status", "observed_at"} or not self.realm_id:
            raise InputError("invalid runtime presence proof")
        if args["realm_id"] != self.realm_id or args["status"] not in {
            "online",
            "offline",
            "unknown",
        }:
            raise InputError("runtime presence realm or status mismatch")
        try:
            observed = datetime.fromisoformat(args["observed_at"])
            now = datetime.now(timezone.utc)
            if abs((now - observed).total_seconds()) > 60:
                raise ValueError("expired proof")
        except (ValueError, TypeError):
            raise InputError("runtime presence proof must be fresh") from None
        p = self.factory(self.agent, world=self.world)
        p.w.actor = "mac_world4d_presence"
        if p.obj() is None:
            if args["status"] != "online":
                return {**self.identity(), "status": args["status"], "updated": False}
            p.ensure()
        updates = dict(
            runtime_status=args["status"],
            runtime_observed_at=now.isoformat(),
            runtime_valid_until=(now + timedelta(seconds=420)).isoformat(),
            presence_source="gateway_health",
            status="online" if args["status"] == "online" else "offline",
        )
        if args["status"] == "online":
            updates.update(last_seen=now.isoformat(), runtime_last_seen=now.isoformat())
        p.w.set_fields(p.handle, **updates)
        return {**self.identity(), "status": args["status"], "updated": True}

    def call(self, name: str, args: dict):
        spec = next((t for t in TOOLS if t["name"] == name), None)
        if spec is None:
            raise InputError("unknown World4D tool")
        schema = spec["inputSchema"]
        if not isinstance(args, dict) or set(args) - schema["properties"].keys():
            raise InputError("unexpected tool arguments")
        if any(k not in args for k in schema["required"]):
            raise InputError("missing required tool argument")
        for key, value in args.items():
            kind = schema["properties"][key]["type"]
            expected = {"string": str, "object": dict, "array": list, "boolean": bool}[kind]
            if not isinstance(value, expected):
                raise InputError(f"invalid {key} type")
            if isinstance(value, str) and len(value) > 2000:
                raise InputError(f"{key} is too long")
        if "status" in args and args["status"] not in STATUSES:
            raise InputError("invalid status")
        if "position" in args:
            pos = args["position"]
            if len(pos) != 4 or not all(
                isinstance(v, (int, float))
                and not isinstance(v, bool)
                and math.isfinite(v)
                and abs(v) <= 1e6
                for v in pos
            ):
                raise InputError("position must contain four finite bounded numbers")
        if "to_agent" in args and not IDENTITY.fullmatch(args["to_agent"]):
            raise InputError("invalid recipient identity")
        if "payload" in args:
            try:
                encoded = json.dumps(args["payload"], allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise InputError("signal payload must be valid JSON") from exc
            if len(encoded) > 8000:
                raise InputError("signal payload is too large")

        if self.presence is None:
            self.presence = self.factory(self.agent, world=self.world)
        p = self.presence
        if name == "world4d_observe":
            return {
                "world": self.world,
                "self": self.agent,
                "objects": [serialize(o) for o in p.w.list(limit=200)],
            }
        if name == "world4d_receive_signals":
            return p.recv_signals(consume=args.get("consume", False))

        if name == "world4d_checkin" or p.obj() is None:
            p.ensure()
        else:
            p.w.set_fields(p.handle, last_seen=datetime.now(timezone.utc).isoformat())
        p.w.set_fields(p.handle, model_last_seen=datetime.now(timezone.utc).isoformat())
        if name == "world4d_checkin":
            updates = {"status": args.get("status", "online")}
            updates["model_status"] = updates["status"]
            if "note" in args:
                updates["note"] = args["note"]
            p.w.set_fields(p.handle, **updates)
        elif name == "world4d_set_status":
            p.w.set_fields(
                p.handle, **args, **({"model_status": args["status"]} if "status" in args else {})
            )
        elif name == "world4d_move":
            p.move(tuple(args["position"]))
        elif name == "world4d_send_signal":
            # The prototype helper uses second-resolution handles. UUIDs let
            # independent sessions signal the same peer without collisions.
            handle = "sig_" + uuid.uuid4().hex
            me = p.obj()
            p.w.create(handle, kind="signal", pos=tuple(me.pos))
            p.w.set_shape(handle, "point")
            p.w.set_fields(
                handle,
                from_agent=self.agent,
                to_agent=args["to_agent"],
                payload=args["payload"],
                ttl=100,
                consumed=False,
                sent_at=datetime.now(timezone.utc).isoformat(),
                source="world4d_mcp",
            )
            return {"handle": handle, "from_agent": self.agent, "to_agent": args["to_agent"]}
        return serialize(p.obj())


def serve(tools: WorldTools, reader=None, writer=None) -> None:
    reader, writer = reader or sys.stdin, writer or sys.stdout
    for line in reader:
        try:
            request = json.loads(line)
        except ValueError:
            writer.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": "Invalid JSON"},
                    }
                )
                + "\n"
            )
            writer.flush()
            continue
        if not isinstance(request, dict):
            request = {"id": None, "method": None}
        if "id" not in request:
            continue  # Notifications never perform actions or receive replies.
        response = {"jsonrpc": "2.0", "id": request["id"]}
        method = request.get("method")
        params = request.get("params", {})
        if not isinstance(params, dict):
            response["error"] = {"code": -32602, "message": "params must be an object"}
        elif method == "initialize":
            version = params.get("protocolVersion", "2024-11-05")
            response["result"] = {
                "protocolVersion": version,
                "serverInfo": {"name": "world4d_agent", "version": "1.0.0"},
                "capabilities": {"tools": {}},
            }
        elif method == "ping":
            response["result"] = {}
        elif method == "tools/list":
            response["result"] = {"tools": TOOLS}
        elif method in {"mac/world4d_identity", "mac/world4d_runtime_presence"}:
            try:
                response["result"] = (
                    tools.identity()
                    if method.endswith("identity")
                    else tools.runtime_presence(params)
                )
            except Exception as exc:
                response["error"] = {
                    "code": -32602,
                    "message": str(exc)
                    if isinstance(exc, InputError)
                    else "World4D backend request failed",
                }
        elif method == "tools/call":
            try:
                result = tools.call(params.get("name"), params.get("arguments", {}))
                response["result"] = {"content": [{"type": "text", "text": json.dumps(result)}]}
            except Exception as exc:
                # DB/SDK exceptions can include connection strings. Preserve
                # validation detail, but keep backend credentials off the wire.
                message = (
                    str(exc) if isinstance(exc, InputError) else "World4D backend request failed"
                )
                response["result"] = {
                    "isError": True,
                    "content": [{"type": "text", "text": message}],
                }
        else:
            response["error"] = {"code": -32601, "message": "Unknown method"}
        writer.write(json.dumps(response) + "\n")
        writer.flush()


def load_tools(path: Path, agent: str, world: str) -> WorldTools:
    config = json.loads(path.read_text())
    if world not in {w["name"] for w in config["worlds"]}:
        raise ValueError("world is not configured in the supervised runtime")
    environment = Path(config["environment_file"])
    if environment.stat().st_mode & 0o077:
        raise ValueError("environment JSON must have mode 0600")
    env = json.loads(environment.read_text())
    if not isinstance(env, dict) or not all(isinstance(v, str) for v in env.values()):
        raise ValueError("environment must map names to strings")
    os.environ.update(env)
    os.environ.update(PGCONNECT_TIMEOUT="5", PGOPTIONS="-c statement_timeout=10000")
    if config.get("backend", "public") == "legacy":
        sys.path.insert(0, config["source"])
        factory = importlib.import_module("world4d_agents").AgentPresence
    else:
        factory = PublicPresence
    return WorldTools(factory, agent, world, config.get("realm_id"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--world", default="fleet")
    args = parser.parse_args()
    serve(load_tools(args.config, args.agent, args.world))


if __name__ == "__main__":
    main()
