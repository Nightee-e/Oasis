# Use an isolated copy of the Mac reader and sender. Map plan 1 to low and 2 to margin.
param([Parameter(Mandatory)][string]$OutputDirectory)
$ErrorActionPreference = 'Stop'
$folder = (New-Item -ItemType Directory -Path $OutputDirectory).FullName
$root = Split-Path -Parent $PSScriptRoot
git -C $root archive --format=zip -o "$folder/source.zip" 3b26f44 analysis/paired_slots.py 'research/visibility/*.py' research/visibility/frame_codec.rs research/visibility/frame_udp.rs research/visibility/low-slots.csv
if ($LASTEXITCODE) { throw 'Archive failed' }
Expand-Archive -LiteralPath "$folder/source.zip" -DestinationPath $folder
$src = Join-Path $folder 'research/visibility'
foreach ($hz in 60,90) {
    Copy-Item -LiteralPath "$src/low-slots.csv" -Destination "$src/adaptive-$hz.csv"
}
Copy-Item -LiteralPath "$PSScriptRoot/margin-slots.csv" -Destination "$src/low-slots.csv"
rustc --edition=2021 -O "$src/frame_udp.rs" -o "$folder/trial.exe"
if ($LASTEXITCODE) { throw 'Build failed' }
& "$PSScriptRoot/frame_driver.ps1" -Tables -Exe "$folder/trial.exe" -OutputDirectory "$folder/observations"
python -IB "$src/peak_replay.py" "$folder/observations" > "$folder/results.csv"
if ($LASTEXITCODE) { throw 'Replay failed' }
