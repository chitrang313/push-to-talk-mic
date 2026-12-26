# Loads the firmware into the ESP32-S3, then shows the test on this PC.
#   mic.ps1               load, then listen
#   mic.ps1 -ListenOnly   listen only, when the firmware is already loaded
# Recordings are saved in the "recordings" folder and played back.
param([switch]$ListenOnly, [switch]$NoPlay)
$ErrorActionPreference = 'Stop'

# Takes the bytes from the S3 apart into text lines and recordings.
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

public class MicItem { public string Text; public byte[] Wav; public bool Damaged; }

public class MicLink {
    readonly List<byte> line = new List<byte>();
    byte[] sound; int got; int rate; uint want;

    public bool Receiving { get { return sound != null; } }
    public void Reset() { sound = null; line.Clear(); }

    public List<MicItem> Feed(byte[] data, int count) {
        var items = new List<MicItem>();
        int i = 0;
        while (i < count) {
            if (sound != null) {
                int n = Math.Min(count - i, sound.Length - got);
                Buffer.BlockCopy(data, i, sound, got, n);
                got += n; i += n;
                if (got == sound.Length) {
                    if (Crc(sound) == want) items.Add(new MicItem { Wav = Wav(sound, rate) });
                    else items.Add(new MicItem { Damaged = true });
                    sound = null;
                }
                continue;
            }
            byte b = data[i++];
            if (b != 10) { if (b != 13 && line.Count < 500) line.Add(b); continue; }
            string text = Encoding.ASCII.GetString(line.ToArray());
            line.Clear();
            int at = text.IndexOf("@WAV ");
            if (at < 0) { items.Add(new MicItem { Text = text }); continue; }
            string[] p = text.Substring(at).Split(' ');
            int size;
            if (p.Length == 4 && int.TryParse(p[1], out size) && size > 0 && size < 8000000 && int.TryParse(p[2], out rate)
                && uint.TryParse(p[3], System.Globalization.NumberStyles.HexNumber, null, out want)) {
                sound = new byte[size]; got = 0;
            }
        }
        return items;
    }

    static uint Crc(byte[] data) {
        uint crc = 0xFFFFFFFF;
        foreach (byte b in data) {
            crc ^= b;
            for (int k = 0; k < 8; k++) crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xEDB88320 : crc >> 1;
        }
        return ~crc;
    }

    static byte[] Wav(byte[] pcm, int rate) {
        var m = new MemoryStream();
        var w = new BinaryWriter(m);
        w.Write(Encoding.ASCII.GetBytes("RIFF")); w.Write(36 + pcm.Length); w.Write(Encoding.ASCII.GetBytes("WAVEfmt "));
        w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(rate); w.Write(rate * 2); w.Write((short)2); w.Write((short)16);
        w.Write(Encoding.ASCII.GetBytes("data")); w.Write(pcm.Length); w.Write(pcm);
        return m.ToArray();
    }
}
'@

# Finds the S3 by its USB numbers. Prefers the socket beside the 5Vin pin.
function Find-Board {
    $ports = Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Ports'" | Where-Object { $_.Name -match '\(COM\d+\)' }
    foreach ($kind in @(@('VID_303A', 'the socket beside 5Vin'), @('VID_1A86&PID_55D', 'the socket beside pin 19'))) {
        $hit = $ports | Where-Object { $_.DeviceID -match $kind[0] } | Select-Object -First 1
        if ($hit) { return [pscustomobject]@{ Port = [regex]::Match($hit.Name, 'COM\d+').Value; Socket = $kind[1] } }
    }
}

function Wait-Board {
    $told = $false
    $since = Get-Date
    while ($true) {
        $board = Find-Board
        if ($board) { return $board }
        if (-not $told) {
            Write-Host 'Waiting for the S3. Slide switch OFF, then plug USB into the socket beside 5Vin.' -ForegroundColor Yellow
            $told = $true
        }
        if (((Get-Date) - $since).TotalSeconds -gt 20) {
            Write-Host 'Still not found. Hold BOOT, press and release RST, then release BOOT. Also try another cable: some only charge.' -ForegroundColor Yellow
            $since = Get-Date
        }
        Start-Sleep -Milliseconds 700
    }
}

function Install-Firmware($board) {
    $cli = Join-Path $env:ProgramFiles 'Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe'
    if (-not (Test-Path $cli)) { throw 'Arduino IDE was not found in Program Files.' }
    $env:ARDUINO_UPDATER_ENABLE_NOTIFICATION = 'false'
    $settings = 'esp32:esp32:esp32s3:PSRAM=opi,FlashSize=16M,PartitionScheme=app3M_fat9M_16MB,CDCOnBoot=cdc'
    $sketch = Join-Path $PSScriptRoot 'push_to_talk'
    $build = Join-Path $PSScriptRoot 'build'
    $binary = Join-Path $build 'push_to_talk.ino.bin'

    $newest = (Get-ChildItem $sketch -File | Measure-Object LastWriteTime -Maximum).Maximum
    if (-not (Test-Path $binary) -or (Get-Item $binary).LastWriteTime -lt $newest) {
        Write-Host 'Building the firmware. The first time takes about 2 minutes...'
        foreach ($try in 1, 2) {   # another program, such as a virus scanner, can hold a file for a moment
            & $cli compile --fqbn $settings --output-dir $build $sketch
            if (-not $LASTEXITCODE) { break }
        }
        if ($LASTEXITCODE) { throw 'The firmware did not build. The reason is above.' }
        (Get-Item $binary).LastWriteTime = Get-Date
    }
    Write-Host "Loading the firmware on $($board.Port) ($($board.Socket))..."
    & $cli upload --fqbn $settings --port $board.Port --input-dir $build $sketch
    if ($LASTEXITCODE) {
        throw 'Loading failed. Close Arduino IDE if it is open. Then hold BOOT, press and release RST, release BOOT, and run this again.'
    }
    Write-Host 'Loaded.' -ForegroundColor Green
}

