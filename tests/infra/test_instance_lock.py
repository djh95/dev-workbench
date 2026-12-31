import subprocess
import sys
import time
from pathlib import Path

from dev_workbench.infra.instance_lock import InstanceLock

_HOLDER = """
import sys
import time
from pathlib import Path
from dev_workbench.infra.instance_lock import InstanceLock
lock = InstanceLock(Path(sys.argv[1]))
if not lock.acquire():
    raise SystemExit(2)
print("held", flush=True)
time.sleep(30)
"""


def test_second_process_cannot_take_lock(tmp_path: Path) -> None:
    holder = subprocess.Popen(  # noqa: S603  # 参数列表固定，解释器来自当前测试进程
        [sys.executable, "-c", _HOLDER, str(tmp_path)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        line = holder.stdout.readline()
        assert line.strip() == "held"
        challenger = InstanceLock(tmp_path)
        assert not challenger.acquire()
    finally:
        holder.terminate()
        holder.wait(timeout=5)
    time.sleep(0.1)
    recovered = InstanceLock(tmp_path)
    assert recovered.acquire()
    recovered.release()
