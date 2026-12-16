# Windows PowerShell 5.1 is deliberately unsupported for interactive sessions by these dotfiles.
$cmdArgs = @([Environment]::GetCommandLineArgs() | Select-Object -Skip 1)
$isNonInteractive = [Console]::IsInputRedirected -or
    [Console]::IsOutputRedirected -or
    @($cmdArgs -match '^-(noni(nteractive)?|c(ommand)?|e(c|ncodedcommand)?|f(ile)?)$').Count -gt 0

if (-not $isNonInteractive) {
    [Console]::Error.WriteLine('Windows PowerShell 5.1 is unsupported. Exit this shell and run PowerShell 7 with pwsh.exe.')
    [Environment]::Exit(1)
}
