import subprocess
import os
import json
import time
import threading
import signal
import colorama

colorama.init()  # Soporte ANSI en Windows

# ---------------- CONFIGURACIÓN ----------------
BITCRACK_PATH = r"C:\Users\colol\Desktop_App\bitcrackrandomiser\bitcrack\cuBitcrack.exe"
NUM_GPUS = 2
TARGET_ADDRESS = "1PWo3JeB9jrGwfHDNpdGK54CRas7fsVzXU"
PROGRESS_FILE = r"C:\Users\colol\OneDrive\Escritorio\BTC\key_bitcrack_progress.json"
FOUND_KEY_FILE = r"C:\Users\colol\OneDrive\Escritorio\BTC\found_key.txt"

KEYSPACES = [
    (int("4000000000000000", 16), int("4FFFFFFFFFFFFFFF", 16)),  # GPU 0 corregido
    (int("5000000000000000", 16), int("5FFFFFFFFFFFFFFF", 16)),  # GPU 1 corregido
]

BAR_LENGTH = 40
AUTO_SAVE_INTERVAL = 20
SUBRANGE_STEP = 0x10000000  # Ajustable según hardware
stop_event = threading.Event()

# ---------------- FUNCIONES ----------------
def save_progress(gpu_id, current_hex):
    data = {}
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r") as f:
            try:
                data = json.load(f)
            except:
                data = {}
    data[str(gpu_id)] = f"{current_hex:x}"
    with open(PROGRESS_FILE, "w") as f:
        json.dump(data, f)

def load_progress(gpu_id, default_start):
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r") as f:
            try:
                data = json.load(f)
                val = int(data.get(str(gpu_id), f"{default_start:x}"), 16)
                return max(val, default_start)
            except:
                return default_start
    return default_start

def print_dashboard(gpu_progress, gpu_start, gpu_end, start_times):
    total_done = 0
    total_keys = 0
    total_remaining = 0

    lines = []
    for i in range(NUM_GPUS):
        start = min(gpu_start[i], gpu_end[i])
        end = max(gpu_start[i], gpu_end[i])
        progress = max(min(gpu_progress[i], end), start)

        done = progress - start
        total_range = max(1, end - start)
        percent = (done / total_range * 100) if total_range > 0 else 0
        filled = int(BAR_LENGTH * percent // 100)
        bar = '█' * filled + '-' * (BAR_LENGTH - filled)

        elapsed = time.time() - start_times[i]
        speed = max(0, done / elapsed) if elapsed > 0 else 0
        remaining = max(0, total_range - done)
        eta = remaining / speed if speed > 0 else float('inf')
        h, m, s = (0, 0, 0) if eta == float('inf') else (int(eta // 3600), int((eta % 3600) // 60), int(eta % 60))
        eta_str = "N/A" if eta == float('inf') else f"{h:02d}h {m:02d}m {s:02d}s"

        lines.append(f"[GPU {i}] |{bar}| {percent:6.2f}% ETA: {eta_str:<9} "
                     f"Speed: {int(speed):>20,} keys/s "
                     f"Probadas: {done:>20,} Restantes: {remaining:>20,}")

        total_done += done
        total_keys += total_range
        total_remaining += remaining

    lines.append(f"Total claves probadas: {total_done:,} / {total_keys:,}  Claves restantes: {total_remaining:,}")

    print("\033[F" * (NUM_GPUS + 1), end="")
    for line in lines:
        print(f"\r{line.ljust(250)}", end="\n")

def auto_save_loop(gpu_progress):
    while not stop_event.is_set():
        for i in range(NUM_GPUS):
            save_progress(i, gpu_progress[i])
        stop_event.wait(AUTO_SAVE_INTERVAL)

def process_gpu(gpu_id, start_hex, end_hex, gpu_progress):
    start = min(start_hex, end_hex)
    end = max(start_hex, end_hex)

    current = max(min(gpu_progress[gpu_id], end), start)
    gpu_progress[gpu_id] = current

    cmd = [
        BITCRACK_PATH,
        "--device", str(gpu_id),
        "--keyspace", f"{start:x}:{end:x}",
        "--compression", "both",
        TARGET_ADDRESS
    ]

    # Leer stdout para detectar clave
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    step = SUBRANGE_STEP if start < end else -SUBRANGE_STEP

    while (current <= end if step > 0 else current >= end) and not stop_event.is_set():
        # Leer línea de salida de BitCrack
        line = process.stdout.readline()
        if line:
            if "Private key" in line or "FOUND" in line.upper():
                with open(FOUND_KEY_FILE, "w") as f:
                    f.write(line.strip())
                print(f"\n[GPU {gpu_id}] ¡Clave encontrada!\n{line.strip()}\n")
                stop_event.set()
                break

        # Avanzar current sin pasarse del rango
        next_current = current + step
        if step > 0 and next_current > end:
            next_current = end
        elif step < 0 and next_current < end:
            next_current = end

        current = next_current
        gpu_progress[gpu_id] = current
        time.sleep(1)

    process.terminate()
    time.sleep(0.5)
    gpu_progress[gpu_id] = end

# ---------------- MAIN ----------------
def main():
    gpu_start = [ks[0] for ks in KEYSPACES]
    gpu_end = [ks[1] for ks in KEYSPACES]
    gpu_progress = [load_progress(i, gpu_start[i]) for i in range(NUM_GPUS)]
    start_times = {i: time.time() for i in range(NUM_GPUS)}

    threading.Thread(target=auto_save_loop, args=(gpu_progress,), daemon=True).start()

    threads = []
    for i in range(NUM_GPUS):
        t = threading.Thread(target=process_gpu, args=(i, gpu_progress[i], gpu_end[i], gpu_progress))
        t.start()
        threads.append(t)

    def signal_handler(sig, frame):
        stop_event.set()
        for i in range(NUM_GPUS):
            save_progress(i, gpu_progress[i])
        os._exit(0)

    signal.signal(signal.SIGINT, signal_handler)

    for _ in range(NUM_GPUS + 1):
        print("")

    while any(t.is_alive() for t in threads):
        print_dashboard(gpu_progress, gpu_start, gpu_end, start_times)
        time.sleep(1)

    for t in threads:
        t.join()
    print_dashboard(gpu_progress, gpu_start, gpu_end, start_times)
    print("Búsqueda completada.")

if __name__ == "__main__":
    main()
