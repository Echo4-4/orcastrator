"""Resource schemas for Azure, GCP, Docker and Kubernetes (data only; see generic.py)."""
from .aws_schema import A, P, TAGS
from .generic import GenericProvider
from .aws import wrap
from ..hcl import quote


def _tags(key="tags", label="Tags"):
    return A(key, "map", label, default={})


def T(tf, label, category, icon, attrs, ports=(), outputs=("id",), sub=(), container=False, size=None, tags=False):
    d = {"tf": tf, "label": label, "category": category, "icon": icon, "tile": "full" if container else "light",
         "sub": list(sub), "tags": False, "attrs": list(attrs), "ports": list(ports), "outputs": list(outputs)}
    if container:
        d["container"], d["size"] = True, size or [520, 340]
    return d


def header(provider, source, version, body):
    def fn(st):
        tf = (f'terraform {{\n  required_version = ">= 1.6"\n\n  required_providers {{\n    {provider} = {{\n'
              f'      source  = "{source}"\n      version = "{version}"\n    }}\n  }}\n}}')
        out = [] if st.get("terraform_raw") else [tf]
        if not st.get("provider_raw"):
            out.append("\n".join(wrap(f'provider "{provider}"', body(st))))
        return out
    return fn


# ------------------------------------------------------------------ Azure
AZ_LOCATIONS = ["eastus", "eastus2", "westus", "westus2", "westus3", "centralus", "northeurope", "westeurope", "uksouth",
                "francecentral", "germanywestcentral", "swedencentral", "southafricanorth", "uaenorth", "centralindia",
                "southeastasia", "eastasia", "japaneast", "koreacentral", "australiaeast", "brazilsouth", "canadacentral"]
AZ_VM = [
    ("B-series (burstable)", ["Standard_B1s", "Standard_B1ms", "Standard_B2s", "Standard_B2ms", "Standard_B4ms"]),
    ("D-series (general purpose)", ["Standard_D2s_v5", "Standard_D4s_v5", "Standard_D8s_v5", "Standard_D2as_v5", "Standard_D4as_v5"]),
    ("E-series (memory)", ["Standard_E2s_v5", "Standard_E4s_v5", "Standard_E8s_v5"]),
    ("F-series (compute)", ["Standard_F2s_v2", "Standard_F4s_v2", "Standard_F8s_v2"]),
    ("L / N-series", ["Standard_L8s_v3", "Standard_NC4as_T4_v3", "Standard_NC6s_v3"]),
]
RG = P("rg", "Resource group", "azurerm_resource_group", "resource_group_name", required=True, output="name",
       also=[{"tf_attr": "location", "output": "location"}])
RG_ONLY = P("rg", "Resource group", "azurerm_resource_group", "resource_group_name", required=True, output="name")
AZ_RULE = {"name": "allow-ssh", "priority": 100, "direction": "Inbound", "access": "Allow", "protocol": "Tcp",
           "source_port_range": "*", "destination_port_range": "22", "source_address_prefix": "*", "destination_address_prefix": "*"}

