import io
from types import SimpleNamespace
from unittest.mock import MagicMock

import docker
import pytest

from orca.runtime import registry


class FakeAPI:
    def containers(self, all=False):
        return [{"Id": "a" * 64, "Names": ["/web"], "Image": "nginx", "ImageID": "sha256:x", "Command": "nginx",
                 "Created": 1, "State": "running", "Status": "Up 3 minutes",
                 "Ports": [{"IP": "0.0.0.0", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},
                           {"IP": "::", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"}],
                 "Labels": {"com.docker.compose.project": "shop", "com.docker.compose.service": "web"},
                 "NetworkSettings": {"Networks": {"bridge": {}}}, "Mounts": []},
                {"Id": "b" * 64, "Names": ["/old"], "Image": "redis", "State": "exited", "Status": "Exited (0)",
                 "Ports": [], "Labels": {}, "NetworkSettings": {"Networks": {}}, "Mounts": []}]

    def inspect_container(self, ref):
        return {"Id": "a" * 64, "State": {"StartedAt": "2024-01-01T00:00:00.123456789Z"}}

    def pull(self, repo, tag=None, stream=True, decode=True, auth_config=None):
        yield {"status": "Pulling from library/alpine", "id": "latest"}
        yield {"status": "Downloading", "id": "abc", "progressDetail": {"current": 5, "total": 10}}
        yield {"status": "Pull complete", "id": "abc"}

    def inspect_image(self, ref):
        return {"RootFS": {"Layers": ["l1", "l2", "l3"]}}

    def images(self):
        return [{"Id": "sha256:" + "c" * 64, "RepoTags": ["alpine:latest"], "Size": 7, "Created": 5}]

    def df(self):
        return {"Images": [{"Size": 100, "Containers": 1}, {"Size": 50, "Containers": 0}], "Containers": [],
                "Volumes": [{"UsageData": {"Size": 10, "RefCount": 0}}], "BuildCache": []}

    def stats(self, cid, stream=False, one_shot=False):
        return {"cpu_stats": {"cpu_usage": {"total_usage": 2000}, "system_cpu_usage": 20000, "online_cpus": 2},
                "precpu_stats": {"cpu_usage": {"total_usage": 1000}, "system_cpu_usage": 10000},
                "memory_stats": {"usage": 1000, "limit": 4000, "stats": {"inactive_file": 200}},
                "networks": {"eth0": {"rx_bytes": 5, "tx_bytes": 6}},
                "blkio_stats": {"io_service_bytes_recursive": [{"op": "Read", "value": 9}, {"op": "Write", "value": 3}]},
                "pids_stats": {"current": 4}}


class FakeClient:
    def __init__(self):
        self.api = FakeAPI()
        self.images = MagicMock()
        self.containers = MagicMock()

    def close(self):
        pass


@pytest.fixture()
def fake(monkeypatch):
    from orca.runtime.docker.runtime import DockerRuntime
    fc = FakeClient()
    monkeypatch.setattr(DockerRuntime, "client", property(lambda self: fc))
    return fc


def test_requires_token(client):
    assert client.get("/api/health").status_code == 200
    r = client.get("/api/hosts", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
    assert client.get("/api/hosts").status_code == 200


def test_default_local_host_and_crud(client):
    hosts = client.get("/api/hosts").json()
    assert len(hosts) == 1 and hosts[0]["kind"] == "local" and hosts[0]["is_default"]
    assert client.post("/api/hosts", json={"name": "bad", "kind": "tcp"}).status_code == 422
    assert client.post("/api/hosts", json={"name": "bad", "kind": "ssh", "url": "example.com"}).status_code == 422
    r = client.post("/api/hosts", json={"name": "prod", "kind": "ssh", "url": "ssh://me@box", "is_default": True})
    assert r.status_code == 201 and r.json()["is_default"]
    assert [h["is_default"] for h in client.get("/api/hosts").json()] == [False, True]
    assert client.post("/api/hosts", json={"name": "prod", "kind": "local"}).status_code == 409
    assert client.delete(f"/api/hosts/{r.json()['id']}").status_code == 200
    assert client.delete("/api/hosts/1").status_code == 409  # keep at least one


def test_preferences_roundtrip(client):
    client.put("/api/preferences", json={"theme": "dark", "refresh": 2})
    assert client.get("/api/preferences").json() == {"theme": "dark", "refresh": 2}


def test_list_containers_dedupes_ports_and_reports_stack(client, fake):
    rows = client.get("/api/hosts/1/containers").json()
    assert [r["name"] for r in rows] == ["old", "web"]
    web = rows[1]
    assert web["ports"] == [{"ip": "0.0.0.0", "private": 80, "public": 8080, "type": "tcp"},
                            {"ip": "::", "private": 80, "public": 8080, "type": "tcp"}]
    assert web["stack"] == "shop" and web["uptime"] > 0 and rows[0]["uptime"] is None


def test_bulk_action_reports_per_container(client, fake):
    ok, bad = MagicMock(), MagicMock()
    bad.stop.side_effect = docker.errors.APIError("boom", explanation="cannot stop")
    fake.containers.get.side_effect = lambda i: ok if i == "a" else bad
    r = client.post("/api/hosts/1/containers/actions", json={"ids": ["a", "b"], "action": "stop"}).json()
    assert {x["id"]: x["ok"] for x in r} == {"a": True, "b": False}
    assert "cannot stop" in [x for x in r if not x["ok"]][0]["error"]
    assert client.post("/api/hosts/1/containers/actions", json={"ids": ["a"], "action": "explode"}).status_code == 422


def test_images_list_has_layer_count(client, fake):
    img = client.get("/api/hosts/1/images").json()[0]
    assert img["layers"] == 3 and img["tags"] == ["alpine:latest"] and img["short_id"] == "c" * 12


def test_system_df_reclaimable(client, fake):
    d = client.get("/api/hosts/1/system/df").json()
    imgs = next(r for r in d["rows"] if r["type"] == "Images")
    assert imgs["size"] == 150 and imgs["reclaimable"] == 50
    assert d["reclaimable"] == 60


def test_system_prune_needs_confirmation(client, fake):
    assert client.post("/api/hosts/1/system/prune", json={}).status_code == 422
    assert client.post("/api/hosts/1/system/prune", json={"confirm": "yes"}).status_code == 422


def test_stats_sample_math(client, fake):
    from orca.runtime.registry import get_runtime
    from orca.db.models import Host
    rt = get_runtime(Host(id=1, name="x"))
    s = rt.stats.sample("abc")
    assert s["cpu"] == 20.0            # (1000/10000)*2 cpus*100, from precpu on first sample
    assert s["mem"] == 800 and s["mem_pct"] == 20.0
    assert (s["net_rx"], s["net_tx"], s["blk_read"], s["blk_write"]) == (5, 6, 9, 3)


def test_pull_job_streams_progress_over_websocket(client, fake):
    jid = client.post("/api/hosts/1/images/pull", json={"image": "alpine"}).json()["job_id"]
    with client.websocket_connect(f"/ws/jobs/{jid}?token=test-token") as ws:
        events = []
        while True:
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "done":
                break
    kinds = [e["type"] for e in events]
    assert kinds.count("progress") == 3 and events[-1]["ok"] is True
    dl = next(e for e in events if e.get("status") == "Downloading")
    assert (dl["current"], dl["total"]) == (5, 10)


def test_websocket_rejects_bad_token_and_foreign_origin(client, fake):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws/hosts/1/events?token=wrong"):
            pass
    assert e.value.code == 4401
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws/hosts/1/events?token=test-token", headers={"origin": "http://evil.example"}):
            pass
    assert e.value.code == 4403


def test_stats_websocket_pushes_samples(client, fake):
    with client.websocket_connect("/ws/hosts/1/stats?token=test-token") as ws:
        msg = ws.receive_json()
    assert msg["type"] == "stats" and msg["samples"][0]["mem_limit"] == 4000


def test_unreachable_daemon_is_a_clear_502(client):
    client.post("/api/hosts", json={"name": "dead", "kind": "tcp", "url": "tcp://127.0.0.1:1"})
    hid = [h for h in client.get("/api/hosts").json() if h["name"] == "dead"][0]["id"]
    r = client.get(f"/api/hosts/{hid}/containers")
    assert r.status_code == 502 and "Cannot reach the Docker host" in r.json()["detail"]
    t = client.post("/api/hosts/test", json={"name": "t", "kind": "tcp", "url": "tcp://127.0.0.1:1"}).json()
    assert t["ok"] is False and t["error"]


def test_stack_validate_and_deploy_persist_revisions(client, fake, monkeypatch):
    bad = client.post("/api/hosts/1/stacks/validate", json={"compose_yaml": "services: {}"}).json()
    assert not bad["ok"]
    good_yaml = "services:\n  web:\n    image: nginx\n"
    assert client.post("/api/hosts/1/stacks/validate", json={"compose_yaml": good_yaml}).json()["services"] == ["web"]
    monkeypatch.setattr("orca.runtime.docker.compose.compose_available", lambda: False)
    r = client.post("/api/hosts/1/stacks", json={"name": "Shop", "compose_yaml": good_yaml})
    assert r.status_code == 202 and r.json()["name"] == "shop"
    client.post("/api/hosts/1/stacks", json={"name": "shop", "compose_yaml": good_yaml + "    restart: always\n"})
    saved = client.get("/api/hosts/1/stacks/shop").json()
    assert len(saved["revisions"]) == 1 and "restart" in saved["compose_yaml"]
    listed = {s["name"]: s for s in client.get("/api/hosts/1/stacks").json()}
    assert listed["shop"]["managed"] and listed["shop"]["state"] == "running"  # from fake container labels
    assert client.delete("/api/hosts/1/stacks/shop").status_code == 200
    assert client.get("/api/hosts/1/stacks/shop").status_code == 404


def test_upload_wraps_plain_files_in_tar(client, fake):
    fake.api.put_archive = MagicMock(return_value=True)
    r = client.put("/api/hosts/1/containers/web/archive?path=/tmp", files={"file": ("hello.txt", io.BytesIO(b"hi"))})
    assert r.status_code == 200
    import tarfile
    data = fake.api.put_archive.call_args[0][2]
    assert tarfile.open(fileobj=io.BytesIO(data)).getnames() == ["hello.txt"]
