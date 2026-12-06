# Start llama-server.exe (b12977) with MiniCPM5-15B-A2.5B-IQ4_XS tuned for 6GB VRAM + 64GB RAM
$ServerExe = "D:\Modelos-\llama-cpp-latest\llama-server.exe"
$ModelPath = "D:\Modelos-\gguf\MiniCPM5-15B-A2.5B-IQ4_XS.gguf"

if (-not (Test-Path $ServerExe)) {
    throw "Missing llama-server.exe at $ServerExe"
}
if (-not (Test-Path $ModelPath)) {
    throw "Missing model GGUF at $ModelPath"
}

& $ServerExe `
    -m $ModelPath `
    -ngl 99 `
    --n-cpu-moe 16 `
    -fa on `
    -ctk q8_0 `
    -ctv q8_0 `
    -c 8192 `
    --cache-reuse 256 `
    --jinja `
    --reasoning-format deepseek `
    --host 127.0.0.1 `
    --port 8089
