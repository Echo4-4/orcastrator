"""AWS resource schema. This is data only; the generator, parser and validator
in aws.py read it, and the browser gets the same JSON from /api/schema, so
palette, inspector and port rules never drift from what the backend enforces.

Adding a resource means adding one entry here (plus a hook in aws.py if it
needs companion resources). Node type ids are Terraform type names, which are
already namespaced by provider (aws_*, azurerm_*, google_*, docker_*, kubernetes_*).
"""

REGIONS = [
    "us-east-1", "us-east-2", "us-west-1", "us-west-2",
    "eu-west-1", "eu-west-2", "eu-west-3", "eu-central-1", "eu-north-1", "eu-south-1",
    "af-south-1", "me-south-1", "ap-south-1", "ap-southeast-1", "ap-southeast-2",
    "ap-northeast-1", "ap-northeast-2", "sa-east-1", "ca-central-1",
]

def _fam(prefix, sizes):
    return [f"{prefix}.{z}" for z in sizes]


_BURST = ["nano", "micro", "small", "medium", "large", "xlarge", "2xlarge"]
_STD = ["large", "xlarge", "2xlarge", "4xlarge", "8xlarge"]
# x86_64 families only: the generated AMI lookup is x86_64, so Graviton types would fail validation.
INSTANCE_GROUPS = [
    ("General purpose, burstable", _fam("t2", _BURST) + _fam("t3", _BURST) + _fam("t3a", _BURST)),
    ("General purpose", _fam("m5", _STD) + _fam("m5a", _STD[:4]) + _fam("m6i", _STD) + _fam("m6a", _STD[:4]) + _fam("m7i", _STD)),
    ("Compute optimized", _fam("c5", ["large", "xlarge", "2xlarge", "4xlarge", "9xlarge"]) + _fam("c5a", _STD[:4])
     + _fam("c6i", _STD) + _fam("c6a", _STD[:4]) + _fam("c7i", _STD)),
    ("Memory optimized", _fam("r5", _STD[:4]) + _fam("r5a", _STD[:4]) + _fam("r6i", _STD) + _fam("r7i", _STD[:4])
     + _fam("x2idn", ["16xlarge"]) + _fam("z1d", ["large", "xlarge", "2xlarge"])),
    ("Storage optimized", _fam("i3", ["large", "xlarge", "2xlarge"]) + _fam("i4i", ["large", "xlarge", "2xlarge", "4xlarge"])
     + _fam("d3", ["xlarge", "2xlarge"])),
    ("Accelerated (GPU / inference)", _fam("g4dn", ["xlarge", "2xlarge", "4xlarge"]) + _fam("g5", ["xlarge", "2xlarge", "4xlarge"])
     + ["p3.2xlarge", "p4d.24xlarge", "inf1.xlarge", "inf1.2xlarge"]),
]
INSTANCE_TYPES = [t for _, ts in INSTANCE_GROUPS for t in ts]

DB_GROUPS = [
    ("Burstable", _fam("db.t3", ["micro", "small", "medium", "large"]) + _fam("db.t4g", ["micro", "small", "medium", "large"])),
    ("General purpose", _fam("db.m5", ["large", "xlarge", "2xlarge"]) + _fam("db.m6g", ["large", "xlarge", "2xlarge"])
     + _fam("db.m6i", ["large", "xlarge", "2xlarge"])),
    ("Memory optimized", _fam("db.r5", ["large", "xlarge", "2xlarge"]) + _fam("db.r6g", ["large", "xlarge", "2xlarge"])
     + _fam("db.r6i", ["large", "xlarge"])),
]
DB_CLASSES = [t for _, ts in DB_GROUPS for t in ts]
MANAGED_POLICIES = {
    "AmazonSSMManagedInstanceCore": "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore",
    "CloudWatchAgentServerPolicy": "arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy",
    "AmazonS3ReadOnlyAccess": "arn:aws:iam::aws:policy/AmazonS3ReadOnlyAccess",
    "AmazonS3FullAccess": "arn:aws:iam::aws:policy/AmazonS3FullAccess",
    "AmazonSQSFullAccess": "arn:aws:iam::aws:policy/AmazonSQSFullAccess",
    "AmazonEC2ContainerRegistryReadOnly": "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly",
}
SERVICE_PRINCIPALS = ["ec2.amazonaws.com", "lambda.amazonaws.com", "ecs-tasks.amazonaws.com", "ssm.amazonaws.com"]

CATEGORIES = [
    {"id": "Network", "icon": "Networking-Content-Delivery"},
    {"id": "Compute", "icon": "Compute"},
    {"id": "Storage", "icon": "Storage"},
    {"id": "Database", "icon": "Databases"},
    {"id": "Security", "icon": "Security-Identity"},
]


