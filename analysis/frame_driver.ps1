# Run the Mac trial order on Windows. One process per condition, with child CPU only.
param([Parameter(Mandatory)][string]$Exe, [Parameter(Mandatory)][string]$OutputDirectory, [switch]$Lanes)
$ErrorActionPreference = 'Stop'
$binary = (Resolve-Path -LiteralPath $Exe).Path
$dir = New-Item -ItemType Directory -Path $OutputDirectory
$csv = Join-Path $dir.FullName 'summary.csv'
$field = if ($Lanes) { 'lanes' } else { 'width' }
"trial,hz,$field,failed,bad,duplicate,elapsed_ns,cpu_ns" | Set-Content -Encoding ascii $csv
$conditions = if ($Lanes) { @(@(60,1), @(60,2), @(90,1), @(90,2)) }
              else { @(@(60,102), @(60,50), @(90,102), @(90,50)) }
foreach ($trial in 0..3) {
    foreach ($index in 0,1,3,2) {
        $rate,$value = $conditions[($trial+$index)%4]
        $trace = Join-Path $dir.FullName "$trial-$rate-$value.bin"
        $child = [System.Diagnostics.Process]::new()
        try {
            $child.StartInfo.FileName = $binary
            $child.StartInfo.UseShellExecute = $false
            $child.StartInfo.CreateNoWindow = $true
            $child.StartInfo.RedirectStandardOutput = $true
            foreach ($item in $rate,$value,$trace) {
                $child.StartInfo.ArgumentList.Add([string]$item)
            }
            $watch = [System.Diagnostics.Stopwatch]::StartNew()
            if (!$child.Start()) { throw "Could not start the measurement" }
            $line = $child.StandardOutput.ReadToEnd().Trim()
            $child.WaitForExit()
            $watch.Stop()
            if ($child.ExitCode -ne 0 -or $line -notmatch "^$rate,$value,[0-9]+,[0-9]+,[0-9]+$") {
                throw "Invalid measurement for $trial-$rate-$value"
            }
            $elapsed = $watch.Elapsed.Ticks * 100
            $cpu = $child.TotalProcessorTime.Ticks * 100
            "$trial,$line,$elapsed,$cpu" | Add-Content -Encoding ascii $csv
        } finally {
            $child.Dispose()
        }
    }
}
