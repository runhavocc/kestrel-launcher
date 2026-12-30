"""TCP latency testing and program-scoped Windows Firewall blocking."""
import base64
import ipaddress
import socket
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

# Nearby public cloud endpoints: a stand-in for game servers, not the servers themselves.
REGIONS = {
    "NA-East": ("us-east", "dynamodb.us-east-1.amazonaws.com"),
    "NA-Central": ("us-central", "dynamodb.us-east-2.amazonaws.com"),
    "NA-West": ("us-west", "dynamodb.us-west-2.amazonaws.com"),
    "EU-West": ("eu-west", "dynamodb.eu-west-1.amazonaws.com"),
    "Asia": ("asia", "dynamodb.ap-northeast-1.amazonaws.com"),
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ping(host, tries=4):
    """Median TCP connect time to port 443 in ms, or None."""
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        return None
    times = []
    for _ in range(tries):
        start = time.perf_counter()
        try:
            with socket.create_connection((ip, 443), timeout=2):
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
    return round(statistics.median(times)) if times else None


def ping_all():
    with ThreadPoolExecutor(len(REGIONS)) as pool:
        return dict(zip(REGIONS, pool.map(ping, [host for _, host in REGIONS.values()])))


def _elevated(script):
    """Run PowerShell with a UAC prompt and wait. Raises if declined or failed."""
    inner = base64.b64encode(("$ErrorActionPreference='Stop';" + script).encode("utf-16-le")).decode()
    outer = ("$ErrorActionPreference='Stop';$p=Start-Process powershell -Verb RunAs -WindowStyle Hidden "
             f"-Wait -PassThru -ArgumentList '-NoProfile','-EncodedCommand','{inner}';exit $p.ExitCode")
    result = subprocess.run(["powershell", "-NoProfile", "-Command", outer],
                            capture_output=True, creationflags=NO_WINDOW)
    if result.returncode:
        raise RuntimeError("Firewall change was cancelled or failed.")


def block(exe, ranges):
    """Block outbound traffic from one game exe to the given IPs/CIDRs."""
    nets = [str(ipaddress.ip_network(p.strip(), strict=False)) for p in ranges.split(",") if p.strip()]
    if not nets:
        raise ValueError("Enter at least one IP address or CIDR range.")
    program = exe.replace("/", "\\").replace("'", "''")
    addresses = ",".join(f"'{n}'" for n in nets)
    _elevated("New-NetFirewallRule -DisplayName 'GameLauncher block' -Direction Outbound -Action Block "
              f"-Program '{program}' -RemoteAddress {addresses}")


def reset_rules():
    """Remove every rule this launcher created."""
    _elevated("Get-NetFirewallRule -DisplayName 'GameLauncher block' -ErrorAction SilentlyContinue "
              "| Remove-NetFirewallRule")
