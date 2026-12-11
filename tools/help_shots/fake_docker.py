import json, re, time, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
NOW=int(time.time())
def cid(n): return (n*7919).to_bytes(6,'big').hex()*6
def ct(i,name,image,state,status,ports=(),stack=None,svc=None,nets=("bridge",),mounts=()):
    labels={}
    if stack: labels={"com.docker.compose.project":stack,"com.docker.compose.service":svc or name}
    return {"Id":cid(i)[:64],"Names":["/"+name],"Image":image,"ImageID":"sha256:"+cid(100+i)[:64],"Command":"docker-entrypoint.sh","Created":NOW-86400*(i+1),
      "Ports":[{"IP":"0.0.0.0","PrivatePort":p[0],"PublicPort":p[1],"Type":"tcp"} for p in ports],"Labels":labels,"State":state,"Status":status,
      "HostConfig":{"NetworkMode":"bridge"},"NetworkSettings":{"Networks":{n:{"NetworkID":cid(200+k)[:64]} for k,n in enumerate(nets)}},
      "Mounts":[{"Type":"volume","Name":m[0],"Destination":m[1]} for m in mounts]}
CTS=[
 ct(1,"shop-web-1","nginx:1.27","running","Up 3 hours",[(80,8080)],"shop","web",("shop_default",)),
 ct(2,"shop-api-1","shop/api:2.4","running","Up 3 hours",[(3000,3000)],"shop","api",("shop_default",)),
 ct(3,"shop-db-1","postgres:16","running","Up 3 hours",[(5432,5432)],"shop","db",("shop_default",),[("shop_pgdata","/var/lib/postgresql/data")]),
 ct(4,"redis-cache","redis:7-alpine","running","Up 2 days",[(6379,6379)]),
 ct(5,"old-worker","python:3.12-slim","exited","Exited (0) 5 days ago"),
]
def img(i,tags,size,used):
    return {"Id":"sha256:"+cid(100+i)[:64],"RepoTags":tags,"RepoDigests":[],"Created":NOW-86400*10*i,"Size":size,"SharedSize":0,"VirtualSize":size,"Labels":{},"Containers":used}
IMGS=[img(1,["nginx:1.27"],192000000,1),img(2,["shop/api:2.4"],420000000,1),img(3,["postgres:16"],431000000,1),img(4,["redis:7-alpine"],41000000,1),img(5,["python:3.12-slim"],131000000,1),img(6,["<none>:<none>"],88000000,0)]
VOLS=[{"Name":"shop_pgdata","Driver":"local","Mountpoint":"/var/lib/docker/volumes/shop_pgdata/_data","CreatedAt":"2026-12-05T10:00:00Z","Labels":{"com.docker.compose.project":"shop"},"Scope":"local","Options":None,"UsageData":{"Size":240000000,"RefCount":1}},
      {"Name":"scratch","Driver":"local","Mountpoint":"/var/lib/docker/volumes/scratch/_data","CreatedAt":"2026-12-01T10:00:00Z","Labels":{},"Scope":"local","Options":None,"UsageData":{"Size":4096,"RefCount":0}}]
NETS=[{"Name":"bridge","Id":cid(200)[:64],"Created":"2026-11-01T10:00:00Z","Scope":"local","Driver":"bridge","EnableIPv6":False,"IPAM":{"Driver":"default","Config":[{"Subnet":"172.17.0.0/16","Gateway":"172.17.0.1"}]},"Internal":False,"Attachable":False,"Containers":{cid(4)[:64]:{"Name":"redis-cache"}},"Options":{},"Labels":{}},
      {"Name":"shop_default","Id":cid(201)[:64],"Created":"2026-12-05T10:00:00Z","Scope":"local","Driver":"bridge","EnableIPv6":False,"IPAM":{"Driver":"default","Config":[{"Subnet":"172.20.0.0/16","Gateway":"172.20.0.1"}]},"Internal":False,"Attachable":False,"Containers":{cid(1)[:64]:{"Name":"shop-web-1"},cid(2)[:64]:{"Name":"shop-api-1"},cid(3)[:64]:{"Name":"shop-db-1"}},"Options":{},"Labels":{"com.docker.compose.project":"shop"}}]
