"""
LTX DWD — "Decoding Without a Decoder" for LTX-Video 2.3 / 2.5.

Idea
====
The VAE decoder is a FIXED cost: it runs once per clip and does not get cheaper
when you drop the number of denoising steps. With distilled/turbo denoisers the
decode becomes the dominant term. DWD amortises that cost inside the DiT forward
by decoding the transformer's LAST-LAYER hidden states (`video_out.x`,
[B, T_video, inner_dim]) straight to pixel space, in parallel with the native
`proj_out` head.

Geometry (LTX-2.5, configs/ltx2_25_22b_config.json)
===================================================
    transformer:  num_attention_heads=32, attention_head_dim=128 -> inner_dim=4096
                  num_layers=48, in_channels=out_channels=128
    vae latent:   [B, 128, F', H', W']
    pixels:       [B, 3, F, H, W]   with  F = 8*(F'-1)+1,  H = 32*H',  W = 32*W'
    tokens:       video_out.x = [B, F'*H'*W', 4096]

The head below mirrors the native VAE decoder trunk exactly (same up-block
sequence, same channel ladder 1024->512->256->128, same final patch_size=4
depth-to-space), but injects the DiT tokens as its primary input and the
denoised latent as an optional skip. Trained end-to-end against the native
VAE-decoded pixels, it replaces `vae_decode_video_to_tensor`.

Anchors (all verified against the local engine source)
======================================================
    LTXModel.forward            -> video_out.x  (last-layer hidden states)
    _process_output             -> norm_out -> scale_shift -> proj_out -> vx
    VideoDecoder.forward        -> per_channel_statistics.un_normalize(sample)
    DepthToSpaceUpsample        -> stride upsampling + channel reduction
    UNetMidBlock3D / ResnetBlock3D / PixelNorm / patchify / unpatchify
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import torch
from torch import nn
import torch.nn.functional as F

from .ltx_core.model.common.normalization import PixelNorm
from .ltx_core.model.video_vae.convolution import make_conv_nd
from .ltx_core.model.video_vae.enums import NormLayerType, PaddingModeType
from .ltx_core.model.video_vae.ops import PerChannelStatistics, patchify, unpatchify
from .ltx_core.model.video_vae.resnet import ResnetBlock3D, UNetMidBlock3D
from .ltx_core.model.video_vae.sampling import DepthToSpaceUpsample
from .ltx_core.types import VIDEO_SCALE_FACTORS, VideoLatentShape, VideoPixelShape


# --------------------------------------------------------------------------------------
# VAE decoder trunk, already in DECODER order (latent -> pixel).
# The native VideoDecoder iterates reversed(decoder_blocks); config decoder_blocks are:
#   res_x(4), compress_space(m2), res_x(6), compress_time(m2), res_x(4),
#   compress_all(m1), res_x(2), compress_all(m2), res_x(2)
# Reversed => the sequence below. feature_channels starts at base_channels*8 = 1024.
# --------------------------------------------------------------------------------------
DWD_UP_BLOCKS: List[Tuple[str, Dict[str, Any]]] = [
    ("res_x", {"num_layers": 2}),
    ("compress_all", {"multiplier": 2}),
    ("res_x", {"num_layers": 2}),
    ("compress_all", {"multiplier": 1}),
    ("res_x", {"num_layers": 4}),
    ("compress_time", {"multiplier": 2}),
    ("res_x", {"num_layers": 6}),
    ("compress_space", {"multiplier": 2}),
    ("res_x", {"num_layers": 4}),
]


def latent_shape_from_pixel(pixel_shape: VideoPixelShape, latent_channels: int = 128) -> VideoLatentShape:
    """(F, H, W) pixels -> (F', H', W') latent grid using the 8/32/32 scale factors."""
    sf = VIDEO_SCALE_FACTORS  # time=8, width=32, height=32
    frames = (pixel_shape.frames - 1) // sf.time + 1
    height = pixel_shape.height // sf.width
    width = pixel_shape.width // sf.height
    return VideoLatentShape(
        batch=pixel_shape.batch, channels=latent_channels,
        frames=frames, height=height, width=width,
    )


class LTXDWDHead(nn.Module):
    """Decodes DiT last-layer tokens (+ optional denoised latent) directly to pixels.

    Forward contract
    ----------------
    tokens : [B, T_video, inner_dim]        video_out.x, T_video = F'*H'*W'
    latent : [B, latent_channels, F', H', W']  denoised latent (optional skip)
    returns: [B, 3, F, H, W]                F = 8*(F'-1)+1, H = 32*H', W = 32*W'

    Parameters
    ----------
    inner_dim        : DiT hidden width (4096 for LTX-2.5).
    latent_channels  : VAE latent channels (128).
    base_channels    : trunk base width; feature_channels = base_channels * 8 (1024).
    patch_size       : final depth-to-space factor (4 -> 4x spatial expansion).
    use_latent_skip  : concat the denoised latent with the token grid.
    trunk_scale      : <1.0 shrinks the whole trunk for a cheaper head.
    denorm_latent    : apply PerChannelStatistics.un_normalize to the latent skip.
    """

    def __init__(
        self,
        inner_dim: int = 4096,
        latent_channels: int = 128,
        base_channels: int = 128,
        patch_size: int = 4,
        use_latent_skip: bool = True,
        trunk_scale: float = 1.0,
        denorm_latent: bool = False,
        norm_num_groups: int = 32,
        causal: bool = False,
    ):
        super().__init__()
        self.inner_dim = inner_dim
        self.latent_channels = latent_channels
        self.patch_size = patch_size
        self.use_latent_skip = use_latent_skip
        self.denorm_latent = denorm_latent
        self.causal = causal
        self._norm_num_groups = norm_num_groups

        feature_channels = int(base_channels * 8 * trunk_scale)
        out_channels = 3 * patch_size ** 2  # 3 (RGB) * patch_size^2, matches VideoDecoder

        # Per-voxel projection of the token grid (+ latent skip) into the trunk.
        # causal=True (as in the native VideoDecoder) so spatial/temporal padding
        # modes need not match; self.causal still governs the forward-time padding.
        in_ch = inner_dim + (latent_channels if use_latent_skip else 0)
        self.token_in = make_conv_nd(
            dims=3, in_channels=in_ch, out_channels=feature_channels,
            kernel_size=1, stride=1, padding=0, causal=True,
            spatial_padding_mode=PaddingModeType.REFLECT,
        )

        # Denormalise the latent skip the same way the native decoder does.
        self.per_channel_statistics = PerChannelStatistics(latent_channels=latent_channels)

        # Up-block ladder mirroring the native VAE decoder trunk.
        self.up_blocks = nn.ModuleList()
        ch = feature_channels
        for block_name, block_config in DWD_UP_BLOCKS:
            if block_name == "res_x":
                block = UNetMidBlock3D(
                    dims=3, in_channels=ch, num_layers=block_config["num_layers"],
                    resnet_eps=1e-6, resnet_groups=norm_num_groups,
                    norm_layer=NormLayerType.PIXEL_NORM,
                    inject_noise=block_config.get("inject_noise", False),
                    timestep_conditioning=False,
                    spatial_padding_mode=PaddingModeType.REFLECT,
                )
            elif block_name == "compress_time":
                mult = block_config.get("multiplier", 1)
                block = DepthToSpaceUpsample(
                    dims=3, in_channels=ch, stride=(2, 1, 1),
                    out_channels_reduction_factor=mult,
                    spatial_padding_mode=PaddingModeType.REFLECT,
                )
                ch = ch // mult
            elif block_name == "compress_space":
                mult = block_config.get("multiplier", 1)
                block = DepthToSpaceUpsample(
                    dims=3, in_channels=ch, stride=(1, 2, 2),
                    out_channels_reduction_factor=mult,
                    spatial_padding_mode=PaddingModeType.REFLECT,
                )
                ch = ch // mult
            elif block_name == "compress_all":
                mult = block_config.get("multiplier", 1)
                block = DepthToSpaceUpsample(
                    dims=3, in_channels=ch, stride=(2, 2, 2),
                    residual=block_config.get("residual", False),
                    out_channels_reduction_factor=mult,
                    spatial_padding_mode=PaddingModeType.REFLECT,
                )
                ch = ch // mult
            else:
                raise ValueError(f"unknown up-block: {block_name}")
            self.up_blocks.append(block)

        self.conv_norm_out = PixelNorm()
        self.conv_act = nn.SiLU()
        self.conv_out = make_conv_nd(
            dims=3, in_channels=ch, out_channels=out_channels,
            kernel_size=3, padding=1, causal=True,
            spatial_padding_mode=PaddingModeType.REFLECT,
        )

    # ----------------------------------------------------------------------------------
    def forward(
        self,
        tokens: torch.Tensor,
        latent: Optional[torch.Tensor] = None,
        latent_shape: Optional[Tuple[int, int, int]] = None,
        generator: Optional[torch.Generator] = None,
    ) -> torch.Tensor:
        """
        tokens      : [B, T_video, inner_dim]
        latent      : [B, latent_channels, F', H', W']  (required if use_latent_skip)
        latent_shape: (F', H', W'). Inferred from `latent` when omitted.
        returns     : pixels [B, 3, F, H, W]
        """
        if tokens.dim() != 3:
            raise ValueError(f"tokens must be [B, T, D], got {tuple(tokens.shape)}")
        b = tokens.shape[0]

        if latent_shape is None:
            if latent is None:
                raise ValueError("latent_shape is required when latent is None")
            latent_shape = (latent.shape[2], latent.shape[3], latent.shape[4])
        f_p, h_p, w_p = int(latent_shape[0]), int(latent_shape[1]), int(latent_shape[2])

        t_video = f_p * h_p * w_p
        if tokens.shape[1] != t_video:
            raise ValueError(
                f"token count {tokens.shape[1]} != F'*H'*W' = {t_video} "
                f"(latent_shape={latent_shape})"
            )

        # tokens [B, T, D] -> [B, D, F', H', W']  (patchify order is frame-major)
        x = tokens.view(b, f_p, h_p, w_p, self.inner_dim).permute(0, 4, 1, 2, 3).contiguous()

        if self.use_latent_skip:
            if latent is None:
                raise ValueError("latent is required when use_latent_skip=True")
            if latent.dim() != 5:
                raise ValueError(f"latent must be [B, C, F', H', W'], got {tuple(latent.shape)}")
            if self.denorm_latent:
                latent = self.per_channel_statistics.un_normalize(latent)
            x = torch.cat([x, latent], dim=1)

        x = self.token_in(x, causal=self.causal)

        for up_block in self.up_blocks:
            if isinstance(up_block, UNetMidBlock3D):
                x = up_block(x, causal=self.causal, timestep=None, generator=generator)
            elif isinstance(up_block, ResnetBlock3D):
                x = up_block(x, causal=self.causal, generator=generator)
            else:
                x = up_block(x, causal=self.causal)

        x = self.conv_norm_out(x)
        x = self.conv_act(x)
        x = self.conv_out(x, causal=self.causal)
        x = unpatchify(x, patch_size_hw=self.patch_size, patch_size_t=1)
        return x

    # ----------------------------------------------------------------------------------
    @classmethod
    def from_vae_config(cls, vae_cfg: Dict[str, Any], inner_dim: int = 4096, **overrides) -> "LTXDWDHead":
        """Build the head from the `vae` section of configs/ltx2_25_22b_config.json."""
        kwargs = dict(
            inner_dim=inner_dim,
            latent_channels=int(vae_cfg.get("latent_channels", 128)),
            base_channels=int(vae_cfg.get("decoder_base_channels", 128)),
            patch_size=int(vae_cfg.get("patch_size", 4)),
        )
        kwargs.update(overrides)
        return cls(**kwargs)

    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())