AZURE_TYPES = [
    T("azurerm_resource_group", "Resource group", "Foundation", "azure/rg", [
        A("name", "str", "Name", required=True, default="{name}-rg"),
        A("location", "select", "Location", required=True, options=AZ_LOCATIONS, default="eastus"), _tags()],
      outputs=("id", "name", "location"), sub=["location"], container=True, size=[700, 470]),
    T("azurerm_virtual_network", "Virtual network", "Network", "azure/vnet", [
        A("name", "str", "Name", required=True, default="{name}-vnet"),
        A("address_space", "list", "Address space", required=True, default=["10.1.0.0/16"]), _tags()],
      [RG], ("id", "name"), sub=["address_space"], container=True, size=[600, 360]),
    T("azurerm_subnet", "Subnet", "Network", "azure/subnet", [
        A("name", "str", "Name", required=True, default="{name}"),
        A("address_prefixes", "list", "Address prefixes", required=True, default=["10.1.1.0/24"])],
      [RG_ONLY, P("vnet", "Virtual network", "azurerm_virtual_network", "virtual_network_name", required=True, output="name")],
      ("id", "name"), sub=["address_prefixes"], container=True, size=[280, 190]),
    T("azurerm_network_security_group", "Network security group", "Network", "azure/nsg", [
        A("name", "str", "Name", required=True, default="{name}-nsg"),
        A("security_rules", "blocks", "Security rules", default=[], block_name="security_rule", row_default=AZ_RULE,
          fields=["name", "priority", "direction", "access", "protocol", "source_port_range", "destination_port_range",
                  "source_address_prefix", "destination_address_prefix"]), _tags()], [RG], ("id", "name")),
    T("azurerm_public_ip", "Public IP", "Network", "azure/pip", [
        A("name", "str", "Name", required=True, default="{name}-pip"),
        A("allocation_method", "select", "Allocation", required=True, options=["Static", "Dynamic"], default="Static"),
        A("sku", "select", "SKU", options=["Standard", "Basic"], default="Standard"), _tags()], [RG], ("id", "ip_address")),
    T("azurerm_network_interface", "Network interface", "Network", "azure/nic", [
        A("name", "str", "Name", required=True, default="{name}-nic"),
        A("ipconf_name", "const", value="internal", tf_key="name", path="ip_configuration"),
        A("ipconf_alloc", "const", value="Dynamic", tf_key="private_ip_address_allocation", path="ip_configuration"),
        _tags()],
      [RG, P("subnet", "Subnet", "azurerm_subnet", "subnet_id", required=True, path="ip_configuration"),
       P("public_ip", "Public IP", "azurerm_public_ip", "public_ip_address_id", path="ip_configuration")], ("id", "private_ip_address")),
    T("azurerm_linux_virtual_machine", "Linux VM", "Compute", "azure/vm", [
        A("name", "str", "Name", required=True, default="{name}-vm"),
        A("size", "select", "Size", required=True, options=[s for _, ss in AZ_VM for s in ss], groups=AZ_VM, default="Standard_B1s"),
        A("admin_username", "str", "Admin user", required=True, default="azureuser"),
        A("ssh_public_key", "str", "SSH public key", required=True, virtual=True, placeholder="ssh-ed25519 AAAA…"),
        A("pw", "const", value=True, tf_key="disable_password_authentication"),
        A("osc", "const", value="ReadWrite", tf_key="caching", path="os_disk"),
        A("osst", "const", value="Standard_LRS", tf_key="storage_account_type", path="os_disk"),
        A("imgp", "const", value="Canonical", tf_key="publisher", path="source_image_reference"),
        A("imgo", "const", value="ubuntu-24_04-lts", tf_key="offer", path="source_image_reference"),
        A("imgs", "const", value="server", tf_key="sku", path="source_image_reference"),
        A("imgv", "const", value="latest", tf_key="version", path="source_image_reference"), _tags()],
      [RG, P("nics", "Network interfaces", "azurerm_network_interface", "network_interface_ids", required=True, multi=True)],
      ("id", "private_ip_address", "public_ip_address"), sub=["size"]),
    T("azurerm_storage_account", "Storage account", "Storage", "azure/storage", [
        A("name", "str", "Name", required=True, default="orca{rand}", help="3-24 lowercase letters and digits, globally unique."),
        A("account_tier", "select", "Tier", required=True, options=["Standard", "Premium"], default="Standard"),
        A("account_replication_type", "select", "Replication", required=True, options=["LRS", "GRS", "RAGRS", "ZRS", "GZRS"], default="LRS"),
        _tags()], [RG], ("id", "name"), sub=["account_tier", "account_replication_type"]),
]
AZURE_CATS = [{"id": "Foundation", "icon": "azure/cat_foundation"}, {"id": "Network", "icon": "azure/cat_network"},
              {"id": "Compute", "icon": "azure/cat_compute"}, {"id": "Storage", "icon": "azure/cat_storage"}]
AZURE = GenericProvider("azurerm", "Azure", "azure/logo", AZURE_TYPES, AZURE_CATS, AZ_LOCATIONS,
                        header("azurerm", "hashicorp/azurerm", "~> 4.0", lambda st: ["features {}"]),
                        defaults={"region": "eastus"})

# ------------------------------------------------------------------ GCP
GCP_REGIONS = ["us-central1", "us-east1", "us-east4", "us-west1", "us-west2", "europe-west1", "europe-west2", "europe-west3",
               "europe-west4", "europe-north1", "asia-east1", "asia-northeast1", "asia-south1", "asia-southeast1",
               "australia-southeast1", "southamerica-east1", "northamerica-northeast1", "africa-south1", "me-west1"]
