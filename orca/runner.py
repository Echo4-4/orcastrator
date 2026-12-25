"""Runs terraform against the generated HCL and streams output into a per-project job log."""
import json
import os
import re
import shutil
import subprocess
import threading
import time

from . import offline, remote_state

ADDR = re.compile(r"^(?:# )?((?:data\.)?[a-z][a-z0-9_]*\.[A-Za-z0-9_\-]+)(?:\[[^\]]*\])?(?::| will | must | has |$)")


def tf_binary():
    return shutil.which("terraform") or shutil.which("tofu")


def tool_versions():
    out = {"terraform": None, "aws_cli": bool(shutil.which("aws")), "platform": offline.this_platform()}
    b = tf_binary()
    if b:
        try:
            r = subprocess.run([b, "version"], capture_output=True, text=True, timeout=15)
            out["terraform"] = (r.stdout.splitlines() or [os.path.basename(b)])[0]
        except (OSError, subprocess.SubprocessError):
            out["terraform"] = os.path.basename(b)
    return out


def check_credentials(profile, region):
    if not shutil.which("aws"):
        return {"ok": None, "msg": "AWS CLI not installed. Terraform can still use environment credentials or an SSO profile."}
    env = dict(os.environ, AWS_REGION=region or "us-east-1")
    if profile:
        env["AWS_PROFILE"] = profile
    try:
        r = subprocess.run(["aws", "sts", "get-caller-identity", "--output", "json"], capture_output=True, text=True, timeout=25, env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "msg": "Timed out talking to AWS."}
    if r.returncode == 0:
        d = json.loads(r.stdout)
        return {"ok": True, "msg": f"Signed in as {d.get('Arn')} (account {d.get('Account')})"}
    return {"ok": False, "msg": (r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "Credentials not found."}


class Job:
    def __init__(self, pid, action, opts=None):
        self.id = f"{int(time.time() * 1000)}"
        self.pid, self.action, self.opts = pid, action, opts or {}
        self.env = self.opts.get("env", "")
        self.status = "running"
        self.lines = []
        self.started, self.ended = time.time(), None
        self.lock = threading.Lock()

    def emit(self, text, stream="out", addr=None, node=None):
        with self.lock:
            self.lines.append({"i": len(self.lines), "t": round(time.time() - self.started, 2), "s": stream,
                               "x": text, "a": addr, "n": node})

    def view(self, since=0):
        with self.lock:
            return {"id": self.id, "action": self.action, "env": self.env, "status": self.status, "ended": self.ended,
                    "lines": self.lines[since:], "total": len(self.lines)}


class Runner:
    def __init__(self, store, providers):
        self.store, self.providers = store, providers
        self.jobs = {}

    def workdir(self, pid, env=""):
        """<project>/tf, or <project>/envs/<env>/tf for an environment: each has its own state and saved plan."""
        d = self.store.dir(pid) / "envs" / env / "tf" if env else self.store.dir(pid) / "tf"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def latest(self, pid):
        return self.jobs.get(pid)

    def plan_state(self, pid, env=""):
        d = self.workdir(pid, env)
        out = {}
        for k in ("plan", "state", "applied"):
            f = d / f"{k}.json"
            if f.exists():
                try:
                    out[k] = json.loads(f.read_text())
                except ValueError:
                    pass
        return out

    def start(self, graph, action, opts=None):
        pid = graph["project"]["id"]
        cur = self.jobs.get(pid)
        if cur and cur.status == "running":
            raise RuntimeError("A run is already in progress for this project.")
        job = Job(pid, action, opts)
        self.jobs[pid] = job
        threading.Thread(target=self._run, args=(job, graph), daemon=True).start()
        return job

    # ---- internals
    def _exec(self, job, args, cwd, env, addr_map, capture=False):
        b = tf_binary()
        job.emit("$ terraform " + " ".join(args), "cmd")
        try:
            p = subprocess.Popen([b] + args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        except OSError as e:
            job.emit(f"Could not start terraform: {e}", "err")
            return 127, ""
        buf = []
        for line in p.stdout:
            line = line.rstrip("\n")
            if capture:
                buf.append(line)
                continue
            m = ADDR.match(line.strip())
            addr = m.group(1) if m else None
            job.emit(line, "out", addr, addr_map.get(addr))
        p.wait()
        return p.returncode, "\n".join(buf)

    def _run(self, job, graph):
        pid = graph["project"]["id"]
        try:
            prov = self.providers.get(graph["settings"].get("provider", "aws"))
            gen = prov.generate(self.providers.strip_visual(graph))
            env_name = (graph.get("settings") or {}).get("_env") or ""
            d = self.workdir(pid, env_name)
            if env_name:
                job.emit(f"Environment: {env_name}", "info")
            (d / "main.tf").write_text(gen["hcl"])
            job.emit(f"Wrote main.tf ({len(gen['hcl'])} bytes, hash {gen['hash']})", "info")
            if not tf_binary():
                job.emit("terraform was not found on PATH. Install Terraform or OpenTofu, then run again.", "err")
                job.status = "failed"
                return
            st = graph["settings"]
            env = dict(os.environ, TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1", AWS_REGION=st.get("region", "us-east-1"),
                       AWS_DEFAULT_REGION=st.get("region", "us-east-1"))
            if st.get("profile"):
                env["AWS_PROFILE"] = st["profile"]
            am = gen["addr_map"]
            common = ["-input=false", "-no-color"]
            act = job.action
            be = st.get("backend") or {}
            wanted = remote_state.fingerprint(be, st.get("_state_key"))
            if be.get("type") == "s3" and act != "offline":
                info = remote_state.tool_info(tf_binary())
                job.emit(info["note"], "info" if info["ok"] else "err")
                if not info["ok"]:
                    job.status = "failed"
                    return
                job.emit(f"State: {wanted} (encrypted, S3 native locking)", "info")
            if act not in ("offline", "migrate"):
                why = self._backend_guard(d, wanted)
                if why:
                    job.emit(why, "err")
                    job.status = "failed"
                    return

            def need_init():
                if (d / ".terraform").exists() and (d / ".terraform.lock.hcl").exists() and remote_state.read_mark(d) == wanted:
                    return 0
                return do_init()

            def do_init():
                changed = (d / ".terraform").exists() and remote_state.read_mark(d) != wanted
                rc_ = self._exec(job, ["init"] + (["-reconfigure"] if changed else []) + common, d, env, am)[0]
                if rc_ == 0:
                    remote_state.write_mark(d, wanted)
                return rc_

            rc = 0
            if act == "init":
                rc = do_init()
            elif act == "migrate":
                rc = self._migrate(job, d, env, am, wanted)
            elif act == "offline":
                rc = self._offline(job, d, gen, env, am)
            elif act == "validate":
                rc = need_init() or self._exec(job, ["validate", "-no-color"], d, env, am)[0]
            elif act == "plan":
                rc = need_init() or self._exec(job, ["plan", "-out=tfplan", "-detailed-exitcode"] + common, d, env, am)[0]
                if rc == 2:
                    rc = 0
                if rc == 0:
                    self._save_plan(job, d, env, gen, (graph.get("settings") or {}).get("policy"))
            elif act == "apply":
                plan = self.plan_state(pid, env_name).get("plan")
                if not plan or plan.get("hash") != gen["hash"] or not (d / "tfplan").exists():
                    job.emit("The saved plan does not match the current diagram. Run Plan first, review it, then Apply.", "err")
                    job.status = "failed"
                    return
                blocked = [f for f in (plan.get("policy") or {}).get("blocked", [])]
                if blocked:
                    for f in blocked:
                        job.emit(f"Blocked by policy: {f['address']}: {f['message']} ({f['rule']})", "err")
                    job.emit("Apply refused: the plan breaks the project's policy. Fix it, or record an override with a reason "
                             "on the Delivery tab, then Plan again.", "err")
                    job.status = "failed"
                    return
                rc = need_init() or self._exec(job, ["apply"] + common + ["tfplan"], d, env, am)[0]
                if rc == 0:
                    self._save_state(job, d, env)
                    (d / "plan.json").unlink(missing_ok=True)
                    (d / "applied.json").write_text(json.dumps({"hash": gen["hash"], "ts": int(time.time())}))
            elif act == "destroy":
                rc = need_init() or self._exec(job, ["destroy", "-auto-approve"] + common, d, env, am)[0]
                if rc == 0:
                    self._save_state(job, d, env)
                    (d / "plan.json").unlink(missing_ok=True)
                    (d / "applied.json").unlink(missing_ok=True)
            job.status = "ok" if rc == 0 else "failed"
            job.emit(f"{act} {'finished' if rc == 0 else 'failed'} (exit {rc})", "info" if rc == 0 else "err")
            if rc != 0:
                self._hint(job)
        except Exception as e:  # noqa: BLE001 - surface anything in the log panel
            job.emit(f"Internal error: {e}", "err")
            job.status = "failed"
        finally:
            job.ended = time.time()
            self._persist(job)

    @staticmethod
    def _backend_guard(d, wanted):
        """Refuse to run against a new backend while the old one still holds the state (that would plan to recreate
        everything). The way forward is Migrate state, which backs up first."""
        mark = remote_state.read_mark(d)
        if mark in (None, wanted):
            return None
        local = remote_state.local_state(d)["resources"]
        if wanted != "local" and mark == "local" and local:
            return (f"This project's state is still on this computer ({local} resource(s)) but the project now uses {wanted}. "
                    "Press Migrate state on the Delivery tab first: Orcastrator backs up the local state, then moves it.")
        if mark != "local" and mark != wanted:
            return (f"The state was last used at {mark}, but the project now uses {wanted}. Press Migrate state on the "
                    "Delivery tab to move it (or change the setting back).")
        return None

    def _migrate(self, job, d, env, am, wanted):
        """Back up local state, move it with init -migrate-state, then check the same resources arrived."""
        mark = remote_state.read_mark(d)
        if mark == wanted and (d / ".terraform").exists():
            job.emit(f"The state is already at {wanted}. Nothing to migrate.", "info")
            return 0
        before = remote_state.state_addresses(d / "terraform.tfstate") if (d / "terraform.tfstate").is_file() else None
        rec = remote_state.backup(d, f"before migrating to {wanted}")
        if rec:
            job.emit(f"Backed up local state to tf/state-backups/{rec['id']}/ ({rec['resources']} resource(s), "
                     "checksums verified).", "info")
        else:
            job.emit("There is no local state file to back up.", "info")
        args = ["init", "-migrate-state", "-force-copy", "-input=false", "-no-color"]
        rc = self._exec(job, args, d, env, am)[0]
        if rc != 0:
            job.emit("Migration failed; nothing was removed. Your backup is in tf/state-backups/.", "err")
            return rc
        rc2, out = self._exec(job, ["state", "list"], d, env, {}, capture=True)
        after = sorted(l.strip() for l in out.splitlines() if l.strip()) if rc2 == 0 else None
        if before is not None:
            if after is None or set(after) != set(before):
                missing = sorted(set(before) - set(after or []))
                job.emit("The new state does not hold the same resources as the old one"
                         + (f" (missing: {', '.join(missing[:10])})" if missing else "") +
                         ". Nothing was removed; your backup is in tf/state-backups/. Check the bucket and key, then try again.", "err")
                return 1
            job.emit(f"Checked: all {len(after)} resource(s) are in the new state.", "info")
        remote_state.write_mark(d, wanted)
        if wanted != "local" and rec:
            for n in remote_state.STATE_FILES:            # the verified copies stay in state-backups/
                (d / n).unlink(missing_ok=True)
            job.emit("Removed the old local state files (verified copies are in tf/state-backups/).", "info")
        if after is not None:
            (d / "state.json").write_text(json.dumps({"addresses": after, "ts": int(time.time())}))
        return 0

    def offline_dir(self, pid):
        return self.workdir(pid) / "offline"

    def _offline(self, job, d, gen, env, am):
        """Download the providers for the chosen platforms into offline/providers and record checksums for all of them."""
        plats = job.opts.get("platforms") or []
        o = self.offline_dir(job.pid)
        shutil.rmtree(o, ignore_errors=True)
        o.mkdir(parents=True)
        (o / "main.tf").write_text(gen["hcl"])
        if (d / ".terraform.lock.hcl").is_file():           # keep the versions you have been testing with
            shutil.copy(d / ".terraform.lock.hcl", o / ".terraform.lock.hcl")
        flags = [f"-platform={p}" for p in plats]
        job.emit("Downloading the providers once, so the export can work without the internet. This can take a few minutes.", "info")
        rc = self._exec(job, ["providers", "mirror"] + flags + ["providers"], o, env, am)[0]
        if rc != 0:
            return rc
        if not any(f.is_file() for f in (o / "providers").rglob("*")):
            job.emit("Terraform finished but downloaded nothing. Does the project use any provider?", "err")
            return 1
        job.emit("Recording checksums for every platform in the lock file.", "info")
        if self._exec(job, ["providers", "lock", "-fs-mirror=providers"] + flags, o, env, am)[0] != 0:
            (o / ".terraform.lock.hcl").unlink(missing_ok=True)
            job.emit("Could not write the lock file. The bundle still works; terraform init will make one.", "info")
        offline.write_meta(o, plats, gen["hcl"])
        job.emit("Providers are ready for: " + ", ".join(plats), "info")
        return 0

    KEEP_RUNS = 50
    MAX_LINES = 5000

    def _runs_dir(self, pid):
        d = self.store.dir(pid) / "runs"
        d.mkdir(exist_ok=True)
        return d

    def _persist(self, job):
        """Save a finished run so it can be reviewed later (survives restarts)."""
        try:
            d = self._runs_dir(job.pid)
            with job.lock:
                lines = job.lines[-self.MAX_LINES:]
            (d / f"{job.id}.json").write_text(json.dumps({
                "id": job.id, "action": job.action, "env": job.env, "status": job.status,
                "started": job.started, "ended": job.ended, "lines": lines}))
            for old in sorted(d.glob("*.json"))[:-self.KEEP_RUNS]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def history(self, pid):
        """Newest first: one summary per saved run (no log lines)."""
        out = []
        try:
            files = sorted(self._runs_dir(pid).glob("*.json"), reverse=True)
        except (OSError, KeyError):
            return out
        for f in files:
            try:
                d = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            out.append({k: d.get(k) for k in ("id", "action", "env", "status", "started", "ended")} | {"count": len(d.get("lines", []))})
        cur = self.jobs.get(pid)
        if cur and cur.status == "running":
            out.insert(0, {"id": cur.id, "action": cur.action, "status": "running", "started": cur.started,
                           "ended": None, "count": len(cur.lines)})
        return out

    def run_log(self, pid, rid):
        if not re.fullmatch(r"\d+", rid or ""):
            raise ValueError("bad run id")
        cur = self.jobs.get(pid)
        if cur and cur.id == rid and cur.status == "running":
            v = cur.view(0)
            return {"id": v["id"], "action": v["action"], "status": v["status"], "started": cur.started,
                    "ended": None, "lines": v["lines"]}
        f = self._runs_dir(pid) / f"{rid}.json"
        if not f.exists():
            raise KeyError("run not found")
        return json.loads(f.read_text())

    HINTS = [
        (("No valid credential sources", "NoCredentialProviders", "failed to get shared config profile", "ExpiredToken",
          "InvalidClientTokenId", "AuthFailure", "SignatureDoesNotMatch", "no EC2 IMDS role found"),
         "AWS credentials are missing or expired. Run `aws configure` (or `aws sso login`), or set the AWS profile in the project settings (click an empty spot on the canvas)."),
        (("Failed to query available provider packages", "Could not retrieve the list of available versions"),
         "Terraform couldn't download the AWS provider. Check your internet connection or proxy, then run init again."),
        (("Error acquiring the state lock",), "Another terraform process holds the state lock. Wait for it to finish, or stop it, then try again."),
        (("Inconsistent dependency lock file", "Missing required provider", "Module not installed"), "Run init again, then retry."),
    ]

    def _hint(self, job):
        with job.lock:
            text = "\n".join(l["x"] for l in job.lines)
        for needles, msg in self.HINTS:
            if any(n in text for n in needles):
                job.emit("Hint: " + msg, "hint")
                return

    def _save_plan(self, job, d, env, gen, pol=None):
        rc, out = self._exec(job, ["show", "-json", "-no-color", "tfplan"], d, env, gen["addr_map"], capture=True)
        if rc != 0:
            return
        try:
            data = json.loads(out)
        except ValueError:
            return
        changes = {}
        for rc_ in data.get("resource_changes", []):
            acts = rc_["change"]["actions"]
            if acts != ["no-op"] and acts != ["read"]:
                changes[rc_["address"]] = acts
        by_node = {}
        for addr, acts in changes.items():
            n = gen["addr_map"].get(addr)
            if n:
                cur = by_node.get(n, [])
                by_node[n] = sorted(set(cur + acts))
        # The policy also runs on the plan itself, which sees resources written as raw HCL that the diagram cannot check.
        from . import policy
        verdict = policy.check_plan(data, pol)
        (d / "plan.json").write_text(json.dumps({"hash": gen["hash"], "changes": changes, "nodes": by_node, "ts": int(time.time()),
                                                 "policy": verdict}))
        c = sum(1 for a in changes.values() if a == ["create"])
        u = sum(1 for a in changes.values() if a == ["update"])
        x = sum(1 for a in changes.values() if "delete" in a)
        job.emit(f"Plan: {c} to add, {u} to change, {x} to destroy.", "info")
        for f in verdict["blocked"]:
            job.emit(f"Blocked by policy: {f['address']}: {f['message']} ({f['rule']}). Apply will refuse this plan.", "err")
        for f in verdict["warned"]:
            job.emit(f"Policy warning: {f['address']}: {f['message']} ({f['rule']})", "hint")

    def _save_state(self, job, d, env):
        rc, out = self._exec(job, ["state", "list"], d, env, {}, capture=True)
        addrs = [l.strip() for l in out.splitlines() if l.strip() and rc == 0]
        (d / "state.json").write_text(json.dumps({"addresses": addrs, "ts": int(time.time())}))