# --------------------------------------------------------------------------------------
# Token capture hook
# --------------------------------------------------------------------------------------
def attach_dwd_capture(model: nn.Module) -> None:
    """Wrap LTXModel.forward so the last-layer video tokens are stashed on the model.

    After a denoise loop, ``model.dwd_last_tokens`` holds the video_out.x of the
    FINAL forward call ([B, T_video, inner_dim]) and ``model.dwd_last_embedded_timestep``
    the matching embedded timestep. Idempotent.
    """
    if getattr(model, "_dwd_capture_attached", False):
        return
    original_forward = model.forward

    def forward_with_capture(video, audio, perturbations):
        out = original_forward(video, audio, perturbations)
        # LTXModel.forward returns (video_out, audio_out). video_out is a
        # TransformerArgs whose .x is the last-layer hidden state [B, T, inner_dim].
        try:
            video_out = out[0]
            if video_out is not None and hasattr(video_out, "x"):
                model.dwd_last_tokens = video_out.x.detach()
                if hasattr(video_out, "embedded_timestep"):
                    model.dwd_last_embedded_timestep = video_out.embedded_timestep.detach()
        except Exception:
            pass
        return out

    model.forward = forward_with_capture
    model._dwd_capture_attached = True


# --------------------------------------------------------------------------------------
# Inference helper: run the DWD head on a finished latent state
# --------------------------------------------------------------------------------------
@torch.inference_mode()
def decode_with_dwd(
    dwd_head: LTXDWDHead,
    model: nn.Module,
    video_state,
    pixel_shape: VideoPixelShape,
    generator: Optional[torch.Generator] = None,
) -> torch.Tensor:
    """Decode a finished (unpatchified) video_state with the DWD head.

    video_state.latent is [B, 128, F', H', W']; model.dwd_last_tokens is
    [B, T_video, inner_dim] from the final denoise step. Returns pixels
    [B, 3, F, H, W] in [-1, 1] (same convention as VideoDecoder.forward).
    """
    tokens = getattr(model, "dwd_last_tokens", None)
    if tokens is None:
        raise RuntimeError(
            "model.dwd_last_tokens is empty — call attach_dwd_capture(model) and run "
            "the denoise loop before decode_with_dwd()."
        )
    latent = video_state.latent
    latent_shape = latent_shape_from_pixel(pixel_shape, latent_channels=latent.shape[1])
    # T_video from the latent grid; trim/pad tokens if conditioning tokens changed length.
    expected_t = latent_shape.frames * latent_shape.height * latent_shape.width
    if tokens.shape[1] > expected_t:
        tokens = tokens[:, :expected_t]
    elif tokens.shape[1] < expected_t:
        pad = expected_t - tokens.shape[1]
        tokens = torch.cat([tokens, tokens[:, -1:].expand(-1, pad, -1)], dim=1)
    return dwd_head(tokens, latent=latent, latent_shape=(latent_shape.frames, latent_shape.height, latent_shape.width), generator=generator)


