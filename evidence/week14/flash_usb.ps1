param(
    [string]$Port = 'COM4',
    [int]$MaxAttempts = 30,
    [string]$Build = 'd:\lesson\xiaolin\lesson-main (1)\lesson-main\week13_14_15_edge_inference\esp32_firmware\build',
    [string]$Log = 'd:\lesson\xiaolin\lesson-main (1)\lesson-main\evidence\week14\flash_usb.log'
)

# ASCII only. PowerShell 5.1 parses .ps1 as ANSI unless it has a BOM,
# and non-ASCII characters break string terminators.

$repo  = 'd:\lesson\xiaolin\lesson-main (1)\lesson-main'
$log   = $Log
$build = $Build
$py    = 'D:\lesson\Download\esp-idf\Espressif\python_env\idf5.4_py3.10_env\Scripts\python.exe'

Start-Transcript -Path $log -Force | Out-Null
Set-Location $build

$common = @(
    '--chip','esp32s3','-p',$Port,'-b','460800','write_flash',
    '--flash_mode','dio','--flash_freq','80m','--flash_size','2MB',
    '0x0','bootloader/bootloader.bin',
    '0x10000','qma6100_wifi_upload.bin',
    '0x8000','partition_table/partition-table.bin'
)

$done = $false
for ($i = 1; $i -le $MaxAttempts -and -not $done; $i++) {
    if (-not ([System.IO.Ports.SerialPort]::GetPortNames() -contains $Port)) {
        Write-Host "[$i] $Port not present, wait 1.5s"
        Start-Sleep -Milliseconds 1500
        continue
    }
    foreach ($before in @('default_reset', 'no_reset', 'usb_reset')) {
        Write-Host "[$i] port present -> try --before=$before"
        $esptoolArgs = @('--chip','esp32s3','-p',$Port,'-b','460800',"--before=$before",'--after=hard_reset','write_flash') +
                       $common[7..($common.Count - 1)]
        & $py -m esptool @esptoolArgs 2>&1 |
            ForEach-Object { Write-Host "    $_" }
        if ($LASTEXITCODE -eq 0) {
            Write-Host "*** FLASH OK (--before=$before) ***"
            $done = $true
            break
        }
        if (-not ([System.IO.Ports.SerialPort]::GetPortNames() -contains $Port)) { break }
    }
    if (-not $done) { Start-Sleep -Milliseconds 1500 }
}

if (-not $done) {
    Write-Host ''
    Write-Host 'All attempts failed. Enter ROM download mode manually:'
    Write-Host '  hold BOOT, press RST, release RST, release BOOT; then rerun this script'
    Write-Host '  (no_reset talks straight to the ROM bootloader).'
}
Stop-Transcript | Out-Null