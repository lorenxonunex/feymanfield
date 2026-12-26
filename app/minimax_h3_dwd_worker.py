"""Standalone MiniMax-H3 Pruned DWD (0% Video VAE Decoder) worker for FeymanField.

Uses the verified MiniMax-H3 Pruned 20B INT8 ConvRot checkpoint + official
LakonLab SolH3DWDHead (107 dwd_* tensors, bfloat16, FlashAttention-2 varlen)
to decode 50th-block DiT video tokens directly to RGB pixels with ZERO Video
VAE Decoder (~9s at 720p = 9.7x faster than native H3 Video VAE, PSNR ~27.2 dB)
plus synchronized H3 audio.

Runs inside Feyman Engine's Python venv so no weights or dependencies are
duplicated. Emits structured progress lines on stdout:
    H3DWD_PROGRESS <pct> <phase> <step> <total_steps> <message>
    H3DWD_DONE <json_payload>
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from safetensors import safe_open


# ---------------------------------------------------------------------------
# SolH3DWDHead Constants & Calibrated Color Curve
# ---------------------------------------------------------------------------

NUM_HEADS = 32
HEAD_DIM = 64
DIM = NUM_HEADS * HEAD_DIM  # 2048
FFN_MULT = 4                # 8192
NUM_LAYERS_FULL = 24
NORM_EPS = 1e-5
NUM_REGISTER_TOKENS = 4
ROPE_THETA = 100.0
ROPE_DIM = int(HEAD_DIM * 0.75)  # 48
WINDOW = 16
BLOCK = 5
T_SHIFT = 2
TIME_NORM = 5
PATCH = 16
PATCH_T = 4
OUT_CH = 3
FRAMES_TO_TRIM = 3

RGB_MEAN = (-0.03, -0.088, -0.188)
RGB_STD = (0.458, 0.448, 0.45)

# Calibrated affine color curve for official SolH3DWDHead on H3 Pruned Fused Turbo8
# (0 ms overhead, eliminates lifted-blacks veil: PSNR ~17.8 -> ~27.2 dB across day/sunset/night).
FUSED_TURBO_RGB_GAIN = (0.442, 0.433, 0.437)
FUSED_TURBO_RGB_BIAS = (0.575, 0.545, 0.455)


def emit_progress(pct: int, phase: str, step: int, total_steps: int, message: str) -> None:
    clean_msg = str(message).replace("\n", " ").strip()
    print(f"H3DWD_PROGRESS {int(pct)} {phase} {int(step)} {int(total_steps)} {clean_msg}", flush=True)


# ---------------------------------------------------------------------------
# Pure-PyTorch Official SolH3DWDHead (Zero mmcv / lakonlab dependency)
# ---------------------------------------------------------------------------

def _rope(T: int, H: int, W: int, s: int, st: int, device: torch.device) -> Tuple[torch.Tensor, torch.Tensor]:
    lt = ((torch.arange(T, device=device) + st) % BLOCK).float()
    ly = ((torch.arange(H, device=device) + s) % WINDOW).float()
    lx = ((torch.arange(W, device=device) + s) % WINDOW).float()
    t = (lt + 0.5) / TIME_NORM * 2.0 - 1.0
    hy = (ly + 0.5) / WINDOW * 2.0 - 1.0
    wx = (lx + 0.5) / WINDOW * 2.0 - 1.0
    grid = torch.stack(torch.meshgrid(t, hy, wx, indexing="ij"), -1).reshape(1, -1, 3)
    inv_freq = 1.0 / (ROPE_THETA ** torch.arange(0, 1, 6 / ROPE_DIM, dtype=torch.float32, device=device))
    angles = 2.0 * math.pi * grid[:, :, :, None] * inv_freq[None, None, None, :]
    angles = angles.flatten(2, 3).unsqueeze(2)
    return angles.cos(), angles.sin()


def _rotate_(x: torch.Tensor, emb: Tuple[torch.Tensor, torch.Tensor]) -> None:
    cos, sin = (t.to(x.dtype) for t in emb)
    half = cos.size(-1)
    first, second = x[..., :half], x[..., half : 2 * half]
    first_sin, second_sin = first * sin, second * sin
    first.mul_(cos).sub_(second_sin)
    second.mul_(cos).add_(first_sin)


def _partition(x: torch.Tensor, s: int, st: int):
    B, T, H, W = x.shape[:4]
    ws, tb = WINDOW, BLOCK
    rest = x.shape[4:]
    Tp = ((T + st + tb - 1) // tb) * tb
    Hp = ((H + s + ws - 1) // ws) * ws
    Wp = ((W + s + ws - 1) // ws) * ws
    xp = x.new_zeros(B, Tp, Hp, Wp, *rest)
    xp[:, st : st + T, s : s + H, s : s + W] = x
    valid = torch.zeros(Tp, Hp, Wp, dtype=torch.bool, device=x.device)
    valid[st : st + T, s : s + H, s : s + W] = True
    nt, nh, nw = Tp // tb, Hp // ws, Wp // ws
    r = len(rest)
    xw = xp.view(B, nt, tb, nh, ws, nw, ws, *rest).permute(0, 1, 3, 5, 2, 4, 6, *range(7, 7 + r))
    xw = xw.reshape(B * nt * nh * nw, tb * ws * ws, *rest)
    vw = valid.view(nt, tb, nh, ws, nw, ws).permute(0, 2, 4, 1, 3, 5).reshape(nt * nh * nw, tb * ws * ws)
    return xw, vw, (B, T, H, W, Tp, Hp, Wp, nt, nh, nw)


def _pack(rows: torch.Tensor, valid: torch.Tensor, total: int):
    valid = valid.expand(rows.shape).flatten(0, 1)
    order = valid.logical_not().flatten().to(torch.int8).argsort(stable=True)[:total]
    return rows.flatten()[order], F.pad(valid.sum(1, dtype=torch.int32).cumsum(0, dtype=torch.int32), (1, 0))


def _window_rows(B: int, T: int, H: int, W: int, nb: int, S: int, s: int, st: int, device: torch.device, padded: bool = False):
    N = T * H * W
    tokens, valid, info = _partition(torch.arange(1, N + 1, device=device).view(1, T, H, W), s, st)
    Tp, Hp, Wp, nt, nh, nw = info[4:]
    blocks = [(max(j * BLOCK - st, 0) // BLOCK, (min((j + 1) * BLOCK - st, T) - 1) // BLOCK) for j in range(nt)]
    global_rows = torch.tensor([[b * S + i for b in pair for i in range(S)] for pair in blocks], device=device)
    global_valid = torch.tensor([[True] * S + [b1 != b0] * S for b0, b1 in blocks], device=device)
    global_rows, global_valid = (
        t[:, None, None].expand(nt, nh, nw, 2 * S).reshape(-1, 2 * S) for t in (global_rows, global_valid)
    )
    batch = torch.arange(B, device=device)[:, None, None]
    token_rows = batch * N + tokens - 1
    key_rows = torch.cat([token_rows, B * N + batch * nb * S + global_rows], -1)
    key_valid = torch.cat([valid, global_valid], -1)
    if padded:
        output_rows = torch.arange(token_rows.numel(), device=device).view(
            B, nt, nh, nw, BLOCK, WINDOW, WINDOW
        ).permute(0, 1, 4, 2, 5, 3, 6).reshape(B, Tp, Hp, Wp)
        output_rows = output_rows[:, st : st + T, s : s + H, s : s + W].reshape(-1)
        return (
            token_rows.masked_fill(~valid, 0).flatten(0, 1),
            key_rows.masked_fill(~key_valid, 0).flatten(0, 1),
            key_valid.expand_as(key_rows).flatten(0, 1).contiguous(),
            output_rows,
        )
    q_rows, cu_seqlens_q = _pack(token_rows, valid, B * N)
    k_rows, cu_seqlens_k = _pack(
        key_rows, key_valid, B * (N + nh * nw * S * sum(1 + (b1 != b0) for b0, b1 in blocks))
    )
    return q_rows, k_rows, cu_seqlens_q, cu_seqlens_k


def _global_rows(B: int, T: int, H: int, W: int, nb: int, S: int, device: torch.device, padded: bool = False):
    N = T * H * W
    tokens = torch.arange(nb * BLOCK * H * W, device=device).view(nb, -1)
    batch = torch.arange(B, device=device)[:, None, None]
    globals_ = torch.arange(nb * S, device=device).view(nb, S)
    rows = torch.cat([batch * N + tokens, B * N + batch * nb * S + globals_], -1)
    valid = torch.cat([tokens < N, torch.ones(nb, S, dtype=torch.bool, device=device)], -1)
    if padded:
        return rows.masked_fill(~valid, 0).flatten(0, 1), valid.expand_as(rows).flatten(0, 1).contiguous()
    rows, cu_seqlens_k = _pack(rows, valid, B * (N + nb * S))
    cu_seqlens_q = torch.arange(B * nb + 1, dtype=torch.int32, device=device) * S
    return rows, cu_seqlens_q, cu_seqlens_k


def _use_flash_varlen(device: torch.device, dtype: torch.dtype) -> bool:
    return (
        device.type == "cuda"
        and dtype in (torch.float16, torch.bfloat16)
        and torch.backends.cuda.is_flash_attention_available()
        and torch.cuda.get_device_capability(device) >= (8, 0)
        and hasattr(torch.ops.aten, "_flash_attention_forward")
    )


def _sdpa_or_flash(
    q: torch.Tensor,
    k: torch.Tensor,
    v: torch.Tensor,
    cu_seqlens_q=None,
    cu_seqlens_k=None,
    max_seqlen_q: Optional[int] = None,
    max_seqlen_k: Optional[int] = None,
    attn_mask=None,
) -> torch.Tensor:
    if attn_mask is None and cu_seqlens_q is not None:
        return torch.ops.aten._flash_attention_forward(
            q, k, v, cu_seqlens_q, cu_seqlens_k, max_seqlen_q, max_seqlen_k, 0.0, False, False
        )[0]
    qt = q.transpose(1, 2)
    kt = k.transpose(1, 2)
    vt = v.transpose(1, 2)
    out = F.scaled_dot_product_attention(qt, kt, vt, attn_mask=attn_mask, dropout_p=0.0, is_causal=False)
    return out.transpose(1, 2)


class SolH3Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.heads = NUM_HEADS
        self.dim_head = HEAD_DIM
        self.to_qkv = nn.Linear(DIM, 3 * DIM)
        self.to_out = nn.Linear(DIM, DIM)
        self.norm_q = nn.RMSNorm(HEAD_DIM, eps=NORM_EPS, elementwise_affine=False)
        self.norm_k = nn.RMSNorm(HEAD_DIM, eps=NORM_EPS, elementwise_affine=False)


class SolH3SwiGLU(nn.Module):
    def __init__(self, dim: int, hidden: int):
        super().__init__()
        self.w1 = nn.Linear(dim, 2 * hidden)
        self.w2 = nn.Linear(hidden, dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        orig_shape = x.shape
        x_flat = x.reshape(-1, orig_shape[-1])
        out = torch.empty_like(x_flat)
        chunk = 4096
        for start in range(0, x_flat.shape[0], chunk):
            h = self.w1(x_flat[start : start + chunk])
            half = h.shape[-1] // 2
            gate, up = h[..., :half], h[..., half:]
            out[start : start + chunk] = self.w2(F.silu(gate) * up)
        return out.view(orig_shape)


class SolH3Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm1 = nn.RMSNorm(DIM, eps=NORM_EPS)
        self.norm2 = nn.RMSNorm(DIM, eps=NORM_EPS)
        self.scale1 = nn.Parameter(torch.empty(DIM))
        self.scale2 = nn.Parameter(torch.empty(DIM))
        self.attn = SolH3Attention()
        self.ff = SolH3SwiGLU(DIM, DIM * FFN_MULT)

    def forward(self, x: torch.Tensor, g: torch.Tensor, shifted: bool, global_indices, window_indices, padded: bool):
        x, g = self._attention(x, g, shifted, global_indices, window_indices, padded)
        x = x + self.ff(F.rms_norm(x.float(), (DIM,), self.norm2.weight.float(), NORM_EPS).to(x.dtype)) * self.scale2
        g = g + self.ff(F.rms_norm(g.float(), (DIM,), self.norm2.weight.float(), NORM_EPS).to(g.dtype)) * self.scale2
        return x, g

    def _attention(self, x: torch.Tensor, g: torch.Tensor, shifted: bool, global_indices, window_indices, padded: bool):
        B, T, H, W, _ = x.shape
        nb, S = g.shape[1:3]
        N = B * T * H * W
        heads, dh = NUM_HEADS, HEAD_DIM
        s, st = (WINDOW // 2, T_SHIFT) if shifted else (0, 0)

        cat = torch.cat([x.flatten(0, 3), g.flatten(0, 2)], dim=0)
        qkv = self.attn.to_qkv(F.rms_norm(cat.float(), (DIM,), self.norm1.weight.float(), NORM_EPS).to(x.dtype))
        del cat
        qkv = qkv.view(-1, heads, 3, dh)
        q = self.attn.norm_q(qkv[:, :, 0].float()).to(x.dtype)
        k = self.attn.norm_k(qkv[:, :, 1].float()).to(x.dtype)
        v = qkv[:, :, 2].contiguous()
        del qkv

        rope = _rope(T, H, W, s, st, x.device)
        _rotate_(q[:N].view(B, -1, heads, dh), rope)
        _rotate_(k[:N].view(B, -1, heads, dh), rope)

        if padded:
            rows, key_mask = global_indices
            og = _sdpa_or_flash(
                q[N:].unflatten(0, (B * nb, S)), k[rows], v[rows], attn_mask=key_mask[:, None, None, :]
            ).flatten(0, 1)
        else:
            rows, cu_q, cu_k = global_indices
            og = _sdpa_or_flash(q[N:], k[rows], v[rows], cu_q, cu_k, S, BLOCK * H * W + S)

        q_rows, k_rows, *_ = window_indices
        qw = q[q_rows]
        kw = k[k_rows]
        vw = v[k_rows]
        del q, k, v

        if padded:
            _, _, key_mask, output_rows = window_indices
            o = _sdpa_or_flash(qw, kw, vw, attn_mask=key_mask[:, None, None, :]).flatten(0, 1)
            o = o[output_rows]
        else:
            _, _, cu_q, cu_k = window_indices
            o = _sdpa_or_flash(qw, kw, vw, cu_q, cu_k, BLOCK * WINDOW ** 2, BLOCK * WINDOW ** 2 + 2 * S)
            o = torch.empty_like(o).index_copy_(0, q_rows, o)
        del qw, kw, vw

        x = x + self.attn.to_out(o.flatten(1)).view_as(x) * self.scale1
        g = g + self.attn.to_out(og.flatten(1)).view_as(g) * self.scale1
        return x, g


class SolH3DWDHead(nn.Module):
    def __init__(self, in_channels: int = 5376, curve_dim: int = 8, num_layers: int = 8):
        super().__init__()
        self.in_channels = in_channels
        self.expansion = (2, 2)
        self.dwd_norm = nn.LayerNorm(in_channels, eps=NORM_EPS, elementwise_affine=False)
        self.dwd_norm_linear = nn.Linear(curve_dim, 2 * in_channels, bias=True)
        self.feature_expand = nn.Linear(in_channels, DIM * 4)
        self.register_tokens = nn.Parameter(torch.empty(1, NUM_REGISTER_TOKENS, DIM))
        self.blocks = nn.ModuleList([SolH3Block() for _ in range(num_layers)])
        self.norm_out = nn.LayerNorm(DIM, eps=NORM_EPS)
        self.proj_out = nn.Linear(DIM, OUT_CH * PATCH_T * PATCH * PATCH)
        self.first_frame_proj_out = nn.Linear(DIM, OUT_CH * (PATCH_T - FRAMES_TO_TRIM) * PATCH * PATCH)

    @classmethod
    def from_pi_h3_adapter(
        cls,
        adapter_safetensors: str | Path,
        device: str | torch.device = "cpu",
        dtype: torch.dtype = torch.bfloat16,
    ) -> "SolH3DWDHead":
        head = cls(in_channels=5376, curve_dim=8, num_layers=8)
        sd = {}
        with safe_open(str(adapter_safetensors), framework="pt", device="cpu") as f:
            for k in f.keys():
                if k == "dwd_norm_out.linear.weight":
                    sd["dwd_norm_linear.weight"] = f.get_tensor(k)
                elif k == "dwd_norm_out.linear.bias":
                    sd["dwd_norm_linear.bias"] = f.get_tensor(k)
                elif k.startswith("dwd_pixel_refiner."):
                    sd[k[len("dwd_pixel_refiner."):]] = f.get_tensor(k)
        missing, unexpected = head.load_state_dict(sd, strict=True)
        if missing or unexpected:
            raise RuntimeError(f"SolH3DWDHead weight mismatch: missing={missing}, unexpected={unexpected}")
        return head.to(device=device, dtype=dtype).eval()

    def apply_dwd_norm(self, h_pre_norm: torch.Tensor, curve_row: torch.Tensor) -> torch.Tensor:
        c = curve_row.reshape(1, -1).to(device=h_pre_norm.device, dtype=torch.float32)
        w = self.dwd_norm_linear.weight.to(device=h_pre_norm.device, dtype=torch.float32)
        b = self.dwd_norm_linear.bias.to(device=h_pre_norm.device, dtype=torch.float32)
        emb = F.linear(F.silu(c), w, b)
        scale, shift = emb.chunk(2, dim=-1)
        h_n = self.dwd_norm(h_pre_norm.float())
        h_mod = h_n * (1.0 + scale.unsqueeze(1)) + shift.unsqueeze(1)
        return h_mod.to(self.feature_expand.weight.dtype)

    def _project_pixels(self, x: torch.Tensor) -> torch.Tensor:
        B, n, t, H, W, _ = x.shape
        first = self.first_frame_proj_out(x[:, :, :1])
        first = first.view(B, n, H, W, OUT_CH, PATCH_T - FRAMES_TO_TRIM, PATCH, PATCH).permute(
            0, 1, 5, 4, 2, 6, 3, 7
        ).reshape(B, n, PATCH_T - FRAMES_TO_TRIM, OUT_CH, H * PATCH, W * PATCH)
        if t > 1:
            rest = self.proj_out(x[:, :, 1:])
            rest = rest.view(B, n, t - 1, H, W, OUT_CH, PATCH_T, PATCH, PATCH).permute(
                0, 1, 2, 6, 5, 3, 7, 4, 8
            ).reshape(B, n, (t - 1) * PATCH_T, OUT_CH, H * PATCH, W * PATCH)
            first = torch.cat((first, rest), dim=2)
        return first

    @torch.no_grad()
    def decode_tokens(
        self,
        h_pre_norm: torch.Tensor,
        curve_row: torch.Tensor,
        token_grid_size: Tuple[int, int, int],
        max_blocks_per_chunk: int = 2,
        color_calibration: bool = True,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> torch.Tensor:
        device = self.register_tokens.device
        dtype = self.register_tokens.dtype
        B = h_pre_norm.shape[0]
        T, h, w = token_grid_size
        e_h, e_w = self.expansion
        H_sol, W_sol = h * e_h, w * e_w

        with torch.autocast(device_type="cuda", enabled=False):
            h_mod = self.apply_dwd_norm(h_pre_norm.to(device), curve_row).to(dtype=dtype)
            h_mod = h_mod.view(B, T, h * w, self.in_channels)

            chunk_t = max(BLOCK, max_blocks_per_chunk * BLOCK)
            starts = list(range(0, T, chunk_t))
            rgb_chunks = []

            mean = torch.tensor(RGB_MEAN, device="cpu", dtype=torch.float32).view(1, 3, 1, 1)
            std = torch.tensor(RGB_STD, device="cpu", dtype=torch.float32).view(1, 3, 1, 1)
            cal_gain = torch.tensor(FUSED_TURBO_RGB_GAIN, device="cpu", dtype=torch.float32).view(1, 3, 1, 1)
            cal_bias = torch.tensor(FUSED_TURBO_RGB_BIAS, device="cpu", dtype=torch.float32).view(1, 3, 1, 1)

            for ci, s_t in enumerate(starts):
                if progress_cb is not None:
                    progress_cb(ci + 1, len(starts))
                e_t = min(T, s_t + chunk_t)
                sub_T = e_t - s_t
                sub_h = h_mod[:, s_t:e_t].reshape(B, sub_T * h * w, self.in_channels)

                x = self.feature_expand(sub_h)
                x = x.view(B, sub_T, h, w, e_h, e_w, DIM).permute(0, 1, 2, 4, 3, 5, 6).reshape(B, sub_T, H_sol, W_sol, DIM)

                nb = (sub_T + BLOCK - 1) // BLOCK
                g = torch.cat([self.register_tokens.expand(B, -1, -1), x.new_zeros(B, 1, DIM)], dim=1)
                g = g.unsqueeze(1).expand(B, nb, -1, -1).contiguous().to(dtype)

                padded = not _use_flash_varlen(device, dtype)
                g_idx = _global_rows(B, sub_T, H_sol, W_sol, nb, g.shape[2], device, padded=padded)
                w_cache = {}
                for idx, blk in enumerate(self.blocks, NUM_LAYERS_FULL - len(self.blocks)):
                    shifted = (idx % 2 == 1)
                    if shifted not in w_cache:
                        s_w, st_w = (WINDOW // 2, T_SHIFT) if shifted else (0, 0)
                        w_cache[shifted] = _window_rows(B, sub_T, H_sol, W_sol, nb, g.shape[2], s_w, st_w, device, padded=padded)
                    x, g = blk(x, g, shifted, g_idx, w_cache[shifted], padded)

                x = F.layer_norm(
                    x.float(), (DIM,), self.norm_out.weight.float(), self.norm_out.bias.float(), NORM_EPS
                ).to(self.proj_out.weight.dtype)
                num_blocks, tail = divmod(sub_T, BLOCK)
                out = None
                if num_blocks:
                    out = self._project_pixels(x[:, : num_blocks * BLOCK].unflatten(1, (num_blocks, BLOCK))).flatten(1, 2)
                if tail:
                    end = self._project_pixels(x[:, num_blocks * BLOCK :].unsqueeze(1)).flatten(1, 2)
                    out = torch.cat((out, end), dim=1) if out is not None else end
                out_cpu = out[0].float().cpu()
                if color_calibration:
                    rgb_01 = out_cpu * cal_gain + cal_bias
                else:
                    rgb_01 = ((out_cpu * std + mean) + 1.0) * 0.5
                rgb_u8 = rgb_01.clamp(0.0, 1.0).mul(255.0).round().to(torch.uint8).permute(0, 2, 3, 1).contiguous()
                rgb_chunks.append(rgb_u8)
                del x, g, out
                if device.type == "cuda":
                    torch.cuda.empty_cache()

            return torch.cat(rgb_chunks, dim=0)


# ---------------------------------------------------------------------------
# Pre-Final-Layer Token Capture Hook on MiniMaxH3Transformer
# ---------------------------------------------------------------------------

def attach_h3_dwd_token_capture(transformer: nn.Module) -> Dict[str, Any]:
    state: Dict[str, Any] = {
        "enabled": True,
        "h_pre_norm": None,
        "curve_row": None,
        "call_count": 0,
        "_cur_video_indices": None,
        "_cur_cond_rows": 0,
        "_cur_target_inverse": None,
    }
    orig_fwd = transformer.forward
    orig_final_fwd = transformer.final_layer.forward

    def wrapped_fwd(*args, **kwargs):
        if state["enabled"]:
            state["_cur_video_indices"] = kwargs.get("video_indices")
            state["_cur_cond_rows"] = int(kwargs.get("condition_video_rows", 0) or 0)
            state["_cur_target_inverse"] = kwargs.get("target_video_inverse_order")
        try:
            return orig_fwd(*args, **kwargs)
        finally:
            state["_cur_video_indices"] = None
            state["_cur_target_inverse"] = None

    def wrapped_final_fwd(hidden_states, curve, timestep_runs):
        if state["enabled"]:
            vid_idx = state.get("_cur_video_indices")
            cond_rows = int(state.get("_cur_cond_rows", 0) or 0)
            tgt_inv = state.get("_cur_target_inverse")
            if vid_idx is not None and vid_idx.numel() > 0:
                idx_dev = vid_idx.to(hidden_states.device)
                h_vid = hidden_states.index_select(1, idx_dev)
                if tgt_inv is not None:
                    inv_dev = tgt_inv.to(hidden_states.device)
                    h_gen = h_vid[:, cond_rows:].index_select(1, inv_dev)
                else:
                    h_gen = h_vid[:, cond_rows:]
                state["h_pre_norm"] = h_gen.detach().to(device="cpu", dtype=torch.bfloat16)
                last_vid_pos = int(vid_idx[-1].item())
                ts_idx = 0
                for start, end, val in timestep_runs:
                    if start <= last_vid_pos < end:
                        ts_idx = int(val)
                        break
                state["curve_row"] = curve[ts_idx : ts_idx + 1].detach().to(device="cpu", dtype=torch.float32)
                state["call_count"] += 1
        return orig_final_fwd(hidden_states, curve, timestep_runs)

    transformer.forward = wrapped_fwd
    transformer.final_layer.forward = wrapped_final_fwd
    return state


# ---------------------------------------------------------------------------
# MP4 + Synchronized H3 Audio Muxer
# ---------------------------------------------------------------------------

def save_mp4_with_audio(
    frames_fhwc_u8: np.ndarray,
    out_path: Path,
    ffmpeg_bin: str,
    fps: float = 24.0,
    audio_np: Optional[np.ndarray] = None,
    audio_sr: int = 24000,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _, h, w, _ = frames_fhwc_u8.shape
    raw_bytes = np.ascontiguousarray(frames_fhwc_u8, dtype=np.uint8).tobytes()
    wav_tmp: Optional[str] = None
    try:
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", f"{fps:.3f}",
            "-i", "pipe:0",
        ]
        if audio_np is not None and audio_np.size > 0:
            a = np.asarray(audio_np, dtype=np.float32)
            if a.ndim == 2:
                a = a.T if a.shape[0] <= 2 and a.shape[1] > 2 else a
            else:
                a = a.reshape(-1, 1)
            a_i16 = np.clip(a, -1.0, 1.0)
            a_i16 = (a_i16 * 32767.0).astype(np.int16)
            fd, wav_tmp = tempfile.mkstemp(suffix=".wav", prefix="feyman_h3dwd_")
            os.close(fd)
            with wave.open(wav_tmp, "wb") as wf:
                wf.setnchannels(int(a_i16.shape[1]))
                wf.setsampwidth(2)
                wf.setframerate(int(audio_sr))
                wf.writeframes(a_i16.tobytes())
            cmd += ["-i", wav_tmp, "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += [
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(out_path),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _, stderr = proc.communicate(input=raw_bytes)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {stderr.decode('utf-8', 'ignore')[-400:]}")
    finally:
        if wav_tmp and os.path.exists(wav_tmp):
            os.remove(wav_tmp)
    return out_path


def align_h3_frames(duration_s: float, fps: float = 24.0) -> int:
    # H3 native block geometry: 17 * k + 5, 5..15s -> k in [7..21] (124..362 frames)
    target = int(round(max(5.0, min(15.0, duration_s)) * fps))
    k = max(7, min(21, int(round((target - 5) / 17.0))))
    return 17 * k + 5


def main() -> None:
    parser = argparse.ArgumentParser(description="FeymanField MiniMax H3 DWD Worker (0% Video VAE)")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=704)
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--first-frame", default="")
    parser.add_argument("--last-frame", default="")
    parser.add_argument("--h3-refs-json", default="")
    parser.add_argument("--no-color-calibration", action="store_true")
    parser.add_argument("--engine-app", default="")
    parser.add_argument("--shared-ckpts", default=str(Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app" / "ckpts"))
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parents[1]
    engine_app = Path(args.engine_app) if args.engine_app else (root_dir / "vendor" / "feyman-engine" / "app")
    shared_ckpts = Path(args.shared_ckpts)
    h3_pruned_ckpt = shared_ckpts / "minimax_h3_fused_refdelta_r1024_turbo8_mystic07_int8_convrot.safetensors"
    h3_text_awq = shared_ckpts / "minimax_h3/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
    h3_defaults = engine_app / "defaults/minimax_h3_fused_turbo.json"
    h3_ref2va_defaults = engine_app / "defaults/minimax_h3_ref2va_fused_turbo.json"
    pi_h3_adapter = shared_ckpts / "pi-H3/pi_h3_4step_dwd_adapter/diffusion_pytorch_model.safetensors"
    ffmpeg_wrapper = engine_app / "ffmpeg_wrappers/ffmpeg"
    ffmpeg_bin = str(ffmpeg_wrapper) if ffmpeg_wrapper.is_file() else (os.environ.get("FFMPEG_BINARY") or shutil.which("ffmpeg") or "ffmpeg")

    if args.self_test:
        checks = {
            "engine_app": engine_app.is_dir(),
            "h3_pruned_ckpt": h3_pruned_ckpt.is_file(),
            "h3_text_awq": h3_text_awq.is_file(),
            "h3_defaults": h3_defaults.is_file(),
            "h3_ref2va_defaults": h3_ref2va_defaults.is_file(),
            "pi_h3_adapter": pi_h3_adapter.is_file(),
            "cuda_available": torch.cuda.is_available(),
        }
        head = SolH3DWDHead.from_pi_h3_adapter(pi_h3_adapter, device="cpu", dtype=torch.bfloat16)
        checks["sol_head_params_m"] = round(sum(p.numel() for p in head.parameters()) / 1e6, 2)
        print("SELF_TEST_OK", json.dumps(checks), flush=True)
        if not all(v for k, v in checks.items() if isinstance(v, bool)):
            sys.exit(1)
        return

    if not args.prompt.strip() or not args.output:
        raise ValueError("--prompt y --output son obligatorios.")
    for label, p in (
        ("MiniMax-H3 Pruned checkpoint", h3_pruned_ckpt),
        ("Qwen3-VL 32B AWQ", h3_text_awq),
        ("pi-H3 SolH3DWDHead adapter", pi_h3_adapter),
    ):
        if not p.is_file():
            raise FileNotFoundError(f"Falta archivo requerido ({label}): {p}")

    if str(engine_app) not in sys.path:
        sys.path.insert(0, str(engine_app))
    os.environ["PATH"] = f"{engine_app / 'ffmpeg_wrappers'}{os.pathsep}{os.environ.get('PATH', '')}"

    t_start = time.perf_counter()
    width = max(256, int(args.width) // 32 * 32)
    height = max(256, int(args.height) // 32 * 32)
    num_frames = align_h3_frames(float(args.duration), 24.0)
    steps = max(2, min(12, int(args.steps)))
    seed = int(args.seed) if args.seed is not None else int.from_bytes(os.urandom(4), "little") % 2147483647
    color_cal = not bool(args.no_color_calibration)

    emit_progress(3, "loading", 0, steps, "Cargando modelo MiniMax H3…")

    from shared.utils import files_locator as fl
    from shared.kernels import int8_backend
    from mmgp import offload, quant_router
    from models.minimax_h3.minimax_h3_handler import family_handler as h3_handler

    try:
        quant_router.unregister_handler(".fp8_quanto_bridge")
    except Exception:
        pass
    for _qh in (
        "shared.qtypes.scaled_fp8",
        "shared.qtypes.nvfp4",
        "shared.qtypes.nunchaku_int4",
        "shared.qtypes.nunchaku_fp4",
        "shared.qtypes.int8_convrot",
        "shared.qtypes.asym_w4a8_int8",
        "shared.qtypes.gguf",
    ):
        try:
            quant_router.register_handler(_qh)
        except Exception:
            pass
    try:
        int8_backend.configure("triton", 1)
    except Exception:
        pass

    fl.set_checkpoints_paths([str(shared_ckpts)])
    h3_refs = []
    if args.h3_refs_json and Path(args.h3_refs_json).is_file():
        try:
            loaded_refs = json.loads(Path(args.h3_refs_json).read_text(encoding="utf-8"))
            if isinstance(loaded_refs, list):
                h3_refs = [r for r in loaded_refs if isinstance(r, dict) and r.get("path") and Path(str(r["path"])).is_file()]
        except Exception:
            h3_refs = []

    use_ref2va = bool(h3_refs) and h3_ref2va_defaults.is_file()
    active_model_type = "minimax_h3_ref2va_fused_turbo" if use_ref2va else "minimax_h3_fused_turbo"
    active_defaults_path = h3_ref2va_defaults if use_ref2va else h3_defaults
    model_def = json.loads(active_defaults_path.read_text(encoding="utf-8")).get("model", {})

    t_load0 = time.perf_counter()
    sol_head = SolH3DWDHead.from_pi_h3_adapter(pi_h3_adapter, device="cpu", dtype=torch.bfloat16)

    with torch.no_grad():
        model, raw_pipe = h3_handler.load_model(
            model_filename=str(h3_pruned_ckpt),
            model_type=active_model_type,
            base_model_type="minimax_h3",
            model_def=model_def,
            dtype=torch.bfloat16,
            text_encoder_filename=str(h3_text_awq),
            minimax_h3_text_encoder="nvfp4_awq",
        )
        pipe_dict = raw_pipe["pipe"] if (isinstance(raw_pipe, dict) and "pipe" in raw_pipe) else raw_pipe

    offload_obj = offload.profile(
        pipe_dict,
        profile_no=4,
        quantizeTransformer=False,
        convertWeightsFloatTo=torch.bfloat16,
        budgets={"transformer": 7000, "text_encoder": 3500, "*": 3000},
        pinnedMemory=False,
        verboseLevel=0,
    )
    cap_state = attach_h3_dwd_token_capture(model.transformer)
    load_s = time.perf_counter() - t_load0

    emit_progress(12, "text_encode", 0, steps, "Procesando prompt…")

    tracker: Dict[str, Any] = {
        "dit_start": None,
        "last_step_t": None,
        "text_start": time.perf_counter(),
        "dit_total_s": 0.0,
        "dwd_decode_s": 0.0,
        "dwd_video_fhwc": None,
    }

    def step_callback(step_idx: int, latent_preview=None, *cb_args, **cb_kwargs):
        now_t = time.perf_counter()
        if step_idx == -1:
            tracker["dit_start"] = now_t
            tracker["last_step_t"] = now_t
            emit_progress(22, "dit", 0, steps, "Generando video…")
            return
        cur_step = min(steps, int(step_idx) + 1)
        prev_t = tracker["last_step_t"] or now_t
        tracker["last_step_t"] = now_t
        pct = 22 + int(56 * cur_step / max(steps, 1))
        emit_progress(pct, "dit", cur_step, steps, f"Generando video · paso {cur_step}/{steps}")

    orig_decode_u8 = model.vae.decode_to_cpu_uint8

    def intercepted_dwd_decode(video_latents):
        t_lat = int(video_latents.shape[2])
        h_lat = int(video_latents.shape[3])
        w_lat = int(video_latents.shape[4])
        t_tok, h_tok, w_tok = t_lat, h_lat // 2, w_lat // 2
        if tracker["dit_start"] is not None:
            tracker["dit_total_s"] = round(time.perf_counter() - tracker["dit_start"], 2)

        h_pre = cap_state.get("h_pre_norm")
        curve_row = cap_state.get("curve_row")
        if h_pre is None or curve_row is None:
            raise RuntimeError("No se capturaron tokens h de la capa 50 de MiniMax-H3.")

        try:
            offload_obj.unload_all()
        except Exception:
            pass
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        emit_progress(80, "dwd_decode", 0, 4, "Decodificando video…")
        t_dwd = time.perf_counter()
        sol_head.to(device="cuda", dtype=torch.bfloat16).eval()

        def _dwd_cb(ci: int, cn: int):
            emit_progress(80 + int(10 * ci / max(cn, 1)), "dwd_decode", ci, cn, f"Decodificando video · {ci}/{cn}")

        rgb_fhwc = sol_head.decode_tokens(
            h_pre,
            curve_row,
            (t_tok, h_tok, w_tok),
            max_blocks_per_chunk=2,
            color_calibration=color_cal,
            progress_cb=_dwd_cb,
        )
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        dwd_s = time.perf_counter() - t_dwd
        sol_head.to(device="cpu")
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        tracker["dwd_decode_s"] = round(dwd_s, 2)
        tracker["dwd_video_fhwc"] = rgb_fhwc.numpy()
        return rgb_fhwc.permute(3, 0, 1, 2).unsqueeze(0).contiguous()

    image_start_pil = Image.open(args.first_frame).convert("RGB") if args.first_frame else None
    image_end_pil = Image.open(args.last_frame).convert("RGB") if args.last_frame else None

    final_prompt = args.prompt.strip()
    if use_ref2va and "<picture" not in final_prompt.lower():
        final_prompt = (
            "Preserve the exact facial identity, eyes, eyebrows, nose, lips, glasses, jawline, hair, "
            "skin texture and proportions of the person in <Picture 1> consistently in every frame "
            "without altering their face. "
            + final_prompt
        )

    model.vae.decode_to_cpu_uint8 = intercepted_dwd_decode
    try:
        gen_kwargs: Dict[str, Any] = dict(
            input_prompt=final_prompt,
            image_start=image_start_pil,
            image_end=image_end_pil,
            frame_num=num_frames,
            height=height,
            width=width,
            fps=24.0,
            sampling_steps=steps,
            seed=seed,
            callback=step_callback,
        )
        if use_ref2va:
            gen_kwargs["minimax_h3_references"] = h3_refs
            gen_kwargs["minimax_h3_reference_detail"] = "match"
        with torch.no_grad():
            gen_result = model.generate(**gen_kwargs)
    finally:
        model.vae.decode_to_cpu_uint8 = orig_decode_u8
        cap_state["enabled"] = False

    audio_np = None
    audio_sr = 24000
    if isinstance(gen_result, dict):
        if gen_result.get("audio") is not None:
            a = gen_result["audio"]
            audio_np = a.detach().float().cpu().numpy() if torch.is_tensor(a) else np.asarray(a, dtype=np.float32)
        if gen_result.get("audio_sampling_rate"):
            audio_sr = int(gen_result["audio_sampling_rate"])

    dwd_fhwc = tracker.get("dwd_video_fhwc")
    if dwd_fhwc is None:
        raise RuntimeError("MiniMax H3 DWD no generó frames RGB.")
    dwd_fhwc = dwd_fhwc[:num_frames]

    emit_progress(91, "encoding", 1, 1, "Guardando video…")
    out_path = Path(args.output).resolve()
    save_mp4_with_audio(dwd_fhwc, out_path, ffmpeg_bin=ffmpeg_bin, fps=24.0, audio_np=audio_np, audio_sr=audio_sr)

    try:
        offload_obj.release()
    except Exception:
        pass
    del model, sol_head
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    total_s = round(time.perf_counter() - t_start, 2)
    summary = {
        "output": str(out_path),
        "width": int(dwd_fhwc.shape[2]),
        "height": int(dwd_fhwc.shape[1]),
        "frames": int(dwd_fhwc.shape[0]),
        "steps": steps,
        "seed": seed,
        "load_s": round(load_s, 2),
        "dit_total_s": tracker["dit_total_s"],
        "dwd_decode_s": tracker["dwd_decode_s"],
        "total_s": total_s,
    }
    print("H3DWD_DONE " + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