def A(key, kind="str", label=None, **kw):
    d = {"key": key, "kind": kind, "label": label or key.replace("_", " ").capitalize()}
    d.update(kw)
    return d


def P(key, label, target, tf_attr=None, kind="attr", **kw):
    d = {"key": key, "label": label, "target": target if isinstance(target, list) else [target],
         "tf_attr": tf_attr, "kind": kind, "required": False, "multi": False, "output": "id"}
    d.update(kw)
    return d


TAGS = A("tags", "tags", "Tags", default={})

TYPES = [
    {
        "tf": "aws_vpc", "label": "VPC", "category": "Network", "icon": "vpc", "tile": "full",
        "container": True, "size": [660, 440], "sub": ["cidr_block"], "tags": True,
        "attrs": [
            A("cidr_block", "cidr", "CIDR block", required=True, default="10.0.0.0/16"),
            A("enable_dns_support", "bool", "DNS support", default=True, tf_default=True),
            A("enable_dns_hostnames", "bool", "DNS hostnames", default=True, tf_default=False),
            TAGS,
        ],
        "ports": [],
        "outputs": ["id", "arn", "cidr_block"],
    },
    {
        "tf": "aws_subnet", "label": "Subnet", "category": "Network", "icon": "subnet_private", "tile": "full",
        "container": True, "size": [280, 190], "sub": ["cidr_block", "availability_zone"], "tags": True,
        "attrs": [
            A("cidr_block", "cidr", "CIDR block", required=True, default="10.0.1.0/24"),
            A("availability_zone", "az", "Availability zone", required=True, default="a"),
            A("map_public_ip_on_launch", "bool", "Auto-assign public IP", default=False, tf_default=False),
            TAGS,
        ],
        "ports": [
            P("vpc", "VPC", "aws_vpc", "vpc_id", required=True),
            P("route_table", "Route table", "aws_route_table", kind="assoc",
              assoc={"type": "aws_route_table_association", "self_attr": "subnet_id", "other_attr": "route_table_id"}),
        ],
        "outputs": ["id", "arn", "cidr_block", "availability_zone"],
    },
    {
        "tf": "aws_internet_gateway", "label": "Internet gateway", "category": "Network", "icon": "igw", "tile": "light",
        "sub": [], "tags": True,
        "attrs": [TAGS],
        "ports": [P("vpc", "VPC", "aws_vpc", "vpc_id", required=True)],
        "outputs": ["id", "arn"],
    },
    {
        "tf": "aws_eip", "label": "Elastic IP", "category": "Network", "icon": "eip", "tile": "light",
        "sub": [], "tags": True,
        "attrs": [A("domain", "select", "Domain", options=["vpc"], default="vpc", tf_default="vpc"), TAGS],
        "ports": [],
        "outputs": ["id", "public_ip"],
    },
    {
        "tf": "aws_nat_gateway", "label": "NAT gateway", "category": "Network", "icon": "nat", "tile": "light",
        "sub": [], "tags": True,
        "attrs": [TAGS],
        "ports": [
            P("subnet", "Subnet", "aws_subnet", "subnet_id", required=True),
            P("eip", "Elastic IP", "aws_eip", "allocation_id", required=True),
        ],
        "outputs": ["id"],
    },
    {
        "tf": "aws_route_table", "label": "Route table", "category": "Network", "icon": "route_table", "tile": "light",
        "sub": [], "tags": True,
        "attrs": [TAGS],
        "ports": [
            P("vpc", "VPC", "aws_vpc", "vpc_id", required=True),
            P("igw", "Internet route", "aws_internet_gateway", kind="nested",
              nested={"block": "route", "attr": "gateway_id", "extra": {"cidr_block": "0.0.0.0/0"}}),
            P("nat", "NAT route", "aws_nat_gateway", kind="nested",
              nested={"block": "route", "attr": "nat_gateway_id", "extra": {"cidr_block": "0.0.0.0/0"}}),
        ],
        "outputs": ["id"],
    },
    {
        "tf": "aws_security_group", "label": "Security group", "category": "Network", "icon": "sg", "tile": "light",
        "sub": [], "tags": True,
        "attrs": [
            A("name", "str", "Group name", required=True, default="{name}-sg"),
            A("description", "str", "Description", default="Managed by Orcastrator", required=True),
            A("ingress", "rules", "Inbound rules", default=[]),
            A("egress", "rules", "Outbound rules",
              default=[{"description": "All outbound", "protocol": "-1", "from_port": 0, "to_port": 0, "cidr": "0.0.0.0/0"}]),
            TAGS,
        ],
        "ports": [P("vpc", "VPC", "aws_vpc", "vpc_id", required=True)],
        "outputs": ["id", "arn"],
    },
    {
        "tf": "aws_instance", "label": "EC2 instance", "category": "Compute", "icon": "ec2", "tile": "light",
        "sub": ["instance_type"], "tags": True,
        "attrs": [
            A("ami_mode", "select", "Image", virtual=True, default="latest_al2023",
              options=["latest_al2023", "custom"], option_labels={"latest_al2023": "Latest Amazon Linux 2023", "custom": "Custom AMI id"}),
            A("ami", "str", "AMI id", virtual=True, show_if={"ami_mode": "custom"}, placeholder="ami-0123456789abcdef0"),
            A("instance_type", "select", "Instance type", required=True, options=INSTANCE_TYPES, groups=INSTANCE_GROUPS, default="t3.micro"),
            A("new_key", "bool", "Create a new SSH key pair", virtual=True, default=False,
              help="Orcastrator makes the key on this computer and gives AWS only the public half. The private .pem stays in "
                   "~/.orcastrator/keys and never goes into your Terraform files or state. Download it from the Servers page."),
            A("public_key", "text", "Public key", virtual=True, show_if={"new_key": True},
              help="Filled in for you. You can paste your own public key here instead (then no .pem is made)."),
            A("key_name", "str", "Key pair name", placeholder="optional; prefer SSM Session Manager"),
            A("associate_public_ip_address", "bool", "Public IP", default=False, tf_default=False),
            A("root_volume_size", "int", "Root volume (GiB)", virtual=True, default=20, min=8, max=16384),
            A("imdsv2", "bool", "Require IMDSv2", virtual=True, default=True),
            A("install_docker", "bool", "Install Docker on first boot", virtual=True, default=False,
              help="Adds a startup script that installs and starts Docker. It runs once, when the instance is first created. "
                   "Ignored if you write your own user data below."),
            A("user_data", "text", "User data script"),
            TAGS,
        ],
        "ports": [
            P("subnet", "Subnet", "aws_subnet", "subnet_id", required=True),
            P("security_groups", "Security groups", "aws_security_group", "vpc_security_group_ids", multi=True),
            P("iam_role", "IAM role", "aws_iam_role", kind="hook"),
        ],
        "outputs": ["id", "arn", "private_ip", "public_ip", "availability_zone"],
    },
    {
        "tf": "aws_ebs_volume", "label": "EBS volume", "category": "Storage", "icon": "ebs", "tile": "light",
        "sub": ["size", "type"], "tags": True,
        "attrs": [
            A("size", "int", "Size (GiB)", required=True, default=20, min=1, max=16384),
            A("type", "select", "Volume type", options=["gp3", "gp2", "io1", "io2", "st1", "sc1"], default="gp3", tf_default="gp2"),
            A("encrypted", "bool", "Encrypted", default=True, tf_default=False),
            A("availability_zone", "az", "Availability zone", help="Only needed when not attached to an instance."),
            TAGS,
        ],
        "ports": [
            P("instance", "Attach to instance", "aws_instance", kind="assoc",
              assoc={"type": "aws_volume_attachment", "self_attr": "volume_id", "other_attr": "instance_id",
                     "extra": {"device_name": "/dev/sdf"}}),
        ],
        "outputs": ["id", "arn"],
    },
    {
        "tf": "aws_lb", "label": "Application LB", "category": "Network", "icon": "alb", "tile": "light",
        "sub": [], "tags": True,
        "attrs": [
            A("name", "str", "Name", required=True, default="{name}-lb"),
            A("load_balancer_type", "const", value="application"),
            A("internal", "bool", "Internal only", default=False, tf_default=False),
            A("enable_deletion_protection", "bool", "Deletion protection", default=False, tf_default=False),
            TAGS,
        ],
        "ports": [
            P("subnets", "Subnets", "aws_subnet", "subnets", required=True, multi=True, min=2),
            P("security_groups", "Security groups", "aws_security_group", "security_groups", multi=True),
        ],
        "outputs": ["id", "arn", "dns_name"],
    },
    {
        "tf": "aws_lb_target_group", "label": "Target group", "category": "Network", "icon": "elb", "tile": "full",
        "sub": ["port", "protocol"], "tags": True,
        "attrs": [
            A("name", "str", "Name", required=True, default="{name}-tg"),
            A("port", "int", "Port", required=True, default=80, min=1, max=65535),
            A("protocol", "select", "Protocol", required=True, options=["HTTP", "HTTPS", "TCP"], default="HTTP"),
            A("target_type", "const", value="instance"),
            TAGS,
        ],
        "ports": [
            P("vpc", "VPC", "aws_vpc", "vpc_id", required=True),
            P("targets", "Targets", "aws_instance", kind="assoc", multi=True,
              assoc={"type": "aws_lb_target_group_attachment", "self_attr": "target_group_arn", "self_output": "arn",
                     "other_attr": "target_id"}),
        ],
        "outputs": ["id", "arn"],
    },
    {
        "tf": "aws_lb_listener", "label": "Listener", "category": "Network", "icon": "elb", "tile": "full",
        "sub": ["port", "protocol"],
        "attrs": [
            A("port", "int", "Port", required=True, default=80, min=1, max=65535),
            A("protocol", "select", "Protocol", required=True, options=["HTTP", "HTTPS"], default="HTTP"),
        ],
        "ports": [
            P("lb", "Load balancer", "aws_lb", "load_balancer_arn", required=True, output="arn"),
            P("target_group", "Forward to", "aws_lb_target_group", kind="nested", required=True, output="arn",
              nested={"block": "default_action", "attr": "target_group_arn", "extra": {"type": "forward"}}),
        ],
        "outputs": ["id", "arn"],
    },
    {
        "tf": "aws_db_instance", "label": "RDS instance", "category": "Database", "icon": "rds", "tile": "full",
        "sub": ["engine", "instance_class"], "tags": True,
        "attrs": [
            A("identifier", "str", "Identifier", required=True, default="{name}-db"),
            A("engine", "select", "Engine", required=True, options=["postgres", "mysql", "mariadb"], default="postgres"),
            A("engine_version", "str", "Engine version", placeholder="blank = provider default"),
            A("instance_class", "select", "Instance class", required=True, options=DB_CLASSES, groups=DB_GROUPS, default="db.t4g.micro"),
            A("allocated_storage", "int", "Storage (GiB)", required=True, default=20, min=20, max=65536),
            A("db_name", "str", "Database name", default="app"),
            A("username", "str", "Admin user", required=True, default="orca_admin"),
            A("manage_master_user_password", "const", value=True),
            A("multi_az", "bool", "Multi-AZ", default=False, tf_default=False),
            A("publicly_accessible", "bool", "Publicly accessible", default=False, tf_default=False),
            A("storage_encrypted", "bool", "Encrypted storage", default=True, tf_default=False),
            A("skip_final_snapshot", "bool", "Skip final snapshot", default=True, tf_default=False),
            TAGS,
        ],
        "ports": [
            P("subnets", "Subnets", "aws_subnet", kind="hook", required=True, multi=True, min=2),
            P("security_groups", "Security groups", "aws_security_group", "vpc_security_group_ids", multi=True),
        ],
        "outputs": ["id", "arn", "endpoint", "address"],
    },
    {
        "tf": "aws_s3_bucket", "label": "S3 bucket", "category": "Storage", "icon": "s3", "tile": "light",
        "sub": ["bucket"], "tags": True,
        "attrs": [
            A("bucket", "str", "Bucket name", required=True, default="orca-{name}-{rand}", help="Globally unique, lowercase."),
            A("force_destroy", "bool", "Force destroy", default=False, tf_default=False),
            A("block_public_access", "bool", "Block public access", virtual=True, default=True),
            A("versioning", "bool", "Versioning", virtual=True, default=False),
            TAGS,
        ],
        "ports": [],
        "outputs": ["id", "arn", "bucket_domain_name"],
    },
    {
        "tf": "aws_iam_role", "label": "IAM role", "category": "Security", "icon": "iam_role", "tile": "light",
        "sub": ["service"], "tags": True,
        "attrs": [
            A("name", "str", "Role name", required=True, default="{name}-role"),
            A("service", "select", "Trusted service", virtual=True, required=True, options=SERVICE_PRINCIPALS, default="ec2.amazonaws.com"),
            A("managed_policies", "multiselect", "Managed policies", virtual=True, options=list(MANAGED_POLICIES), default=[]),
            TAGS,
        ],
        "ports": [],
        "outputs": ["id", "arn", "name"],
    },
]

# A resource the parser could not map. It is kept verbatim and re-emitted as-is.
RAW_TYPE = {
    "tf": "raw", "label": "Raw resource", "category": "Raw", "icon": None, "tile": "light",
    "sub": [], "attrs": [], "ports": [], "outputs": ["id"], "hidden": True,
}

BY_TF = {t["tf"]: t for t in TYPES}
BY_TF["raw"] = RAW_TYPE

# Terraform types that are generated as companions of another node, never as nodes.
COMPANION_TYPES = {
    "aws_route_table_association", "aws_volume_attachment", "aws_lb_target_group_attachment",
    "aws_iam_instance_profile", "aws_db_subnet_group", "aws_s3_bucket_public_access_block",
    "aws_s3_bucket_versioning", "aws_iam_role_policy_attachment",
}

AMI_DATA_NAME = "al2023"
AMI_DATA_BLOCK = '''data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
}'''