GCP_MACHINES = [
    ("E2 (shared / cost-optimized)", ["e2-micro", "e2-small", "e2-medium", "e2-standard-2", "e2-standard-4", "e2-standard-8"]),
    ("N2 / N1 (general purpose)", ["n2-standard-2", "n2-standard-4", "n2-standard-8", "n1-standard-1", "n1-standard-2", "n1-standard-4"]),
    ("T2D (scale-out)", ["t2d-standard-1", "t2d-standard-2", "t2d-standard-4"]),
    ("Compute / memory", ["c2-standard-4", "c2-standard-8", "n2-highcpu-4", "n2-highmem-2", "n2-highmem-4"]),
    ("Accelerated", ["a2-highgpu-1g", "g2-standard-4"]),
]
GCP_TYPES = [
    T("google_compute_network", "VPC network", "Network", "gcp/vpc", [
        A("name", "str", "Name", required=True, default="{name}-vpc"),
        A("auto", "const", value=False, tf_key="auto_create_subnetworks")],
      outputs=("id", "name", "self_link"), container=True, size=[640, 420]),
    T("google_compute_subnetwork", "Subnetwork", "Network", "gcp/subnet", [
        A("name", "str", "Name", required=True, default="{name}"),
        A("ip_cidr_range", "cidr", "IP range", required=True, default="10.10.0.0/24")],
      [P("network", "VPC network", "google_compute_network", "network", required=True)],
      ("id", "name", "self_link"), sub=["ip_cidr_range"], container=True, size=[290, 190]),
    T("google_compute_firewall", "Firewall rule", "Network", "gcp/firewall", [
        A("name", "str", "Name", required=True, default="{name}-fw"),
        A("direction", "select", "Direction", options=["INGRESS", "EGRESS"], default="INGRESS"),
        A("source_ranges", "list", "Source ranges", default=["0.0.0.0/0"]),
        A("allow", "blocks", "Allow", default=[{"protocol": "tcp", "ports": ["22"]}], block_name="allow",
          row_default={"protocol": "tcp", "ports": ["80"]}, fields=["protocol", "ports"])],
      [P("network", "VPC network", "google_compute_network", "network", required=True)], ("id", "name")),
    T("google_service_account", "Service account", "Security", "gcp/sa", [
        A("account_id", "str", "Account id", required=True, default="{name}-sa", help="6-30 lowercase letters, digits, hyphens."),
        A("display_name", "str", "Display name")], outputs=("id", "email", "name"), sub=["account_id"]),
    T("google_compute_instance", "VM instance", "Compute", "gcp/vm", [
        A("name", "str", "Name", required=True, default="{name}-vm"),
        A("machine_type", "select", "Machine type", required=True, options=[m for _, ms in GCP_MACHINES for m in ms],
          groups=GCP_MACHINES, default="e2-micro"),
        A("zone", "str", "Zone", required=True, default="us-central1-a"),
        A("img", "const", value="debian-cloud/debian-12", tf_key="image", path="boot_disk.initialize_params"),
        A("public_ip", "flag", "External IP", default=False, path="network_interface", block_name="access_config"),
        A("labels", "map", "Labels", default={})],
      [P("subnet", "Subnetwork", "google_compute_subnetwork", "subnetwork", required=True, path="network_interface"),
       P("sa", "Service account", "google_service_account", kind="nested", output="email",
         nested={"block": "service_account", "attr": "email", "extra": {"scopes": ["cloud-platform"]}})],
      ("id", "instance_id"), sub=["machine_type"]),
    T("google_storage_bucket", "Cloud Storage bucket", "Storage", "gcp/bucket", [
        A("name", "str", "Name", required=True, default="orca-{name}-{rand}", help="Globally unique, lowercase."),
        A("location", "str", "Location", required=True, default="US"),
        A("force_destroy", "bool", "Force destroy", default=False),
        A("uniform_bucket_level_access", "bool", "Uniform access", default=True)],
      outputs=("id", "name", "url"), sub=["location"]),
    T("google_sql_database_instance", "Cloud SQL", "Database", "gcp/sql", [
        A("name", "str", "Name", required=True, default="{name}-db"),
        A("database_version", "select", "Version", required=True,
          options=["POSTGRES_16", "POSTGRES_15", "POSTGRES_14", "MYSQL_8_0", "MYSQL_8_4"], default="POSTGRES_16"),
        A("tier", "select", "Tier", required=True, path="settings", options=["db-f1-micro", "db-g1-small", "db-custom-1-3840",
          "db-custom-2-7680", "db-custom-4-15360"], default="db-f1-micro"),
        A("deletion_protection", "bool", "Deletion protection", default=False)],
      outputs=("id", "connection_name"), sub=["database_version", "tier"]),
]
GCP_CATS = [{"id": "Network", "icon": "gcp/cat_network"}, {"id": "Compute", "icon": "gcp/cat_compute"},
            {"id": "Storage", "icon": "gcp/cat_storage"}, {"id": "Database", "icon": "gcp/cat_database"},
            {"id": "Security", "icon": "gcp/cat_security"}]
GCP = GenericProvider("google", "Google Cloud", "gcp/logo", GCP_TYPES, GCP_CATS, GCP_REGIONS,
                      header("google", "hashicorp/google", "~> 6.0",
                             lambda st: [f"project = {quote(st.get('project') or 'my-project-id')}",
                                         f"region  = {quote(st.get('region') or 'us-central1')}"]),
                      settings_fields=[{"key": "project", "label": "Project id", "placeholder": "my-project-id"}],
                      defaults={"region": "us-central1", "project": "my-project-id"})