function Open-Board($name) {
    $port = New-Object System.IO.Ports.SerialPort $name, 921600
    $port.DtrEnable = $false   # these two lines can restart the board, so leave them off
    $port.RtsEnable = $false
    $port.ReadBufferSize = 262144
    $port.WriteTimeout = 1000
    $port.ReadTimeout = 1000
    $port.Open()
    return $port
}

# Shows everything the S3 says until it is unplugged.
function Start-Listening($port, $folder, $play) {
    $link = New-Object MicLink
    $buffer = New-Object byte[] 65536
    $tests = [ordered]@{ 'Board' = $false; 'Mic' = $false; 'Hold and talk' = $false; 'Double press' = $false }
    $meterShown = $false; $allShown = $false; $heard = $false
    $lastHello = [datetime]::MinValue; $lastData = Get-Date
    while ($true) {
        $now = Get-Date
        if (($now - $lastHello).TotalSeconds -ge 2 -and -not $link.Receiving) {
            try { $port.Write("app`n") } catch [TimeoutException] { }
            $lastHello = $now
        }
        $waiting = $port.BytesToRead
        if ($null -eq $waiting) { throw [IO.IOException]'unplugged' }  # PowerShell hides the real error here
        if ($waiting -eq 0) {
            if ($link.Receiving -and ($now - $lastData).TotalSeconds -gt 3) {
                $link.Reset()
                Write-Host 'The recording stopped half way. Please record again.' -ForegroundColor Yellow
            }
            if (-not $heard -and ($now - $lastData).TotalSeconds -gt 8) {
                Write-Host 'The S3 is silent. Press its RST button once.' -ForegroundColor Yellow
                $lastData = $now
            }
            Start-Sleep -Milliseconds 20
            continue
        }
        $count = $port.Read($buffer, 0, $buffer.Length)
        $lastData = Get-Date
        foreach ($item in $link.Feed($buffer, $count)) {
            $text = $item.Text
            if ($text -like 'SOUND *') {
                $heard = $true
                Write-Host "`r$text   " -NoNewline
                $meterShown = $true
                continue
            }
            if (-not $item.Wav -and -not $item.Damaged -and -not "$text".Trim()) { continue }
            if ($meterShown) { Write-Host ''; $meterShown = $false }
            if ($item.Wav) {
                New-Item -ItemType Directory -Force $folder | Out-Null
                $file = Join-Path $folder ((Get-Date -Format 'yyyy-MM-dd HH-mm-ss-fff') + '.wav')
                [IO.File]::WriteAllBytes($file, $item.Wav)
                Write-Host "SAVED    $file"
                if ($play) {
                    $script:player = New-Object System.Media.SoundPlayer $file
                    $script:player.Play()
                    Write-Host 'PLAYING  this is your voice from the mic'
                }
                continue
            }
            if ($item.Damaged) { Write-Host 'The recording arrived damaged. Please record again.' -ForegroundColor Yellow; continue }

            if ($text -match '^BOARD +OK') { $tests['Board'] = $true }
            if ($text -match '^MIC +OK') { $tests['Mic'] = $true }
            if ($text -match '^RECORDED .*good level') { $tests['Hold and talk'] = $true }
            if ($text -match 'ENTER$') { $tests['Double press'] = $true }
            if ($text -match 'no data|stuck|STOP|not found|not on GND|too |restarted|all the time|could not') { Write-Host $text -ForegroundColor Yellow }
            elseif ($text -match ' OK|good level|ENTER$') { Write-Host $text -ForegroundColor Green }
            else { Write-Host $text }

            if (-not $allShown -and $tests.Values -notcontains $false) {
                $allShown = $true
                Write-Host 'ALL 4 USB TESTS PASSED: board, mic, hold and talk, double press.' -ForegroundColor Green
            }
        }
    }
}

function Start-MicTest {
    $board = Wait-Board
    if (-not $ListenOnly) {
        Install-Firmware $board
        Start-Sleep -Seconds 2   # the S3 restarts and Windows finds it again
    }
    Write-Host 'Listening. Press Ctrl+C to stop.'
    while ($true) {
        $board = Wait-Board
        $port = $null
        try {
            $port = Open-Board $board.Port
            Start-Listening $port (Join-Path $PSScriptRoot 'recordings') (-not $NoPlay)
        } catch [UnauthorizedAccessException] {
            Write-Host "`n$($board.Port) is used by another program. Close any other terminal running this test, or the Serial Monitor in Arduino IDE." -ForegroundColor Yellow
            Start-Sleep -Seconds 3
        } catch [IO.IOException], [InvalidOperationException] {
            Write-Host "`nThe S3 was unplugged or restarted. If this keeps happening, its power is too weak: plug it straight into the PC, not a hub, with a short cable." -ForegroundColor Yellow
            Start-Sleep -Seconds 1
        } finally {
            if ($port) { try { $port.Dispose() } catch { } }
        }
    }
}

try { Start-MicTest } catch { Write-Host "`n$($_.Exception.Message)" -ForegroundColor Red; exit 1 }
