# Run the Mac trial order on Windows. One process per condition, with child CPU only.
param([Parameter(Mandatory)][string]$Exe, [Parameter(Mandatory)][string]$OutputDirectory,
      [switch]$Lanes, [switch]$Fields, [switch]$Tables, [switch]$FastPairs)
$ErrorActionPreference = 'Stop'
if (@($Lanes,$Fields,$Tables,$FastPairs).Where({$_.IsPresent}).Count -gt 1) { throw 'Select a single trial design' }
$binary = (Resolve-Path -LiteralPath $Exe).Path
$dir = New-Item -ItemType Directory -Path $OutputDirectory
$csv = Join-Path $dir.FullName 'summary.csv'
$field = if ($Lanes) { 'lanes' } else { 'width' }
$header = if ($Fields) { 'trial,adaptive,fast' } elseif ($Tables) { 'trial,adaptive' }
          elseif ($FastPairs) { 'trial,lanes,adaptive' } else { 'trial' }
"$header,hz,$field,failed,bad,duplicate,elapsed_ns,cpu_ns" | Set-Content -Encoding ascii $csv
$conditions = if ($Lanes) { @(@(60,1), @(60,2), @(90,1), @(90,2)) }
              else { @(@(60,102), @(60,50), @(90,102), @(90,50)) }
if ($Fields) {
    $conditions = @(@(0,0), @(0,1), @(2,0), @(2,1))
    foreach ($name in '0','1') { New-Item -ItemType Directory -Path (Join-Path $dir.FullName $name) | Out-Null }
}
if ($Tables -or $FastPairs) { $conditions = @(@(60,1), @(60,2), @(90,1), @(90,2)) }
if ($FastPairs) {
    foreach ($name in '1','2') { New-Item -ItemType Directory -Path (Join-Path $dir.FullName $name) | Out-Null }
}
foreach ($trial in 0..3) {
    foreach ($index in 0,1,3,2) {
        $condition = $conditions[($trial+$index)%4]
        $suffix = @()
        $prefix = "$trial"
        if ($Fields) {
            $plan,$fast = $condition
            $rate,$value = 90,50
            $trace = Join-Path $dir.FullName "$fast/$trial-90-$plan.bin"
            if ($plan) { $suffix += 'low' }
            if ($fast) { $suffix += 'fast' }
            $prefix = "$trial,$plan,$fast"
        } elseif ($FastPairs) {
            $rate,$count = $condition
            $value = 50
            $trace = Join-Path $dir.FullName "$count/$trial-$rate-2.bin"
            $suffix = @('low','fast')
            if ($count -eq 2) { $suffix += 'dual' }
            $prefix = "$trial,$count,2"
        } elseif ($Tables) {
            $rate,$plan = $condition
            $value = 50
            $trace = Join-Path $dir.FullName "$trial-$rate-$plan.bin"
            $suffix = @(@('adaptive','low')[$plan-1], 'fast')
            $prefix = "$trial,$plan"
        } else {
            $rate,$value = $condition
            $trace = Join-Path $dir.FullName "$trial-$rate-$value.bin"
        }
        $child = [System.Diagnostics.Process]::new()
        try {
            $child.StartInfo.FileName = $binary
            $child.StartInfo.UseShellExecute = $false
            $child.StartInfo.CreateNoWindow = $true
            $child.StartInfo.RedirectStandardOutput = $true
            foreach ($item in (@($rate,$value,$trace)+$suffix)) {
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
            "$prefix,$line,$elapsed,$cpu" | Add-Content -Encoding ascii $csv
        } finally {
            $child.Dispose()
        }
    }
}
