"""Optional Windows OCR witnesses. No downloaded model weights or external process inputs."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

# Static script. The path is passed as data, never interpolated in a command.
SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$await=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'} | Select-Object -First 1
function Resolve-OcrOperation($operation,$type){
  $task=$await.MakeGenericMethod($type).Invoke($null,@($operation))
  $task.GetAwaiter().GetResult()
}
$file=Resolve-OcrOperation ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:CAD_OCR_IMAGE)) ([Windows.Storage.StorageFile])
$stream=Resolve-OcrOperation ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime])
$decoder=Resolve-OcrOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap=Resolve-OcrOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$reading=Resolve-OcrOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$rows=@(foreach($line in $reading.Lines){foreach($word in $line.Words){
  $b=$word.BoundingRect
  [pscustomobject]@{text=$word.Text;x=$b.X+$b.Width/2;y=$b.Y+$b.Height/2}
}})
ConvertTo-Json -InputObject $rows -Compress
"""


def recognize(im):
    if os.name != "nt":
        return []
    try:
        gray = ImageOps.autocontrast(im.convert("L"))
        if gray.resize((1, 1)).getpixel((0, 0)) < 128:
            gray = ImageOps.invert(gray)
        s = min(3, 1900 / max(gray.size))
        gray = gray.resize(
            (max(1, round(gray.width * s)), max(1, round(gray.height * s)))
        )
        both = Image.new("L", (sum(gray.size) + 24, max(gray.size)), 255)
        both.paste(gray)
        both.paste(gray.transpose(Image.Transpose.ROTATE_270), (gray.width + 24, 0))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "ocr.png"
            both.save(file)
            exe = (
                Path(os.environ["SystemRoot"])
                / "System32/WindowsPowerShell/v1.0/powershell.exe"
            )
            proc = subprocess.run(
                [str(exe), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
                env={**os.environ, "CAD_OCR_IMAGE": str(file)},
                capture_output=True,
                timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=True,
            )
            words = json.loads(proc.stdout.decode("utf-8-sig"))
        out = []
        for word in words[:400]:
            x, y = word["x"], word["y"]
            rotated = x > gray.width
            if rotated:
                x, y = y, gray.height - (x - gray.width - 24)
            out.append([word["text"][:64], round(x / s), round(y / s), int(rotated)])
        return out
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return []
