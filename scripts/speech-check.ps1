param(
    [Parameter(Mandatory)][string]$Model,
    [ValidateSet('cpu','cuda')][string]$Device='cpu',
    [string]$Python='sidecar/.venv/Scripts/python.exe'
)
$ErrorActionPreference='Stop'
Set-Location (Join-Path $PSScriptRoot '..')
Add-Type -AssemblyName System.Speech
$dir = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $cases = Get-Content scripts/speech-cases.json -Raw | ConvertFrom-Json
    foreach ($case in $cases) {
        $voice.Rate = $case.rate
        $voice.SetOutputToWaveFile((Join-Path $dir.FullName "$($case.profile).wav"),
            [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono))
        $voice.Speak($case.text)
        $voice.SetOutputToNull()
    }
} finally { $voice.Dispose() }
& $Python -B scripts/speech_check.py $Model $Device $dir.FullName
if ($LASTEXITCODE) { throw 'Offline recognition checks failed' }
