"""Golden path: "New web service". Asks for a name, a repo, a size and whether it needs a database, and plans everything
with safe defaults: the AWS infrastructure (as a normal Orcastrator diagram you can change), a container registry, logs,
health checks and alarms, plus the app's Dockerfile, a small starter app and its build-and-deploy workflow.

preview() builds it all without saving anything, so the page can show every resource, every file and the main cost items
before the person confirms. create() saves the project. Nothing is applied to AWS: Plan and Apply (or Propose change)
stay separate steps.

Safe defaults: no SSH (Session Manager instead), only the load balancer can reach the server, IMDSv2, encrypted disks,
the database private and encrypted with its password managed by AWS (Secrets Manager), image scanning, logs kept 30
days, alarms on errors, unhealthy hosts, CPU and database storage.
"""
import json
import re

from .layout import autolayout
from .model import empty_graph
from .templates import B, rule

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
APP_PORT = 8080
HEALTH_PATH = "/healthz"
SIZES = {   # instance type, instance count, database class, database storage (GB), multi-AZ database
    "small": {"label": "Small", "blurb": "Side projects and internal tools", "instance": "t3.small", "count": 1, "db": "db.t4g.micro", "storage": 20, "multi_az": False},
    "medium": {"label": "Medium", "blurb": "A production service with steady traffic", "instance": "t3.medium", "count": 1, "db": "db.t4g.small", "storage": 50, "multi_az": False},
    "large": {"label": "Large", "blurb": "Two servers in two zones, standby database", "instance": "t3.large", "count": 2, "db": "db.t4g.medium", "storage": 100, "multi_az": True},
}
# Approximate monthly on-demand list prices in us-east-1 (730 hours). Other regions differ; data transfer is not included.
PRICES = {"t3.small": 0.0208, "t3.medium": 0.0416, "t3.large": 0.0832,
          "db.t4g.micro": 0.016, "db.t4g.small": 0.032, "db.t4g.medium": 0.065}
HOURS = 730
PRICE_NOTE = ("Rough monthly estimate from AWS on-demand list prices for us-east-1, before free tier, credits, taxes and "
              "data transfer. Check the AWS Pricing Calculator for your region before you apply.")


