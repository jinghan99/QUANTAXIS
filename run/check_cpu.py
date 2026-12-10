"""CPU / 负载验收检查：代码更新后确认没有把机器压垮。

只读：读取 /proc 与 psutil，不写数据库、不启动服务。默认按"每核负载"
判定超标，因为这台 NAS 还跑着虚拟机、MySQL 等其它服务，绝对 CPU 百分比
会被无关进程干扰。

用法：
    .venv/bin/python run/check_cpu.py                 # 采样 5 秒，按默认阈值
    .venv/bin/python run/check_cpu.py --seconds 10 --watch-quantaxis
    .venv/bin/python run/check_cpu.py --sample-top 10

退出码：0 达标；1 超标；2 环境不可用（缺依赖）。
"""
from __future__ import annotations

import argparse
import os
import sys
import time

# 每核 load average（1 分钟）上限：超过即视为负载超标
DEFAULT_LOAD_PER_CORE = 1.5
# 单进程 CPU 上限（%），针对本项目进程
DEFAULT_PROCESS_CPU = 200.0
# 系统级 CPU 使用率上限（%），仅在 --strict-system 时生效
DEFAULT_SYSTEM_CPU = 85.0

QUANTAXIS_PATTERNS = ('start_backend.py', 'collect_funnel_bars.py', 'run/start_portal.py')


def _project_processes(psutil):
    rows = []
    for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'cpu_percent']):
        try:
            cmdline = ' '.join(proc.info.get('cmdline') or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if any(pattern in cmdline for pattern in QUANTAXIS_PATTERNS):
            rows.append({'pid': proc.info['pid'], 'cmd': cmdline[:160],
                         'cpu': float(proc.info.get('cpu_percent') or 0.0)})
    return sorted(rows, key=lambda row: -row['cpu'])


def main() -> int:
    parser = argparse.ArgumentParser(description='CPU/负载验收检查（只读）')
    parser.add_argument('--seconds', type=float, default=5.0, help='采样秒数，默认 5')
    parser.add_argument('--load-per-core', type=float, default=DEFAULT_LOAD_PER_CORE)
    parser.add_argument('--process-cpu', type=float, default=DEFAULT_PROCESS_CPU)
    parser.add_argument('--system-cpu', type=float, default=DEFAULT_SYSTEM_CPU)
    parser.add_argument('--strict-system', action='store_true',
                        help='同时用系统 CPU 使用率判定（默认只按每核负载）')
    parser.add_argument('--watch-quantaxis', action='store_true',
                        help='同时检查本项目进程的单进程 CPU')
    args = parser.parse_args()

    try:
        import psutil
    except ImportError:
        print('unavailable: psutil 未安装', file=sys.stderr)
        return 2

    cores = os.cpu_count() or 1
    psutil.cpu_percent(interval=None)  # 预热，第一次调用没有可比基线
    # 让本项目进程的 cpu_percent 有基线
    for proc in psutil.process_iter(['pid']):
        try:
            proc.cpu_percent(None)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    time.sleep(max(0.5, args.seconds))

    load1, load5, load15 = os.getloadavg()
    load_per_core = load1 / cores
    system_cpu = psutil.cpu_percent(interval=None)
    processes = _project_processes(psutil) if args.watch_quantaxis else []

    problems: list[str] = []
    if load_per_core > args.load_per_core:
        problems.append(f'1 分钟负载每核 {load_per_core:.2f} 超过 {args.load_per_core}')
    if args.strict_system and system_cpu > args.system_cpu:
        problems.append(f'系统 CPU {system_cpu:.1f}% 超过 {args.system_cpu}%')
    for row in processes:
        if row['cpu'] > args.process_cpu:
            problems.append(f"进程 {row['pid']} CPU {row['cpu']:.1f}% 超过 {args.process_cpu}%")

    status = 'failed' if problems else 'ok'
    print(f'status={status} cores={cores} '
          f'load1={load1:.2f} load5={load5:.2f} load15={load15:.2f} '
          f'load_per_core={load_per_core:.2f} system_cpu={system_cpu:.1f}% '
          f'sampled={args.seconds:.1f}s')
    print(f'thresholds: load_per_core<={args.load_per_core} '
          f'process_cpu<={args.process_cpu}% system_cpu<={args.system_cpu}%'
          f"{' (strict)' if args.strict_system else ''}")
    if processes:
        for row in processes[:5]:
            print(f"  quantaxis pid={row['pid']} cpu={row['cpu']:.1f}% {row['cmd']}")
    for problem in problems:
        print(f'  problem: {problem}', file=sys.stderr)
    return 0 if status == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
