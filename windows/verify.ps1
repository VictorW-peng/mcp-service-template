#Requires -Version 5.1
[CmdletBinding(DefaultParameterSetName='Default')]
param(
    [Parameter(ParameterSetName='Nacos')][switch]$Nacos,
    [Parameter(ParameterSetName='All')][switch]$All
)
$script:VerifyOptions = @()
if ($Nacos) { $script:VerifyOptions = @('--nacos') }
if ($All) { $script:VerifyOptions = @('--all') }
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'project.ps1')
Invoke-WindowsAction -Action 'verify'
