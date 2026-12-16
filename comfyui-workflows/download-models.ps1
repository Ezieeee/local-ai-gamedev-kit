# Downloads the 3D models (TRELLIS.2, Pixal3D and their helpers) into ComfyUI's model folders.
#   powershell -NoProfile -ExecutionPolicy Bypass -File comfyui-workflows\download-models.ps1          best quality, ~37 GB
#   powershell -NoProfile -ExecutionPolicy Bypass -File comfyui-workflows\download-models.ps1 -Int8    less VRAM, ~21 GB
# Safe to run again: finished files are skipped, interrupted ones continue.
param([switch]$Int8)

$Models = Join-Path (Split-Path $PSScriptRoot) 'ComfyUI\ComfyUI\models'
if (-not (Test-Path $Models)) { Write-Host "ERROR: $Models not found. Unpack ComfyUI first (see README)."; exit 1 }

$Hf = 'https://huggingface.co/Comfy-Org'
# repository, path in it (the folder is also the folder under models\), size in bytes
$Files = @(
    @('Pixal3D', 'vae/trellis_2_shape_vae_bf16.safetensors', 1095844024),
    @('Pixal3D', 'vae/trellis_2_texture_vae_bf16.safetensors', 948461364),
    @('Pixal3D', 'clip_vision/dino_v3_L_naf_fp32.safetensors', 1215214176),
    @('MoGe', 'geometry_estimation/moge_2_vitl_normal_fp16.safetensors', 661859924),
    @('BiRefNet', 'background_removal/lucida.safetensors', 884878856)
)
if ($Int8) {
    $Files += , @('TRELLIS.2', 'diffusion_models/trellis_2_int8_convrot.safetensors', 5253048192)
    $Files += , @('Pixal3D', 'diffusion_models/pixal3d_int8_convrot.safetensors', 5584555824)
    $Files += , @('Pixal3D', 'diffusion_models/pixal3d_multiview_int8_convrot.safetensors', 5584555824)
}
else {
    $Files += , @('TRELLIS.2', 'diffusion_models/trellis_2_bf16.safetensors', 10338297616)
    $Files += , @('Pixal3D', 'diffusion_models/pixal3d_bf16.safetensors', 10999317704)
    $Files += , @('Pixal3D', 'diffusion_models/pixal3d_multiview_bf16.safetensors', 10999317704)
}

$Failed = 0
foreach ($f in $Files) {
    $repo, $path, $size = $f
    $dest = Join-Path $Models $path
    if ((Test-Path $dest) -and (Get-Item $dest).Length -eq $size) { Write-Host "OK        $path"; continue }
    Write-Host ("Download  {0} ({1:N1} GB)" -f $path, ($size / 1e9))
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    curl.exe -L --fail --retry 5 -C - -o "$dest.part" "$Hf/$repo/resolve/main/$path"
    if ((Test-Path "$dest.part") -and (Get-Item "$dest.part").Length -eq $size) { Move-Item -Force "$dest.part" $dest }
    else { Write-Host "ERROR: $path is incomplete. Run the script again to continue."; $Failed++ }
}
if ($Failed) { exit 1 }
Write-Host 'READY: every 3D model is in place.'
