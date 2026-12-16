from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


class OcrUnavailable(RuntimeError):
    pass


# Windows OCR is experimental. Microsoft documents package-identity restrictions
# for desktop applications. Pass the image path through the environment.
WINDOWS_OCR = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
 $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
 $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Wait-Result($operation,$type) {
 $task=$asTask.MakeGenericMethod($type).Invoke($null,@($operation))
 $task.Wait()
 $task.Result
}
$file=[System.IO.File]::OpenRead($env:IPO_OCR_IMAGE)
try {
 $stream=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($file)
 $decoder=Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
 $bitmap=Wait-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
 $engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
 if (!$engine) { throw 'No OCR language' }
 $result=Wait-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
 $result.Text
} finally { $file.Dispose() }
"""


def recognize(image, backend: str = "auto", language: str = "chi_sim+eng") -> str:
    if backend == "auto":
        choices = (["tesseract"] if shutil.which("tesseract") else [])
        if os.name == "nt":
            choices.append("windows")
        if not choices:
            raise OcrUnavailable("ocr_unavailable")
        failure = None
        for choice in choices:
            try:
                return _recognize_with(image, choice, language)
            except OcrUnavailable as exc:
                failure = exc
        raise failure or OcrUnavailable("ocr_unavailable")
    return _recognize_with(image, backend, language)


def _recognize_with(image, backend: str, language: str) -> str:
    executable = shutil.which("tesseract") if backend == "tesseract" else None
    if backend == "none" or (backend == "tesseract" and not executable):
        raise OcrUnavailable("ocr_unavailable")
    if backend == "windows" and os.name != "nt":
        raise OcrUnavailable("windows_ocr_unavailable")
    if backend not in {"tesseract", "windows"}:
        raise ValueError("unknown_ocr_backend")
    with tempfile.TemporaryDirectory(prefix="ipo_ocr_") as directory:
        path = Path(directory) / "page.png"
        image.convert("RGB").save(path)
        env = os.environ.copy()
        if backend == "tesseract":
            command = [executable, str(path), "stdout", "-l", language]
        else:
            shell = Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            command = [str(shell), "-NoProfile", "-NonInteractive", "-Command", WINDOWS_OCR]
            env["IPO_OCR_IMAGE"] = str(path)
        try:
            result = subprocess.run(command, capture_output=True, timeout=90, env=env, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OcrUnavailable("ocr_process_failed") from exc
        if result.returncode:
            raise OcrUnavailable("ocr_process_failed")
        return result.stdout.decode("utf-8", errors="replace").strip()
