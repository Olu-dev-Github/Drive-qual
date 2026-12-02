import ctypes
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


TARGET_DRIVE = r"\\.\PhysicalDrive1"
TEST_DIR = Path(r"D:\qual_temp")
LOG_DIR = Path(r"C:\SSD_Qual_Logs")


def is_administrator() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except AttributeError:
        return False


def require_tool(name: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise RuntimeError(f"{name} was not found in PATH.")
    return executable


def run_command(
    executable: str,
    arguments: list[str],
    output_file: Path | None = None,
) -> int:
    if output_file is None:
        completed = subprocess.run(
            [executable, *arguments],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        if completed.stdout:
            print(completed.stdout, end="")
        return completed.returncode

    with output_file.open("w", encoding="utf-8", errors="replace") as log_file:
        completed = subprocess.run(
            [executable, *arguments],
            text=True,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return completed.returncode


def pause() -> None:
    if sys.platform == "win32":
        input("Press Enter to exit...")


def main() -> int:
    if not is_administrator():
        print("[ERROR] Please run this script as Administrator.")
        pause()
        return 1

    try:
        smartctl = require_tool("smartctl")
        fio = require_tool("fio")
    except RuntimeError as exc:
        print(f"[ERROR] {exc}")
        pause()
        return 1

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_log = LOG_DIR / f"Qual_{timestamp}"

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        run_log.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[ERROR] Unable to create log directory: {exc}")
        pause()
        return 1

    print("=" * 50)
    print(f" SSD QUALIFICATION STARTED: {timestamp}")
    print(f"  Target: {TARGET_DRIVE} | Test Path: {TEST_DIR}")
    print("=" * 50)

    failed = False

    print("[1/5] Capturing pre-test SMART telemetry...")
    smart_pre = run_log / "smart_pre.txt"
    if run_command(smartctl, ["-a", TARGET_DRIVE], smart_pre) != 0:
        print(f"[FAIL] Unable to read SMART data from {TARGET_DRIVE}.")
        print(f"       Check {smart_pre}")
        pause()
        return 1

    print("[2/5] Running sequential write with SHA256 verification...")
    try:
        TEST_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[FAIL] Unable to create test directory: {exc}")
        pause()
        return 1

    seq_file = TEST_DIR / "fio_seq.dat"
    seq_write_log = run_log / "fio_seq_write.log"
    seq_write_result = run_command(
        fio,
        [
            "--name=seq_write",
            f"--filename={seq_file}",
            "--size=10G",
            "--bs=128k",
            "--rw=write",
            "--ioengine=windowsaio",
            "--direct=1",
            "--iodepth=32",
            "--verify=sha256",
            "--do_verify=1",
            "--verify_fatal=1",
            f"--output={seq_write_log}",
        ],
    )
    if seq_write_result != 0:
        print("[FAIL] Sequential write verification failed.")
        print(f"       Check {seq_write_log}")
        failed = True

    if not failed:
        print("[3/5] Verifying sequential data with SHA256...")
        seq_verify_log = run_log / "fio_seq_verify.log"
        seq_verify_result = run_command(
            fio,
            [
                "--name=seq_read",
                f"--filename={seq_file}",
                "--rw=read",
                "--ioengine=windowsaio",
                "--direct=1",
                "--bs=128k",
                "--iodepth=32",
                "--verify=sha256",
                "--verify_only=1",
                "--verify_fatal=1",
                f"--output={seq_verify_log}",
            ],
        )
        if seq_verify_result != 0:
            print("[FAIL] Sequential read verification failed.")
            print(f"       Check {seq_verify_log}")
            failed = True

    if not failed:
        print("[4/5] Running 4K random 70/30 read/write stress (5 minutes)...")
        rand_file = TEST_DIR / "fio_rand.dat"
        rand_log = run_log / "fio_rand_stress.log"
        rand_result = run_command(
            fio,
            [
                "--name=rand_4k_stress",
                f"--filename={rand_file}",
                "--size=10G",
                "--bs=4k",
                "--rw=randrw",
                "--rwmixread=70",
                "--ioengine=windowsaio",
                "--direct=1",
                "--iodepth=64",
                "--numjobs=4",
                "--time_based",
                "--runtime=300",
                "--group_reporting",
                f"--output={rand_log}",
            ],
        )
        if rand_result != 0:
            print("[FAIL] Random 4K stress test failed.")
            print(f"       Check {rand_log}")
            failed = True

    print("[5/5] Capturing post-test SMART telemetry...")
    smart_post = run_log / "smart_post.txt"
    if run_command(smartctl, ["-a", TARGET_DRIVE], smart_post) != 0:
        print(f"[FAIL] Unable to read post-test SMART data from {TARGET_DRIVE}.")
        print(f"       Check {smart_post}")
        failed = True

    for test_file in (seq_file, TEST_DIR / "fio_rand.dat"):
        try:
            test_file.unlink(missing_ok=True)
        except OSError:
            pass

    print("=" * 50)
    if failed:
        print("  SSD QUALIFICATION FAILED")
        print(f"  Logs: {run_log}")
        print("=" * 50)
        pause()
        return 1

    print("  SSD QUALIFICATION PASSED")
    print(f"  Logs: {run_log}")
    print("=" * 50)
    pause()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
