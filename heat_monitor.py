#!/usr/bin/env python3
"""
MacBook Heat Alarm Monitor
Continuously monitors Apple Silicon / macOS temperatures and thermal pressure.
Sounds a real alarm and shows the top CPU-heavy apps when the laptop overheats,
then alerts you once it cools back down.
"""

import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SENSOR_SRC = os.path.join(BASE_DIR, "mac_temp_sensor.m")
SENSOR_BIN = os.path.join(BASE_DIR, "mac_temp_sensor")
DEFAULT_ALARM_SOUND = os.path.join(BASE_DIR, "sounds", "heat_alarm.wav")
DEFAULT_COOL_SOUND = os.path.join(BASE_DIR, "sounds", "cooled_down.wav")

# ANSI colors for terminal readability
RED = "\033[91m"
YELLOW = "\033[93m"
GREEN = "\033[92m"
CYAN = "\033[96m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"

THERMAL_LABELS = {0: "Nominal", 1: "Fair", 2: "Serious", 3: "Critical"}

running = True


def handle_exit(signum, frame):
    global running
    running = False
    print(f"\n{CYAN}Stopping Mac Heat Alarm Monitor. Stay cool!{RESET}")


def ensure_sensor_binary() -> bool:
    if os.path.exists(SENSOR_BIN) and os.access(SENSOR_BIN, os.X_OK):
        return True
    if not os.path.exists(SENSOR_SRC):
        return False
    print(f"{CYAN}Compiling native temperature sensor helper...{RESET}")
    res = subprocess.run(
        ["clang", "-fobjc-arc", "-framework", "Foundation", "-framework", "IOKit", SENSOR_SRC, "-o", SENSOR_BIN],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        print(f"{YELLOW}Warning: could not compile sensor helper: {res.stderr.strip()}{RESET}")
        return False
    return True


def read_sensors() -> dict:
    if ensure_sensor_binary():
        try:
            out = subprocess.check_output([SENSOR_BIN], text=True, timeout=5)
            return json.loads(out)
        except Exception:
            pass
    return {
        "thermal_state": 0,
        "thermal_state_name": "Unknown",
        "cpu_max_c": None,
        "cpu_avg_c": None,
        "gpu_max_c": None,
        "skin_max_c": None,
        "battery_c": None,
        "sensor_count": 0,
        "sensors": {},
    }


def get_top_apps(limit: int = 5) -> list[tuple[str, float, float, int]]:
    """Returns list of (app_name, cpu_pct, mem_pct, pid) sorted by CPU usage."""
    try:
        out = subprocess.check_output(
            ["ps", "-Ao", "pid,pcpu,pmem,comm", "-r"],
            text=True,
            timeout=5,
        )
        apps = []
        for line in out.splitlines()[1:]:
            parts = line.strip().split(None, 3)
            if len(parts) < 4:
                continue
            pid = int(parts[0])
            cpu = float(parts[1])
            mem = float(parts[2])
            comm = os.path.basename(parts[3])
            if comm in ("ps", "mac_temp_sensor", "Python", "python3") and cpu < 5.0:
                continue
            apps.append((comm, cpu, mem, pid))
            if len(apps) >= limit:
                break
        return apps
    except Exception:
        return []


def play_sound(sound_path: str, volume: float = 1.0, blocking: bool = False) -> None:
    if not os.path.exists(sound_path):
        # Fallback to built-in macOS alarm-like sound
        sound_path = "/System/Library/Sounds/Sosumi.aiff"
    cmd = ["afplay", "-v", str(volume), sound_path]
    try:
        if blocking:
            subprocess.run(cmd, check=False)
        else:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        print(f"{YELLOW}Audio playback error: {exc}{RESET}")


def send_notification(title: str, message: str) -> None:
    safe_title = title.replace('"', '\\"')
    safe_msg = message.replace('"', '\\"')
    script = f'display notification "{safe_msg}" with title "{safe_title}"'
    try:
        subprocess.run(["osascript", "-e", script], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def is_overheated(data: dict, cpu_thresh: float, skin_thresh: float) -> tuple[bool, list[str]]:
    reasons = []
    cpu_max = data.get("cpu_max_c")
    skin_max = data.get("skin_max_c")
    tstate = data.get("thermal_state", 0)

    if cpu_max is not None and cpu_max >= cpu_thresh:
        reasons.append(f"CPU {cpu_max:.1f}°C >= {cpu_thresh:.0f}°C")
    if skin_max is not None and skin_max >= skin_thresh:
        reasons.append(f"Keyboard/Chassis {skin_max:.1f}°C >= {skin_thresh:.0f}°C")
    if tstate >= 2:
        reasons.append(f"macOS Thermal Pressure: {THERMAL_LABELS.get(tstate, tstate)}")
    return (len(reasons) > 0, reasons)


def is_cooled_down(data: dict, cpu_thresh: float, skin_thresh: float, hysteresis: float = 8.0) -> bool:
    cpu_max = data.get("cpu_max_c")
    skin_max = data.get("skin_max_c")
    tstate = data.get("thermal_state", 0)

    cpu_ok = cpu_max is None or cpu_max <= (cpu_thresh - hysteresis)
    skin_ok = skin_max is None or skin_max <= (skin_thresh - 5.0)
    state_ok = tstate <= 1
    return cpu_ok and skin_ok and state_ok


def format_temp(val) -> str:
    return f"{val:.1f}°C" if val is not None else "N/A"


def print_status(data: dict, heated: bool, reasons: list[str], top_apps: list) -> None:
    now = datetime.datetime.now().strftime("%H:%M:%S")
    cpu = format_temp(data.get("cpu_max_c"))
    skin = format_temp(data.get("skin_max_c"))
    batt = format_temp(data.get("battery_c"))
    tname = data.get("thermal_state_name", "Unknown")

    if heated:
        badge = f"{RED}{BOLD}[HEATED - ALARM ACTIVE]{RESET}"
    elif data.get("thermal_state", 0) == 1 or (data.get("cpu_max_c") or 0) >= 65:
        badge = f"{YELLOW}[WARM]{RESET}"
    else:
        badge = f"{GREEN}[COOL / NORMAL]{RESET}"

    print(
        f"{DIM}{now}{RESET} {badge}  "
        f"CPU: {BOLD}{cpu}{RESET} | "
        f"Keyboard/Chassis: {skin} | "
        f"Battery: {batt} | "
        f"macOS Thermal: {tname}"
    )

    if heated:
        if reasons:
            print(f"  {RED}Trigger:{RESET} {', '.join(reasons)}")
        if top_apps:
            print(f"  {YELLOW}Top CPU apps (close heavy ones to cool down):{RESET}")
            for name, c, m, pid in top_apps:
                print(f"    - {name:<28} CPU: {c:5.1f}%  RAM: {m:4.1f}%  (PID {pid})")


def main():
    parser = argparse.ArgumentParser(description="MacBook Heat Alarm Monitor")
    parser.add_argument("--threshold", type=float, default=75.0, help="CPU alarm threshold in °C (default: 75)")
    parser.add_argument("--skin-threshold", type=float, default=54.0, help="Keyboard/chassis alarm threshold in °C (default: 54)")
    parser.add_argument("--interval", type=int, default=5, help="Check interval in seconds (default: 5)")
    parser.add_argument("--sustain", type=int, default=3, help="Consecutive hot checks required before alarming (default: 3)")
    parser.add_argument("--repeat", type=int, default=15, help="Repeat alarm every N seconds while heated (default: 15)")
    parser.add_argument("--volume", type=float, default=1.0, help="Alarm playback volume 0.1-2.0 (default: 1.0)")
    parser.add_argument("--sound", type=str, default=DEFAULT_ALARM_SOUND, help="Custom alarm audio file (.wav/.mp3/.aiff)")
    parser.add_argument("--no-notify", action="store_true", help="Disable macOS banner notifications")
    parser.add_argument("--quiet-cool", action="store_true", help="Disable chime when laptop cools back down")
    parser.add_argument("--test-alarm", action="store_true", help="Play the alarm sound & notification once to test")
    parser.add_argument("--once", action="store_true", help="Print one live temperature check and exit")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, handle_exit)
    signal.signal(signal.SIGTERM, handle_exit)

    if args.test_alarm:
        print(f"{RED}{BOLD}Testing Mac Heat Alarm...{RESET}")
        if not args.no_notify:
            send_notification(
                "MacBook Heat Alarm (Test)",
                "Your heat alarm is working! Close heavy apps when this triggers.",
            )
        play_sound(args.sound, volume=args.volume, blocking=True)
        print(f"{GREEN}Alarm test complete.{RESET}")
        return

    if args.once:
        data = read_sensors()
        heated, reasons = is_overheated(data, args.threshold, args.skin_threshold)
        top_apps = get_top_apps(5)
        print_status(data, heated, reasons, top_apps)
        if not heated and top_apps:
            print(f"  {CYAN}Current top CPU apps:{RESET}")
            for name, c, m, pid in top_apps:
                print(f"    - {name:<28} CPU: {c:5.1f}%  RAM: {m:4.1f}%  (PID {pid})")
        return

    print(f"{CYAN}{BOLD}MacBook Heat Alarm Monitor started{RESET}")
    print(
        f"  CPU Alarm >= {args.threshold:.0f}°C | "
        f"Keyboard/Chassis >= {args.skin_threshold:.0f}°C | "
        f"macOS Thermal >= Serious"
    )
    print(f"  Check every {args.interval}s | Alarm sound: {os.path.basename(args.sound)}")
    print(f"  Press {BOLD}Ctrl+C{RESET} to stop.\n")

    currently_heated = False
    hot_streak = 0
    last_alarm_ts = 0.0

    while running:
        data = read_sensors()
        hot_now, reasons = is_overheated(data, args.threshold, args.skin_threshold)
        now_ts = time.time()

        if hot_now:
            hot_streak += 1
            if not currently_heated and hot_streak < max(1, args.sustain):
                print_status(data, False, reasons, [])
            elif not currently_heated:
                top_apps = get_top_apps(5)
                currently_heated = True
                last_alarm_ts = now_ts
                print_status(data, True, reasons, top_apps)
                play_sound(args.sound, volume=args.volume)
                if not args.no_notify:
                    app_summary = ", ".join(f"{n} ({c:.0f}%)" for n, c, _, _ in top_apps[:3])
                    send_notification(
                        "MacBook Overheating!",
                        f"{' | '.join(reasons)}. Close heavy apps: {app_summary}",
                    )
            else:
                top_apps = get_top_apps(5)
                print_status(data, True, reasons, top_apps)
                if now_ts - last_alarm_ts >= args.repeat:
                    last_alarm_ts = now_ts
                    play_sound(args.sound, volume=args.volume)
        else:
            hot_streak = 0
            if currently_heated and is_cooled_down(data, args.threshold, args.skin_threshold):
                currently_heated = False
                print_status(data, False, [], [])
                print(f"  {GREEN}{BOLD}Laptop cooled back down to normal! Alarm deactivated.{RESET}")
                if not args.quiet_cool and os.path.exists(DEFAULT_COOL_SOUND):
                    play_sound(DEFAULT_COOL_SOUND, volume=max(0.6, args.volume * 0.8))
                if not args.no_notify:
                    send_notification(
                        "MacBook Cooled Down",
                        f"Temperature is back to normal (CPU: {format_temp(data.get('cpu_max_c'))}).",
                    )
            else:
                print_status(data, currently_heated, reasons, [])

        for _ in range(args.interval * 2):
            if not running:
                break
            time.sleep(0.5)


if __name__ == "__main__":
    main()