# --------------------------------------------------------------------------------------
# Training utilities
# --------------------------------------------------------------------------------------
def dwd_pixel_loss(
    pred: torch.Tensor,
    target: torch.Tensor,
    lpips_criterion: Optional[nn.Module] = None,
    lambda_lpips: float = 1.0,
) -> Tuple[torch.Tensor, Dict[str, float]]:
    """L1 + optional LPIPS between predicted and target pixels (both [B,3,F,H,W] in [-1,1])."""
    l1 = F.l1_loss(pred, target)
    losses = {"l1": float(l1.item())}
    total = l1
    if lpips_criterion is not None and lambda_lpips > 0:
        # LPIPS expects [-1,1] RGB; apply per-frame on a subsampled grid to save VRAM.
        step = max(1, pred.shape[2] // 8)
        p = pred[:, :, ::step].contiguous()
        t = target[:, :, ::step].contiguous()
        lp = lpips_criterion(p, t).mean()
        total = total + lambda_lpips * lp
        losses["lpips"] = float(lp.item())
    losses["total"] = float(total.item())
    return total, losses


def copy_vae_latent_statistics(dwd_head: LTXDWDHead, vae_decoder: nn.Module) -> None:
    """Copy PerChannelStatistics buffers from a native VideoDecoder into the head."""
    src = getattr(vae_decoder, "per_channel_statistics", None)
    if src is None:
        return
    with torch.no_grad():
        dwd_head.per_channel_statistics.get_buffer("std-of-means").copy_(src.get_buffer("std-of-means"))
        dwd_head.per_channel_statistics.get_buffer("mean-of-means").copy_(src.get_buffer("mean-of-means"))


def save_dwd_checkpoint(dwd_head: LTXDWDHead, path: str, extra: Optional[Dict[str, Any]] = None) -> None:
    """Persist the head weights (+ optional metadata) as a safetensors file."""
    from safetensors.torch import save_file

    state = {k: v.detach().cpu().contiguous() for k, v in dwd_head.state_dict().items()}
    if extra:
        for k, v in extra.items():
            state[f"__meta__::{k}"] = (
                v.detach().cpu().contiguous() if torch.is_tensor(v) else torch.tensor(v)
            )
    save_file(state, path)


def load_dwd_checkpoint(dwd_head: LTXDWDHead, path: str, strict: bool = False) -> Dict[str, Any]:
    """Load a checkpoint saved by save_dwd_checkpoint. Returns any __meta__ entries."""
    from safetensors.torch import load_file

    state = load_file(path)
    meta: Dict[str, Any] = {}
    head_state = {}
    for k, v in state.items():
        if k.startswith("__meta__::"):
            meta[k[len("__meta__::"):]] = v
        else:
            head_state[k] = v
    missing, unexpected = dwd_head.load_state_dict(head_state, strict=strict)
    meta["_missing"] = list(missing)
    meta["_unexpected"] = list(unexpected)
    return meta