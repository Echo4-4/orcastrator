"""Starter diagrams."""
import secrets
from . import providers
from .layout import autolayout
from .model import empty_graph, new_id

TEMPLATES = [
    {"id": "blank", "provider": "*", "name": "Blank canvas", "blurb": "Start from nothing."},
    {"id": "web-server", "provider": "aws", "name": "Public web server", "blurb": "VPC, public subnet, internet gateway, security group, one EC2 instance."},
    {"id": "three-tier", "provider": "aws", "name": "3-tier VPC", "blurb": "Two AZs: load balancer, app instances behind NAT, Postgres, S3, IAM role."},
    {"id": "az-vm", "provider": "azure", "name": "Linux VM in a virtual network", "blurb": "Resource group, VNet, subnet, NSG, public IP, NIC and a VM (add your SSH key)."},
    {"id": "gcp-vm", "provider": "gcp", "name": "VM in a VPC", "blurb": "VPC network, subnetwork, SSH firewall rule, service account and one VM instance."},
    {"id": "docker-web", "provider": "docker", "name": "Web container on a network", "blurb": "An nginx image running in a container on its own network, published on port 8080."},
    {"id": "k8s-web", "provider": "kubernetes", "name": "Web app in a namespace", "blurb": "Namespace, a 2-replica nginx Deployment and a Service."},
]


class B:
    def __init__(self, graph):
        self.g, self.types = graph, providers.all_types()

    def node(self, tf, node_name, **attrs):
        spec = self.types[tf]
        a = {}
        for at in spec["attrs"]:
            if "default" in at and at["kind"] not in ("const",):
                d = at["default"]
                if isinstance(d, str):
                    d = d.replace("{name}", node_name.replace("_", "-")).replace("{rand}", secrets.token_hex(3))
                a[at["key"]] = d
        a.update(attrs)
        n = {"id": new_id(), "type": tf, "name": node_name, "attrs": a, "extra": []}
        self.g["nodes"].append(n)
        return n

    def link(self, src, dst, port):
        self.g["edges"].append({"id": f"e_{src['id'][2:]}_{dst['id'][2:]}_{port}", "from": src["id"], "to": dst["id"], "port": port})


def rule(port, cidr=None, sg=None, desc="", proto="tcp"):
    r = {"description": desc, "protocol": proto, "from_port": port, "to_port": port}
    if sg:
        r["sg"] = sg["id"]
    else:
        r["cidr"] = cidr
    return r


