#!/usr/bin/env python3
"""Measure the Tensor throughput affected by Zagitta/gpu-unlock.

The unlock changes FP16, BF16 and TF32 matrix math when the accumulator is
FP32.  This benchmark disables reduced-precision reductions for FP16/BF16,
uses TF32 explicitly, and keeps strict FP32 as an unaffected control.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import torch


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "benchmarks"


def run_text(command: list[str]) -> str:
    try:
        return subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_snapshot() -> dict[str, str]:
    fields = [
        "name",
        "pci.device_id",
        "driver_version",
        "memory.total",
        "memory.used",
        "temperature.gpu",
        "power.draw",
        "power.limit",
        "clocks.current.sm",
        "clocks.max.sm",
        "utilization.gpu",
    ]
    raw = run_text(
        [
            "nvidia-smi",
            f"--query-gpu={','.join(fields)}",
            "--format=csv,noheader,nounits",
            "--id=0",
        ]
    )
    values = [part.strip() for part in raw.splitlines()[0].split(",")] if raw else []
    return dict(zip(fields, values)) if len(values) == len(fields) else {"raw": raw}


def compute_processes() -> list[dict[str, str]]:
    fields = ["pid", "process_name", "used_gpu_memory"]
    raw = run_text(
        [
            "nvidia-smi",
            f"--query-compute-apps={','.join(fields)}",
            "--format=csv,noheader,nounits",
        ]
    )
    rows = []
    for line in raw.splitlines():
        values = [part.strip() for part in line.split(",", 2)]
        if len(values) == len(fields):
            rows.append(dict(zip(fields, values)))
    return rows


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def configure_mode(mode: str) -> torch.dtype:
    torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = False
    torch.backends.cuda.matmul.allow_bf16_reduced_precision_reduction = False
    if mode == "fp16_fp32_accum":
        torch.backends.cuda.matmul.allow_tf32 = False
        return torch.float16
    if mode == "bf16_fp32_accum":
        torch.backends.cuda.matmul.allow_tf32 = False
        return torch.bfloat16
    if mode == "tf32_fp32_accum":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.set_float32_matmul_precision("high")
        return torch.float32
    if mode == "fp32_strict":
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.set_float32_matmul_precision("highest")
        return torch.float32
    raise ValueError(f"Unknown mode: {mode}")


@torch.inference_mode()
def benchmark_mode(
    mode: str,
    size: int,
    warmup: int,
    iterations: int,
    repeats: int,
) -> dict:
    dtype = configure_mode(mode)
    generator = torch.Generator(device="cuda")
    generator.manual_seed(20261122 + size)
    left = torch.randn((size, size), device="cuda", dtype=dtype, generator=generator)
    right = torch.randn((size, size), device="cuda", dtype=dtype, generator=generator)

    output = None
    for _ in range(warmup):
        output = torch.mm(left, right)
    torch.cuda.synchronize()

    elapsed_ms = []
    telemetry = []
    for _ in range(repeats):
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        start.record()
        for _ in range(iterations):
            output = torch.mm(left, right)
        end.record()
        end.synchronize()
        elapsed_ms.append(start.elapsed_time(end) / iterations)
        telemetry.append(gpu_snapshot())

    # Ensure work cannot be optimized away and release matrices before next mode.
    checksum = float(output[0, 0].float().item()) if output is not None else math.nan
    del output, left, right
    torch.cuda.empty_cache()

    median_ms = statistics.median(elapsed_ms)
    operation_count = 2.0 * size**3
    tflops_samples = [operation_count / (ms / 1000.0) / 1e12 for ms in elapsed_ms]
    return {
        "mode": mode,
        "dtype": str(dtype).removeprefix("torch."),
        "matrix_size": size,
        "warmup_iterations": warmup,
        "timed_iterations_per_repeat": iterations,
        "repeats": repeats,
        "median_ms": median_ms,
        "p10_ms": percentile(elapsed_ms, 0.10),
        "p90_ms": percentile(elapsed_ms, 0.90),
        "median_tflops": statistics.median(tflops_samples),
        "min_tflops": min(tflops_samples),
        "max_tflops": max(tflops_samples),
        "all_ms": elapsed_ms,
        "checksum": checksum,
        "telemetry_after_repeats": telemetry,
    }


def classify_rtx3060(results: list[dict]) -> dict:
    candidates = [
        row
        for row in results
        if row["mode"] == "bf16_fp32_accum" and row["matrix_size"] == max(r["matrix_size"] for r in results)
    ]
    if not candidates:
        return {"verdict": "inconclusive", "reason": "No BF16 result available."}
    measured = candidates[0]["median_tflops"]
    # Reference values published by Zagitta/gpu-unlock for an RTX 3060 12 GB.
    stock_reference = 27.0
    unlocked_reference = 51.0
    if measured <= 36.0:
        verdict = "likely_locked"
    elif measured >= 42.0:
        verdict = "likely_unlocked"
    else:
        verdict = "inconclusive"
    return {
        "verdict": verdict,
        "measured_bf16_tflops": measured,
        "stock_reference_tflops": stock_reference,
        "unlocked_reference_tflops": unlocked_reference,
        "note": "Classification is indicative; clocks, power, temperature and concurrent GPU work affect throughput.",
    }


def markdown_report(report: dict) -> str:
    lines = [
        "# NVIDIA Tensor unlock baseline",
        "",
        f"- Captured: `{report['captured_at']}`",
        f"- GPU: **{report['gpu_before'].get('name', 'unknown')}**",
        f"- PCI device: `{report['gpu_before'].get('pci.device_id', 'unknown')}`",
        f"- Driver: `{report['gpu_before'].get('driver_version', 'unknown')}`",
        f"- PyTorch / CUDA: `{report['software']['torch']} / {report['software']['torch_cuda']}`",
        f"- Unlock module present: `{report['unlock_state']['sys_module_present']}`",
        f"- Kernel target configured: `{report['unlock_state']['kernel_target_configured']}`",
        "",
        "## Results",
        "",
        "| Matrix | Mode | Median ms | Median TFLOPS | Range TFLOPS |",
        "|---:|---|---:|---:|---:|",
    ]
    for row in report["results"]:
        lines.append(
            f"| {row['matrix_size']} | {row['mode']} | {row['median_ms']:.3f} | "
            f"{row['median_tflops']:.2f} | {row['min_tflops']:.2f}–{row['max_tflops']:.2f} |"
        )
    verdict = report["classification"]
    lines.extend(
        [
            "",
            "## Baseline interpretation",
            "",
            f"- Verdict: **{verdict['verdict']}**",
            f"- Measured BF16: **{verdict.get('measured_bf16_tflops', 0):.2f} TFLOPS**",
            f"- RTX 3060 project references: stock `{verdict.get('stock_reference_tflops', 0):.0f}`; "
            f"unlocked `{verdict.get('unlocked_reference_tflops', 0):.0f}` TFLOPS.",
            "- This measures the matrix path affected by gpu-unlock; it does not measure VRAM capacity or gaming FPS.",
            "",
            "## Environment caveats",
            "",
            f"- Compute processes visible before the test: `{json.dumps(report['compute_processes_before'], ensure_ascii=False)}`",
            f"- GPU before: `{json.dumps(report['gpu_before'], ensure_ascii=False)}`",
            f"- GPU after: `{json.dumps(report['gpu_after'], ensure_ascii=False)}`",
            "",
        ]
    )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[4096, 8192])
    parser.add_argument("--warmup", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--iterations-small", type=int, default=30)
    parser.add_argument("--iterations-large", type=int, default=10)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not torch.cuda.is_available():
        raise SystemExit("CUDA is not available in this PyTorch environment.")
    if any(size < 512 or size % 256 for size in args.sizes):
        raise SystemExit("Matrix sizes must be multiples of 256 and at least 512.")

    gpu_before = gpu_snapshot()
    processes_before = compute_processes()
    print(f"GPU: {torch.cuda.get_device_name(0)}")
    print(f"Driver: {gpu_before.get('driver_version', 'unknown')} | Torch CUDA: {torch.version.cuda}")
    print("Measuring FP16/BF16/TF32 FP32-accumulation throughput...", flush=True)

    modes = ["fp16_fp32_accum", "bf16_fp32_accum", "tf32_fp32_accum", "fp32_strict"]
    results = []
    largest = max(args.sizes)
    started = time.monotonic()
    for size in args.sizes:
        iterations = args.iterations_large if size == largest else args.iterations_small
        for mode in modes:
            row = benchmark_mode(mode, size, args.warmup, iterations, args.repeats)
            results.append(row)
            print(
                f"{size:5d} {mode:20s} {row['median_ms']:8.3f} ms "
                f"{row['median_tflops']:8.2f} TFLOPS",
                flush=True,
            )

    cmdline = Path("/proc/cmdline").read_text(encoding="utf-8", errors="replace").strip()
    device_name = torch.cuda.get_device_name(0)
    classification = (
        classify_rtx3060(results)
        if "RTX 3060" in device_name
        else {"verdict": "unsupported_device_classification", "reason": f"No reference table for {device_name}."}
    )
    captured = datetime.now(timezone.utc)
    report = {
        "schema_version": 1,
        "captured_at": captured.isoformat(),
        "duration_seconds": time.monotonic() - started,
        "software": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "torch_cuda": torch.version.cuda,
            "platform": platform.platform(),
        },
        "gpu_before": gpu_before,
        "gpu_after": gpu_snapshot(),
        "compute_processes_before": processes_before,
        "unlock_state": {
            "sys_module_present": Path("/sys/module/gpu_unlock").exists(),
            "kernel_target_configured": "gpu_unlock.targets=" in cmdline,
            "kernel_cmdline": cmdline,
        },
        "settings": {
            "fp16_reduced_precision_reduction": False,
            "bf16_reduced_precision_reduction": False,
            "tf32_enabled_only_for_tf32_mode": True,
            "sizes": args.sizes,
            "warmup": args.warmup,
            "repeats": args.repeats,
        },
        "results": results,
        "classification": classification,
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"tensor-unlock-baseline-{captured.astimezone().strftime('%Y%m%d-%H%M%S')}"
    json_path = args.output_dir / f"{stem}.json"
    md_path = args.output_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(markdown_report(report), encoding="utf-8")
    print(f"Verdict: {classification['verdict']}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