def normalize(body):
    name = str(body.get("name") or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("Name: 3 to 32 lowercase letters, digits and hyphens, starting with a letter.")
    size = str(body.get("size") or "small")
    if size not in SIZES:
        raise ValueError("Size: small, medium or large.")
    repo = str(body.get("repo") or "").strip().removeprefix("https://github.com/").removesuffix(".git").strip("/")
    if repo and not re.fullmatch(r"[A-Za-z0-9_.-]{1,39}/[A-Za-z0-9_.-]{1,100}", repo):
        raise ValueError("Repository: owner/name, such as acme/shop.")
    return {"name": name, "size": size, "database": bool(body.get("database")), "repo": repo,
            "port": APP_PORT, "health_path": HEALTH_PATH, "app_dir": f"apps/{name}"}


def _snake(s):
    return s.replace("-", "_")


def build_graph(svc, region="us-east-1"):
    name, size = svc["name"], SIZES[svc["size"]]
    g = empty_graph(name, None, "aws")
    g["settings"]["region"] = region
    b = B(g)
    tags = {"orcastrator-service": name}
    vpc = b.node("aws_vpc", "main", cidr_block="10.0.0.0/16", tags=dict(tags))
    igw = b.node("aws_internet_gateway", "main")
    rt = b.node("aws_route_table", "public")
    pub = [b.node("aws_subnet", f"public_{z}", cidr_block=f"10.0.{i}.0/24", availability_zone=f"{region}{z}", map_public_ip_on_launch=False)
           for i, z in ((1, "a"), (2, "b"))]
    sg_lb = b.node("aws_security_group", "alb", name=f"{name}-alb", description="Load balancer: HTTP from the internet")
    sg_app = b.node("aws_security_group", "app", name=f"{name}-app", description="App servers: only from the load balancer")
    sg_lb["attrs"]["ingress"] = [rule(80, "0.0.0.0/0", desc="HTTP from the internet")]
    sg_app["attrs"]["ingress"] = [rule(svc["port"], sg=sg_lb, desc="From the load balancer")]
    role = b.node("aws_iam_role", "app", name=f"{name}-app",
                  managed_policies=["AmazonSSMManagedInstanceCore", "AmazonEC2ContainerRegistryReadOnly", "CloudWatchAgentServerPolicy"])
    apps = [b.node("aws_instance", f"app_{i + 1}", instance_type=size["instance"], associate_public_ip_address=True, imdsv2=True,
                   install_docker=True, root_volume_size=20, tags=dict(tags, Name=f"{name}-{i + 1}"))
            for i in range(size["count"])]
    lb = b.node("aws_lb", "web", name=f"{name}-web", tags=dict(tags))
    tg = b.node("aws_lb_target_group", "app", name=f"{name}-app", port=svc["port"], protocol="HTTP")
    tg["extra"].append({"kind": "block", "key": "health_check", "text":
                        f'health_check {{\n    path                = "{svc["health_path"]}"\n    matcher             = "200"\n'
                        f'    interval            = 15\n    healthy_threshold   = 2\n    unhealthy_threshold = 3\n  }}'})
    ls = b.node("aws_lb_listener", "http", port=80, protocol="HTTP")
    for dst, port in [(igw, "vpc"), (rt, "vpc"), (sg_lb, "vpc"), (sg_app, "vpc"), (tg, "vpc")] + [(s, "vpc") for s in pub]:
        b.link(vpc, dst, port)
    b.link(igw, rt, "igw")
    for s in pub:
        b.link(rt, s, "route_table")
        b.link(s, lb, "subnets")
    for i, a in enumerate(apps):
        b.link(pub[i % 2], a, "subnet")
        b.link(sg_app, a, "security_groups")
        b.link(role, a, "iam_role")
        b.link(a, tg, "targets")
    b.link(sg_lb, lb, "security_groups")
    b.link(lb, ls, "lb")
    b.link(tg, ls, "target_group")
    db = None
    if svc["database"]:
        data = [b.node("aws_subnet", f"data_{z}", cidr_block=f"10.0.{i}.0/24", availability_zone=f"{region}{z}") for i, z in ((21, "a"), (22, "b"))]
        sg_db = b.node("aws_security_group", "db", name=f"{name}-db", description="Database: only from the app servers")
        sg_db["attrs"]["ingress"] = [rule(5432, sg=sg_app, desc="Postgres from the app servers")]
        db = b.node("aws_db_instance", "main", identifier=f"{name}-db", engine="postgres", instance_class=size["db"],
                    allocated_storage=size["storage"], db_name="app", multi_az=size["multi_az"], publicly_accessible=False,
                    storage_encrypted=True, skip_final_snapshot=False, tags=dict(tags))
        db["extra"] += [{"kind": "attr", "key": "backup_retention_period", "text": "backup_retention_period = 7"},
                        {"kind": "attr", "key": "deletion_protection", "text": "deletion_protection = true"},
                        {"kind": "attr", "key": "final_snapshot_identifier", "text": f'final_snapshot_identifier = "{name}-db-final"'}]
        b.link(vpc, sg_db, "vpc")
        for s in data:
            b.link(vpc, s, "vpc")
            b.link(s, db, "subnets")
        b.link(sg_db, db, "security_groups")
    g["raw_blocks"] = raw_blocks(svc, lb, tg, apps, role, db)
    g["settings"]["service"] = svc
    autolayout(g)
    return g


def raw_blocks(svc, lb, tg, apps, role, db):
    """What the diagram has no box for: registry, logs, alarms, and the app's read access to its database secret."""
    n, sn = svc["name"], _snake(svc["name"])
    out = [
        f'''resource "aws_ecr_repository" "{sn}" {{
  name                 = "{n}"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {{
    scan_on_push = true
  }}
  encryption_configuration {{
    encryption_type = "AES256"
  }}
}}''',
        f'''resource "aws_ecr_lifecycle_policy" "{sn}" {{
  repository = aws_ecr_repository.{sn}.name
  policy = jsonencode({{
    rules = [{{
      rulePriority = 1
      description  = "Keep the last 30 images"
      selection    = {{ tagStatus = "any", countType = "imageCountMoreThan", countNumber = 30 }}
      action       = {{ type = "expire" }}
    }}]
  }})
}}''',
        f'''resource "aws_cloudwatch_log_group" "{sn}" {{
  name              = "/orcastrator/{n}"
  retention_in_days = 30
}}''',
        f'''resource "aws_iam_role_policy" "{sn}_logs" {{
  name = "{n}-logs"
  role = aws_iam_role.{role["name"]}.id
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${{aws_cloudwatch_log_group.{sn}.arn}}:*"
    }}]
  }})
}}''',
        f'''resource "aws_sns_topic" "{sn}_alarms" {{
  name              = "{n}-alarms"
  kms_master_key_id = "alias/aws/sns"
}}''',
        _alarm(f"{sn}_5xx", f"{n}: server errors", "HTTPCode_Target_5XX_Count", "AWS/ApplicationELB", "Sum", 10, 300, 1,
               {"LoadBalancer": f"aws_lb.{lb['name']}.arn_suffix"}, sn, "The app answered with 10 or more server errors in 5 minutes."),
        _alarm(f"{sn}_unhealthy", f"{n}: unhealthy servers", "UnHealthyHostCount", "AWS/ApplicationELB", "Maximum", 1, 60, 3,
               {"LoadBalancer": f"aws_lb.{lb['name']}.arn_suffix", "TargetGroup": f"aws_lb_target_group.{tg['name']}.arn_suffix"}, sn,
               f"A server failed the health check ({svc['health_path']}) for 3 minutes."),
    ]
    for a in apps:
        out.append(_alarm(f"{sn}_{a['name']}_cpu", f"{n}: {a['name']} CPU high", "CPUUtilization", "AWS/EC2", "Average", 80, 300, 3,
                          {"InstanceId": f"aws_instance.{a['name']}.id"}, sn, "CPU above 80% for 15 minutes."))
    if db:
        out += [
            _alarm(f"{sn}_db_cpu", f"{n}: database CPU high", "CPUUtilization", "AWS/RDS", "Average", 80, 300, 3,
                   {"DBInstanceIdentifier": f"aws_db_instance.{db['name']}.identifier"}, sn, "Database CPU above 80% for 15 minutes."),
            _alarm(f"{sn}_db_storage", f"{n}: database storage low", "FreeStorageSpace", "AWS/RDS", "Minimum", 2 * 1024 ** 3, 300, 1,
                   {"DBInstanceIdentifier": f"aws_db_instance.{db['name']}.identifier"}, sn, "Less than 2 GB of database storage left.",
                   op="LessThanThreshold"),
            f'''resource "aws_iam_role_policy" "{sn}_db_secret" {{
  name = "{n}-db-secret"
  role = aws_iam_role.{role["name"]}.id
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Effect   = "Allow"
      Action   = "secretsmanager:GetSecretValue"
      Resource = aws_db_instance.{db["name"]}.master_user_secret[0].secret_arn
    }}]
  }})
}}''',
        ]
    out += [f'''output "{sn}_url" {{
  description = "Where the service answers"
  value       = "http://${{aws_lb.{lb['name']}.dns_name}}"
}}''', f'''output "{sn}_image_repository" {{
  value = aws_ecr_repository.{sn}.repository_url
}}''']
    if db:
        out.append(f'''output "{sn}_db_secret_arn" {{
  description = "Secrets Manager secret with the database password (managed by AWS)"
  value       = aws_db_instance.{db["name"]}.master_user_secret[0].secret_arn
}}''')
    return [{"kind": "resource", "text": t} for t in out]


def _alarm(rid, title, metric, ns, stat, threshold, period, periods, dims, sn, desc, op="GreaterThanOrEqualToThreshold"):
    w = max(len(k) for k in dims)
    d = "\n".join(f"    {k.ljust(w)} = {v}" for k, v in dims.items())
    return f'''resource "aws_cloudwatch_metric_alarm" "{rid}" {{
  alarm_name          = "{title}"
  alarm_description   = "{desc}"
  namespace           = "{ns}"
  metric_name         = "{metric}"
  statistic           = "{stat}"
  period              = {period}
  evaluation_periods  = {periods}
  threshold           = {threshold}
  comparison_operator = "{op}"
  treat_missing_data  = "notBreaching"
  dimensions = {{
{d}
  }}
  alarm_actions = [aws_sns_topic.{sn}_alarms.arn]
  ok_actions    = [aws_sns_topic.{sn}_alarms.arn]
}}'''


# ---- app files ----------------------------------------------------------------------------------------------------

def app_files(svc, apply_role="", region="us-east-1"):
    """The app side, committed next to the infrastructure by Propose change."""
    d, n = svc["app_dir"], svc["name"]
    return {
        f"{d}/Dockerfile": DOCKERFILE.format(port=svc["port"], health=svc["health_path"]),
        f"{d}/.dockerignore": ".git\n__pycache__\n*.pyc\n.env\n",
        f"{d}/app.py": APP_PY.format(port=svc["port"], health=svc["health_path"], name=n),
        f"{d}/README.md": APP_README.format(name=n, health=svc["health_path"], port=svc["port"], dir=d,
                                            db="\n- `DB_SECRET_ARN`: the Secrets Manager secret with the database login (managed by AWS)." if svc["database"] else ""),
        f".github/workflows/{n}-app.yml": app_workflow(svc, apply_role, region),
    }


DOCKERFILE = '''# Starter image: replace app.py with your service. Keep it answering {health} with 200 when healthy.
FROM python:3.12-slim
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY app.py .
USER app
ENV PORT={port}
EXPOSE {port}
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \\
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:{port}{health}', timeout=2).status == 200 else 1)"
CMD ["python", "app.py"]
'''

APP_PY = '''"""Starter service for {name}: replace with your app. It must answer {health} with 200 when it is healthy."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "{health}":
            body, code = {{"status": "ok"}}, 200
        else:
            body, code = {{"service": "{name}", "version": os.environ.get("APP_VERSION", "dev")}}, 200
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):          # one line per request, to stdout (goes to CloudWatch Logs)
        print(json.dumps({{"path": self.path, "status": args[1] if len(args) > 1 else "", "client": self.client_address[0]}}), flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "{port}"))), Handler).serve_forever()
'''

APP_README = '''# {name}

Created by Orcastrator's "New web service". The infrastructure is the Orcastrator project `{name}`.

- The container listens on port {port}; the load balancer checks `{health}` every 15 seconds.
- Logs go to CloudWatch Logs, group `/orcastrator/{name}`, kept 30 days.
- Alarms go to the SNS topic `{name}-alarms`: subscribe your email to it in the AWS console.
- Push to the default branch with changes under `{dir}/` to build, scan and deploy the image
  (`.github/workflows/{name}-app.yml`). Deployments wait for approval in the `production` environment.

Environment variables the app gets:
- `PORT`, `APP_VERSION` (the git commit).{db}
'''


def app_workflow(svc, apply_role="", region="us-east-1"):
    n, d = svc["name"], svc["app_dir"]
    role = apply_role or "${{ vars.ORCA_APPLY_ROLE_ARN }}"
    return f'''# Generated by Orcastrator for the service "{n}": build the image, push it to ECR, deploy it with SSM.
# AWS access is GitHub OIDC (the project's apply role): no AWS keys are stored.
name: "{n} · build and deploy"

on:
  push:
    branches: ["main"]
    paths: ["{d}/**", ".github/workflows/{n}-app.yml"]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: {n}-app-deploy
  cancel-in-progress: false

env:
  AWS_REGION: "{region}"
  SERVICE: "{n}"

jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: "production"
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - name: AWS credentials (OIDC)
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: "{role}"
          role-session-name: {n}-deploy-${{{{ github.run_id }}}}
          aws-region: ${{{{ env.AWS_REGION }}}}
      - name: Build and push the image
        id: image
        run: |
          REPO=$(aws ecr describe-repositories --repository-names "$SERVICE" --query 'repositories[0].repositoryUri' --output text)
          aws ecr get-login-password | docker login --username AWS --password-stdin "${{REPO%%/*}}"
          docker build --pull -t "$REPO:$GITHUB_SHA" "{d}"
          docker push "$REPO:$GITHUB_SHA"
          echo "uri=$REPO:$GITHUB_SHA" >> "$GITHUB_OUTPUT"
      - name: Wait for the image scan
        run: |
          aws ecr wait image-scan-complete --repository-name "$SERVICE" --image-id imageTag="$GITHUB_SHA" || true
          aws ecr describe-image-scan-findings --repository-name "$SERVICE" --image-id imageTag="$GITHUB_SHA" \\
            --query 'imageScanFindings.findingSeverityCounts' --output table || true
      - name: Deploy to the servers (SSM, no SSH)
        env:
          IMAGE: ${{{{ steps.image.outputs.uri }}}}
        run: |
          DB_SECRET=$(aws rds describe-db-instances --db-instance-identifier "$SERVICE-db" --query 'DBInstances[0].MasterUserSecret.SecretArn' --output text 2>/dev/null || echo "")
          [ "$DB_SECRET" = "None" ] && DB_SECRET=""
          CMD="set -e; aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin ${{IMAGE%%/*}}; docker pull $IMAGE; docker rm -f $SERVICE || true; docker run -d --name $SERVICE --restart unless-stopped -p {svc["port"]}:{svc["port"]} -e APP_VERSION=$GITHUB_SHA -e AWS_REGION=$AWS_REGION -e DB_SECRET_ARN=$DB_SECRET --log-driver awslogs --log-opt awslogs-region=$AWS_REGION --log-opt awslogs-group=/orcastrator/$SERVICE --log-opt awslogs-stream=$SERVICE-$GITHUB_SHA $IMAGE"
          ID=$(aws ssm send-command --document-name AWS-RunShellScript --comment "$SERVICE $GITHUB_SHA" \\
            --targets "Key=tag:orcastrator-service,Values=$SERVICE" --parameters "commands=[\\"$CMD\\"]" \\
            --query Command.CommandId --output text)
          for i in $(seq 1 60); do
            S=$(aws ssm list-commands --command-id "$ID" --query 'Commands[0].Status' --output text)
            case "$S" in Success) echo "Deployed $GITHUB_SHA"; break;; Failed|Cancelled|TimedOut) echo "::error::Deploy $S"; exit 1;; esac
            sleep 5
          done
      - name: Check the health endpoint
        run: |
          DNS=$(aws elbv2 describe-load-balancers --names "$SERVICE-web" --query 'LoadBalancers[0].DNSName' --output text)
          for i in $(seq 1 24); do curl -fsS "http://$DNS{svc["health_path"]}" && exit 0; sleep 5; done
          echo "::error::{svc["health_path"]} did not answer 200 after 2 minutes"; exit 1
'''


# ---- preview ------------------------------------------------------------------------------------------------------

WHY = {
    "aws_vpc": "Private network for the service", "aws_internet_gateway": "Internet access for the load balancer",
    "aws_route_table": "Routes the public subnets to the internet", "aws_subnet": "Subnet in its own availability zone",
    "aws_security_group": "Firewall", "aws_iam_role": "Server identity: Session Manager, image pulls, logs (no keys on the server)",
    "aws_instance": "Runs the container (Docker); no SSH, IMDSv2, encrypted disk", "aws_lb": "Public entry point",
    "aws_lb_target_group": "Health check and routing to the servers", "aws_lb_listener": "Listens on port 80",
    "aws_db_instance": "Postgres: private, encrypted, password managed by AWS, 7-day backups, deletion protection",
}


def costs(svc, region="us-east-1"):
    size, items = SIZES[svc["size"]], []
    m = lambda per_hour: round(per_hour * HOURS, 2)  # noqa: E731
    items.append({"item": f"{size['count']} × EC2 {size['instance']}", "monthly": round(size["count"] * m(PRICES[size["instance"]]), 2)})
    items.append({"item": f"{size['count']} × 20 GB encrypted gp3 disk", "monthly": round(size["count"] * 20 * 0.08, 2)})
    items.append({"item": f"{size['count']} × public IPv4 address", "monthly": round(size["count"] * m(0.005), 2)})
    items.append({"item": "Application load balancer (base + ~1 LCU)", "monthly": round(m(0.0225) + m(0.008), 2)})
    if svc["database"]:
        mult = 2 if size["multi_az"] else 1
        items.append({"item": f"RDS Postgres {size['db']}" + (" multi-AZ" if mult == 2 else ""), "monthly": round(mult * m(PRICES[size["db"]]), 2)})
        items.append({"item": f"{size['storage']} GB database storage" + (" (×2, multi-AZ)" if mult == 2 else ""), "monthly": round(mult * size["storage"] * 0.115, 2)})
        items.append({"item": "Database password in Secrets Manager", "monthly": 0.40})
    alarms = 2 + size["count"] + (2 if svc["database"] else 0)
    items.append({"item": f"{alarms} CloudWatch alarms", "monthly": round(alarms * 0.10, 2)})
    items.append({"item": "Logs (~1 GB a month) and images (~1 GB)", "monthly": 0.60})
    total = round(sum(i["monthly"] for i in items), 2)
    note = PRICE_NOTE + ("" if region == "us-east-1" else f" This project is in {region}; prices there differ.")
    return {"items": items, "total": total, "currency": "USD", "note": note}


def preview(body, analyze, region="us-east-1", apply_role=""):
    svc = normalize(body)
    g = build_graph(svc, region)
    g["project"]["id"] = svc["name"]
    a = analyze(g)
    res = [{"type": n["type"], "name": n["name"], "why": WHY.get(n["type"], "")} for n in g["nodes"]]
    for blk in g["raw_blocks"]:
        m = re.match(r'(resource|output) "([^"]+)"(?: "([^"]+)")?', blk["text"])
        if m and m.group(1) == "resource":
            res.append({"type": m.group(2), "name": m.group(3), "why": _raw_why(m.group(2))})
    files = {"main.tf (generated from the diagram)": a["hcl"]}
    files.update(app_files(svc, apply_role, region))
    notes = [
        "Nothing is created in AWS until you Plan and Apply (or merge a pull request with Propose change).",
        "The server sits in a public subnet without a NAT gateway, to save about $33 a month; it accepts traffic only from the load balancer, and there is no SSH (use Session Manager).",
        "The load balancer listens on plain HTTP (port 80). Add an ACM certificate and an HTTPS listener before real users arrive; the policy warns about this.",
        "Alarms go to the SNS topic; subscribe your email to it after Apply.",
    ]
    if svc["database"]:
        notes.append("The database has deletion protection and takes a final snapshot: deleting it takes two deliberate steps.")
    return {"service": svc, "graph": g, "analysis": {k: a[k] for k in ("errors", "warnings", "issues", "hash")},
            "resources": res, "files": [{"path": p, "text": t} for p, t in files.items()], "costs": costs(svc, region), "notes": notes}


def _raw_why(t):
    return {"aws_ecr_repository": "Container registry; images scanned on push, tags immutable",
            "aws_ecr_lifecycle_policy": "Keeps the last 30 images", "aws_cloudwatch_log_group": "App logs, kept 30 days",
            "aws_iam_role_policy": "Least-privilege extra permission for the servers", "aws_sns_topic": "Where alarms are sent (encrypted)",
            "aws_cloudwatch_metric_alarm": "Alarm"}.get(t, "")
