#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ورودی فقط: www.vpngate.net.csv
# خروجی فقط: vpn_selected.csv با 10 ستون درخواستی
# شرط اجرا: VPN قطع، اینترنت ایران وصل باشد

import csv
import io
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

INPUT = Path("www.vpngate.net.csv")
OUTPUT = Path("vpn_selected.csv")
MAX_WORKERS = 20
TIMEOUT = 6.0

def safe_str(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return ",".join([safe_str(x) for x in v])
    return str(v).strip()

def to_int(s, default=0):
    try:
        s = safe_str(s).replace(",", "")
        if s == "" or s == "-" or s.lower() == "none":
            return default
        return int(float(s))
    except:
        return default

def speed_to_mbps(raw):
    try:
        return round(float(safe_str(raw).replace(",", "")) / 1000000.0, 2)
    except:
        return 0.0

def uptime_to_days(raw):
    try:
        v = float(safe_str(raw).replace(",", ""))
        if v <= 0:
            return 0.0
        days = v / 86400000.0
        if days > 1000:
            days = v / 864000000.0
        return round(days, 1)
    except:
        return 0.0

def load_csv_rows():
    if not INPUT.exists():
        print(f"فایل ورودی پیدا نشد: {INPUT}")
        return None, None
    text = INPUT.read_text(encoding="utf-8-sig", errors="ignore")
    lines = text.splitlines()
    cleaned = []
    for ln in lines:
        s = ln.strip()
        if s == "":
            continue
        if s == "*":
            continue
        if s.startswith("*") and ("," not in s and "\t" not in s):
            continue
        if s.startswith("#") and "hostname" not in s.lower():
            continue
        cleaned.append(ln)
    hdr_idx = -1
    for i, ln in enumerate(cleaned):
        if "hostname" in ln.lower():
            hdr_idx = i
            break
    if hdr_idx < 0:
        print("هدر HostName در فایل پیدا نشد.")
        return None, None
    header_line = cleaned[hdr_idx]
    delim = "\t" if header_line.count("\t") > header_line.count(",") else ","
    header_fields = next(csv.reader([header_line], delimiter=delim))
    fieldnames = [safe_str(h).lstrip("#").strip() for h in header_fields]
    data_text = "\n".join(cleaned[hdr_idx + 1:])
    reader = csv.DictReader(io.StringIO(data_text), fieldnames=fieldnames,
                            delimiter=delim, restkey="_extra", restval="")
    rows = list(reader)
    return rows, delim

def tls_connect(tcp_host, sni_host, port, timeout):
    sock = socket.create_connection((tcp_host, port), timeout=timeout)
    try:
        sock.settimeout(timeout)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ssock = ctx.wrap_socket(sock, server_hostname=sni_host)
        try:
            ssock.settimeout(3.0)
            probe = (
                f"SSTP_DUPLEX_POST /sra_{{61B5D32B-2C3A-4D1A-9D4E-123456789012}}/ HTTP/1.1\r\n"
                f"Host: {sni_host}\r\n"
                f"Content-Length: 18446744073709551615\r\n"
                f"\r\n"
            ).encode()
            ssock.sendall(probe)
            try:
                ssock.recv(4096)
            except socket.timeout:
                pass
        except Exception:
            pass
        try:
            ssock.close()
        except:
            pass
        return True
    except Exception:
        try:
            sock.close()
        except:
            pass
        raise

def test_single(row):
    get = {}
    for k, v in row.items():
        if k == "_extra":
            continue
        get[safe_str(k).lower()] = safe_str(v)

    hostname_raw = get.get("hostname", "")
    ip = get.get("ip", "")
    if not hostname_raw or not ip:
        return None

    port = 443
    h = hostname_raw.strip().lower()
    if ":" in h:
        try:
            hp, pp = h.rsplit(":", 1)
            port = int(pp)
            h = hp.strip()
        except:
            port = 443
    if h.endswith(".opengw.net"):
        sstp_host = h
    else:
        sstp_host = f"{h}.opengw.net"
    full_addr = sstp_host if port == 443 else f"{sstp_host}:{port}"

    score = to_int(get.get("score"), 0)
    if score <= 0:
        return None
    try:
        ping_val = int(float(get.get("ping", "")))
    except:
        ping_val = None
    ping_capped = 120 if ping_val is None else max(1, min(200, ping_val))
    speed_mbps = speed_to_mbps(get.get("speed", "0"))
    sessions = to_int(get.get("numvpnsessions"), 999)
    uptime_days = uptime_to_days(get.get("uptime", "0"))
    total_users = to_int(get.get("totalusers"), 0)
    country_long = get.get("countrylong", "")

    import math
    speed_raw = math.log10(1 + max(speed_mbps, 0))
    stab_val = score / ((1 + sessions) * (1 + ping_capped))
    stab_raw = math.log10(1 + max(stab_val, 0))
    long_raw = math.log10(1 + max(uptime_days, 0))

    t0 = time.time()
    try:
        tls_connect(sstp_host, sstp_host, port, TIMEOUT)
    except Exception:
        try:
            tls_connect(ip, sstp_host, port, TIMEOUT)
        except Exception:
            return None

    return {
        "Full_Address": full_addr,
        "IP": ip,
        "CountryLong": country_long,
        "Speed_Mbps": speed_mbps,
        "Ping_ms": ping_val if ping_val is not None else "",
        "_ping_capped": ping_capped,
        "NumSessions": sessions,
        "Uptime_Days": uptime_days,
        "Score": score,
        "_speed_raw": speed_raw,
        "_stab_raw": stab_raw,
        "_long_raw": long_raw,
    }

def main():
    rows, delim = load_csv_rows()
    if not rows:
        print("ردیفی خوانده نشد.")
        return
    print(f"خوانده شد: {len(rows)} ردیف")
    print("تست روی اینترنت فعلی شروع شد. VPN باید قطع باشد...")
    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = [ex.submit(test_single, r) for r in rows]
        done = 0
        for fut in as_completed(futs):
            done += 1
            try:
                res = fut.result()
            except Exception:
                res = None
            if res:
                results.append(res)
                print(f"[OK {done}/{len(rows)}] {res['Full_Address']}")
            else:
                if done % 20 == 0 or done == len(rows):
                    print(f"... {done}/{len(rows)} تست شد، سالم تاکنون: {len(results)}")

    if not results:
        print("هیچ سرور سالمی پیدا نشد.")
        return

    def norm(vals):
        mn, mx = min(vals), max(vals)
        if mx <= mn:
            return [1.0] * len(vals)
        return [(v - mn) / (mx - mn) for v in vals]

    s_n = norm([r["_speed_raw"] for r in results])
    t_n = norm([r["_stab_raw"] for r in results])
    l_n = norm([r["_long_raw"] for r in results])

    for i, r in enumerate(results):
        priority = 40.0 * t_n[i] + 30.0 * s_n[i] + 30.0 * l_n[i]
        r["Priority_Score"] = round(priority, 2)
        s = r["NumSessions"]
        u = r["Uptime_Days"]
        if s <= 70 and u >= 30:
            note = "پایدار و کم بار - اولویت اول"
        elif s <= 120 and u >= 30:
            note = "پایدار - اولویت دوم"
        elif u < 1:
            note = "تازه ری استارت شده - ریسک قطع"
        elif s > 180:
            note = "پرترافیک - احتمال قطع"
        else:
            note = "متوسط - اگر بالایی ها وصل نشد"
        r["Note"] = note

    results.sort(key=lambda x: (x["Priority_Score"], x["Score"]), reverse=True)

    fieldnames = ["Rank", "Full_Address", "IP", "CountryLong", "Speed_Mbps",
                  "Ping_ms", "NumSessions", "Uptime_Days", "Priority_Score", "Note"]

    with open(OUTPUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for idx, r in enumerate(results, start=1):
            r["Rank"] = idx
            w.writerow({k: r.get(k, "") for k in fieldnames})

    print(f"\nتمام شد. {len(results)} سرور سالم در {OUTPUT} ذخیره شد.")

if __name__ == "__main__":
    main()