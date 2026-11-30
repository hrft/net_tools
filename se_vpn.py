#!/usr/bin/env python3
import socket
import subprocess
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import urllib.request
import base64

OUTPUT = Path("vpn_softether_good.csv")
MAX_WORKERS = 20

def fetch_vpngate():
    print("[*] دریافت لیست VPN Gate ...")
    url = "https://www.vpngate.net/api/iphone/"
    with urllib.request.urlopen(url, timeout=15) as r:
        lines = r.read().decode('utf-8').splitlines()
    # خط اول * و خط دوم هدر است
    header = lines[1].lstrip('#').split(',')
    rows = []
    for line in lines[2:]:
        if line.startswith('*'): break
        parts = line.split(',')
        if len(parts) < 15: continue
        d = dict(zip(header, parts))
        rows.append(d)
    print(f"[*] {len(rows)} سرور دریافت شد")
    return rows

def ping_ok(ip, timeout=2):
    try:
        r = subprocess.run(["ping","-c","1","-W",str(timeout),ip],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except: return False

def tcp_ok(ip, port=443, timeout=3):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except: return False

def test_single(row):
    ip = row.get("IP","").strip()
    if not ip: return None
    try: speed = round(int(row.get("Speed","0"))/1000000, 2)
    except: speed = 0
    country = row.get("CountryLong","")
    host = row.get("HostName","")
    # 1. باید از ایران پینگ داشته باشد
    if not ping_ok(ip):
        return None
    # 2. پورت SoftEther SSL-VPN باید باز باشد
    if not tcp_ok(ip, 443):
        return None
    return {"Hostname": host, "IP": ip, "SpeedMb": speed, "Country": country, "Hub": "VPNGATE"}

def vpncmd_run(*args):
    cmd = ["./bin/vpncmd/vpncmd", "localhost", "/CLIENT", f"/CMD"] + [" ".join(args)]
    # vpncmd حالت batch: هر دستور جداگانه
    full = ["./bin/vpncmd/vpncmd", "localhost", "/CLIENT", "/CMD", " ".join(args)]
    return subprocess.run(full, capture_output=True, text=True)

def connect_softether(ip):
    print(f"\n[!] اتصال SoftEther SSL-VPN به {ip} ...")
    base = Path.home() / "Documents/GitHub/SoftEtherVPN_Stable"
    vpncmd = str(base / "bin/vpncmd/vpncmd")
    vpnclient = str(base / "bin/vpnclient/vpnclient")
    subprocess.run(["sudo", vpnclient, "start"])
    def run(cmd_str):
        return subprocess.run([vpncmd, "localhost", "/CLIENT", "/CMD"] + [cmd_str])
    run("AccountDisconnect myvpn")
    run("AccountDelete myvpn")
    run(f"AccountCreate myvpn /SERVER:{ip}:443 /HUB:VPNGATE /USERNAME:vpn /NICNAME:vpn")
    run("AccountPasswordSet myvpn /PASSWORD:vpn /TYPE:standard")
    run("AccountConnect myvpn")
    r = subprocess.run([vpncmd, "localhost", "/CLIENT", "/CMD", "AccountStatusGet myvpn"],
        capture_output=True, text=True)
    print(r.stdout)
    if "Connection Completed" in r.stdout:
        print("[+] وصل شد! حالا IP بگیر:")
        print("    sudo dhclient vpn_vpn")
    else:
        print("[-] Retrying - سرور بعدی را امتحان کن")

def main():
    rows = fetch_vpngate()
    # حذف تکراری بر اساس IP
    uniq = {r["IP"]: r for r in rows}.values()
    print(f"[*] تست ping + TCP 443 روی {len(uniq)} سرور ...")
    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = {ex.submit(test_single, r): r for r in uniq}
        for f in as_completed(futs):
            res = f.result()
            if res:
                results.append(res)
                print(f"[OK] {res['IP']} ({res['Country']}) {res['SpeedMb']} Mbps - ping OK")
    results.sort(key=lambda x: x["SpeedMb"], reverse=True)
    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["Hostname","IP","SpeedMb","Country","Hub"])
        w.writeheader(); w.writerows(results)
    print(f"\n[*] {len(results)} سرور سالم با پینگ از ایران در {OUTPUT}")
    if results:
        for s in results[:10]:
            print(f"  {s['IP']} | {s['Country']} | {s['SpeedMb']} Mbps")
        connect_softether(results[0]["IP"])

if __name__ == "__main__":
    main()