def build(template_id, name, provider="aws"):
    g = empty_graph(name, None, provider)
    b = B(g)
    if template_id == "az-vm":
        rg = b.node("azurerm_resource_group", "main")
        vn = b.node("azurerm_virtual_network", "main")
        sn = b.node("azurerm_subnet", "app")
        nsg = b.node("azurerm_network_security_group", "web")
        nsg["attrs"]["security_rules"] = [{"name": "allow-ssh", "priority": 100, "direction": "Inbound", "access": "Allow", "protocol": "Tcp",
                                           "source_port_range": "*", "destination_port_range": "22", "source_address_prefix": "*",
                                           "destination_address_prefix": "*"}]
        pip, nic = b.node("azurerm_public_ip", "web"), b.node("azurerm_network_interface", "web")
        vm = b.node("azurerm_linux_virtual_machine", "web")
        for d in (vn, sn, nsg, pip, nic, vm):
            b.link(rg, d, "rg")
        b.link(vn, sn, "vnet")
        b.link(sn, nic, "subnet")
        b.link(pip, nic, "public_ip")
        b.link(nic, vm, "nics")
    elif template_id == "gcp-vm":
        net, sub = b.node("google_compute_network", "main"), b.node("google_compute_subnetwork", "app")
        fw, sa = b.node("google_compute_firewall", "ssh"), b.node("google_service_account", "app")
        vm = b.node("google_compute_instance", "web", public_ip=True)
        b.link(net, sub, "network")
        b.link(net, fw, "network")
        b.link(sub, vm, "subnet")
        b.link(sa, vm, "sa")
    elif template_id == "docker-web":
        net, im = b.node("docker_network", "app"), b.node("docker_image", "nginx")
        c = b.node("docker_container", "web", ports=[{"internal": 80, "external": 8080, "protocol": "tcp"}])
        b.link(im, c, "image")
        b.link(net, c, "networks")
    elif template_id == "k8s-web":
        ns = b.node("kubernetes_namespace_v1", "prod")
        d = b.node("kubernetes_deployment_v1", "web")
        sv = b.node("kubernetes_service_v1", "web")
        b.link(ns, d, "namespace")
        b.link(ns, sv, "namespace")
    elif template_id == "web-server":
        vpc = b.node("aws_vpc", "main")
        igw = b.node("aws_internet_gateway", "main")
        rt = b.node("aws_route_table", "public")
        sn = b.node("aws_subnet", "public_a", cidr_block="10.0.1.0/24", map_public_ip_on_launch=True)
        sg = b.node("aws_security_group", "web", name="web-sg")
        sg["attrs"]["ingress"] = [rule(80, "0.0.0.0/0", desc="HTTP"), rule(443, "0.0.0.0/0", desc="HTTPS")]
        ec2 = b.node("aws_instance", "web", associate_public_ip_address=True)
        for dst, port in ((igw, "vpc"), (rt, "vpc"), (sn, "vpc"), (sg, "vpc")):
            b.link(vpc, dst, port)
        b.link(igw, rt, "igw")
        b.link(rt, sn, "route_table")
        b.link(sn, ec2, "subnet")
        b.link(sg, ec2, "security_groups")
    elif template_id == "three-tier":
        vpc = b.node("aws_vpc", "main")
        igw = b.node("aws_internet_gateway", "main")
        eip = b.node("aws_eip", "nat")
        pub = [b.node("aws_subnet", f"public_{z}", cidr_block=f"10.0.{i}.0/24", availability_zone=z, map_public_ip_on_launch=True)
               for i, z in ((1, "a"), (2, "b"))]
        app = [b.node("aws_subnet", f"app_{z}", cidr_block=f"10.0.{i}.0/24", availability_zone=z)
               for i, z in ((11, "a"), (12, "b"))]
        data = [b.node("aws_subnet", f"data_{z}", cidr_block=f"10.0.{i}.0/24", availability_zone=z)
                for i, z in ((21, "a"), (22, "b"))]
        nat = b.node("aws_nat_gateway", "main")
        rt_pub, rt_app = b.node("aws_route_table", "public"), b.node("aws_route_table", "private")
        sg_lb = b.node("aws_security_group", "alb", name="alb-sg")
        sg_app = b.node("aws_security_group", "app", name="app-sg")
        sg_db = b.node("aws_security_group", "db", name="db-sg")
        sg_lb["attrs"]["ingress"] = [rule(80, "0.0.0.0/0", desc="HTTP")]
        sg_app["attrs"]["ingress"] = [rule(8080, sg=sg_lb, desc="From the load balancer")]
        sg_db["attrs"]["ingress"] = [rule(5432, sg=sg_app, desc="Postgres from the app tier")]
        role = b.node("aws_iam_role", "app", managed_policies=["AmazonSSMManagedInstanceCore"])
        apps = [b.node("aws_instance", f"app_{i}") for i in (1, 2)]
        lb = b.node("aws_lb", "web")
        tg = b.node("aws_lb_target_group", "app", port=8080)
        ls = b.node("aws_lb_listener", "http")
        db = b.node("aws_db_instance", "main")
        s3 = b.node("aws_s3_bucket", "assets")
        for dst, port in [(igw, "vpc"), (rt_pub, "vpc"), (rt_app, "vpc"), (sg_lb, "vpc"), (sg_app, "vpc"), (sg_db, "vpc"), (tg, "vpc")] \
                + [(s, "vpc") for s in pub + app + data]:
            b.link(vpc, dst, port)
        b.link(igw, rt_pub, "igw")
        b.link(nat, rt_app, "nat")
        for s in pub:
            b.link(rt_pub, s, "route_table")
        for s in app:
            b.link(rt_app, s, "route_table")
        b.link(pub[0], nat, "subnet")
        b.link(eip, nat, "eip")
        for a, s in zip(apps, app):
            b.link(s, a, "subnet")
            b.link(sg_app, a, "security_groups")
            b.link(role, a, "iam_role")
            b.link(a, tg, "targets")
        for s in pub:
            b.link(s, lb, "subnets")
        b.link(sg_lb, lb, "security_groups")
        b.link(lb, ls, "lb")
        b.link(tg, ls, "target_group")
        for s in data:
            b.link(s, db, "subnets")
        b.link(sg_db, db, "security_groups")
    autolayout(g)
    return g