# ------------------------------------------------------------------ Docker
DOCKER_TYPES = [
    T("docker_network", "Network", "Network", "docker/network", [
        A("name", "str", "Name", required=True, default="{name}-net"),
        A("driver", "select", "Driver", options=["bridge", "overlay", "macvlan", "host"], default="bridge")],
      outputs=("id", "name"), container=True, size=[640, 400]),
    T("docker_volume", "Volume", "Storage", "docker/volume", [A("name", "str", "Name", required=True, default="{name}-data")],
      outputs=("id", "name")),
    T("docker_image", "Image", "Images", "docker/image", [
        A("name", "str", "Image", required=True, default="nginx:latest", placeholder="repo/name:tag"),
        A("keep_locally", "bool", "Keep after destroy", default=True)], outputs=("id", "image_id"), sub=["name"]),
    T("docker_container", "Container", "Containers", "docker/container", [
        A("name", "str", "Name", required=True, default="{name}"),
        A("restart", "select", "Restart policy", options=["no", "on-failure", "always", "unless-stopped"], default="unless-stopped"),
        A("ports", "blocks", "Published ports", default=[], block_name="ports", fields=["internal", "external", "protocol"],
          row_default={"internal": 80, "external": 8080, "protocol": "tcp"}),
        A("env", "list", "Environment (KEY=value)", default=[]),
        A("command", "list", "Command", default=[])],
      [P("image", "Image", "docker_image", "image", required=True, output="image_id"),
       P("networks", "Networks", "docker_network", kind="nested", multi=True, output="name",
         nested={"block": "networks_advanced", "attr": "name", "extra": {}}),
       P("volumes", "Volumes", "docker_volume", kind="nested", multi=True, output="name",
         nested={"block": "volumes", "attr": "volume_name", "extra": {"container_path": "/data"}})],
      ("id", "name")),
]
DOCKER_CATS = [{"id": "Containers", "icon": "docker/cat_containers"}, {"id": "Images", "icon": "docker/cat_images"},
               {"id": "Network", "icon": "docker/cat_network"}, {"id": "Storage", "icon": "docker/cat_storage"}]
DOCKER = GenericProvider("docker", "Docker", "docker/logo", DOCKER_TYPES, DOCKER_CATS, [],
                         header("docker", "kreuzwerker/docker", "~> 3.0", lambda st: []))

# ------------------------------------------------------------------ Kubernetes
NS = "kubernetes_namespace_v1"
NS_PORT = P("namespace", "Namespace", NS, "namespace", path="metadata", output="metadata[0].name")
K8S_TYPES = [
    T(NS, "Namespace", "Cluster", "k8s/namespace", [
        A("name", "str", "Name", required=True, default="{name}", path="metadata"),
        A("labels", "map", "Labels", default={}, path="metadata")],
      outputs=("id", "metadata[0].name"), container=True, size=[660, 430]),
    T("kubernetes_deployment_v1", "Deployment", "Workloads", "k8s/deployment", [
        A("name", "str", "Name", required=True, default="{name}", path="metadata"),
        A("app", "str", "App label", virtual=True, required=True, default="{name}"),
        A("image", "str", "Image", virtual=True, required=True, default="nginx:1.27", placeholder="repo/name:tag"),
        A("replicas", "int", "Replicas", virtual=True, default=2, min=0, max=1000),
        A("container_port", "int", "Container port", virtual=True, default=80, min=1, max=65535)],
      [NS_PORT], ("id", "metadata[0].name"), sub=["image", "replicas"]),
    T("kubernetes_service_v1", "Service", "Workloads", "k8s/service", [
        A("name", "str", "Name", required=True, default="{name}", path="metadata"),
        A("app", "str", "Selects app label", virtual=True, required=True, default="{name}"),
        A("type", "select", "Type", virtual=True, options=["ClusterIP", "NodePort", "LoadBalancer"], default="ClusterIP"),
        A("port", "int", "Port", virtual=True, default=80, min=1, max=65535),
        A("target_port", "int", "Target port", virtual=True, default=80, min=1, max=65535)],
      [NS_PORT], ("id", "metadata[0].name"), sub=["type", "port"]),
    T("kubernetes_config_map_v1", "ConfigMap", "Config", "k8s/configmap", [
        A("name", "str", "Name", required=True, default="{name}", path="metadata"),
        A("data", "map", "Data", default={})], [NS_PORT], ("id", "metadata[0].name")),
]
K8S_CATS = [{"id": "Cluster", "icon": "k8s/cat_cluster"}, {"id": "Workloads", "icon": "k8s/cat_workloads"},
            {"id": "Config", "icon": "k8s/cat_config"}]
K8S = GenericProvider("kubernetes", "Kubernetes", "k8s/logo", K8S_TYPES, K8S_CATS, [],
                      header("kubernetes", "hashicorp/kubernetes", "~> 2.35",
                             lambda st: ['config_path = "~/.kube/config"']))