def inspect(c):
    return {"Id":c["Id"],"Created":"2026-12-08T09:00:00Z","Path":"docker-entrypoint.sh","Args":[],"Name":"/"+c["Names"][0].lstrip("/"),"Image":c["ImageID"],
      "State":{"Status":c["State"],"Running":c["State"]=="running","Paused":False,"Restarting":False,"ExitCode":0,"StartedAt":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(NOW-10800)),"FinishedAt":"0001-01-01T00:00:00Z","Health":{"Status":"healthy"} if c["State"]=="running" else None},
      "Config":{"Image":c["Image"],"Env":["POSTGRES_USER=shop","TZ=UTC"],"Cmd":None,"Entrypoint":["docker-entrypoint.sh"],"Labels":c["Labels"],"ExposedPorts":{f"{p['PrivatePort']}/tcp":{} for p in c["Ports"]}},
      "HostConfig":{"NetworkMode":"bridge","RestartPolicy":{"Name":"unless-stopped","MaximumRetryCount":0},"Binds":None,"PortBindings":{f"{p['PrivatePort']}/tcp":[{"HostIp":"0.0.0.0","HostPort":str(p['PublicPort'])}] for p in c["Ports"]},"Memory":0,"NanoCpus":0},
      "Mounts":c["Mounts"],"NetworkSettings":{"Ports":{f"{p['PrivatePort']}/tcp":[{"HostIp":"0.0.0.0","HostPort":str(p['PublicPort'])}] for p in c["Ports"]},"Networks":{n:{"IPAddress":"172.20.0.%d"%(2+k),"Gateway":"172.20.0.1","MacAddress":"02:42:ac:14:00:0%d"%(2+k),"Aliases":[c["Names"][0].lstrip("/")]} for k,n in enumerate(c["NetworkSettings"]["Networks"])}}}
def stats(c):
    return {"read":time.strftime("%Y-%m-%dT%H:%M:%S.000000000Z",time.gmtime()),"preread":"0001-01-01T00:00:00Z","num_procs":0,
      "cpu_stats":{"cpu_usage":{"total_usage":2000000000,"usage_in_kernelmode":0,"usage_in_usermode":0},"system_cpu_usage":50000000000,"online_cpus":4},
      "precpu_stats":{"cpu_usage":{"total_usage":1900000000},"system_cpu_usage":49000000000,"online_cpus":4},
      "memory_stats":{"usage":180000000,"limit":8000000000,"stats":{"cache":10000000}},"networks":{"eth0":{"rx_bytes":1200000,"tx_bytes":800000}},"blkio_stats":{"io_service_bytes_recursive":[]},"pids_stats":{"current":7}}
class H(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*a): pass
    def send(self,obj,code=200):
        b=json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(b))); self.send_header("Api-Version","1.45"); self.end_headers(); self.wfile.write(b)
    def do_HEAD(self): self.send_response(200); self.send_header("Api-Version","1.45"); self.send_header("Content-Length","0"); self.end_headers()
    def do_POST(self):
        n=int(self.headers.get("Content-Length") or 0); self.rfile.read(n); self.send({})
    def do_GET(self):
        p=re.sub(r"^/v1\.\d+","",self.path.split("?")[0])
        if p=="/_ping": b=b"OK"; self.send_response(200); self.send_header("Content-Length","2"); self.send_header("Api-Version","1.45"); self.end_headers(); self.wfile.write(b); return
        if p=="/version": return self.send({"Version":"27.3.1","ApiVersion":"1.47","MinAPIVersion":"1.24","GoVersion":"go1.22.7","GitCommit":"ce12230","Os":"linux","Arch":"amd64","KernelVersion":"6.8.0"})
        if p=="/info": return self.send({"Name":"workstation","OperatingSystem":"Ubuntu 24.04.5 LTS","OSType":"linux","Architecture":"x86_64","KernelVersion":"6.8.0-48-generic","NCPU":4,"MemTotal":8000000000,"Driver":"overlay2","DockerRootDir":"/var/lib/docker","CgroupDriver":"systemd","CgroupVersion":"2","Containers":5,"ContainersRunning":4,"ContainersPaused":0,"ContainersStopped":1,"Images":6,"Swarm":{"LocalNodeState":"inactive"},"Warnings":[]})
        if p=="/containers/json": return self.send(CTS)
        m=re.match(r"/containers/([^/]+)/(json|stats)$",p)
        if m:
            c=next((x for x in CTS if x["Id"].startswith(m.group(1)) or x["Names"][0].lstrip("/")==m.group(1)),None)
            if not c: return self.send({"message":"No such container"},404)
            return self.send(inspect(c) if m.group(2)=="json" else stats(c))
        if p=="/images/json": return self.send(IMGS)
        if p=="/volumes": return self.send({"Volumes":VOLS,"Warnings":None})
        if p=="/networks": return self.send(NETS)
        if p=="/system/df": return self.send({"LayersSize":1200000000,"Images":IMGS,"Containers":[dict(c,SizeRw=1000000) for c in CTS],"Volumes":VOLS,"BuildCache":[]})
        if p=="/events": self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Transfer-Encoding","chunked"); self.end_headers(); time.sleep(600); return
        self.send({"message":"not found "+p},404)
if __name__=="__main__":
    ThreadingHTTPServer(("127.0.0.1",2375),H).serve_forever()
