# SmartTub Enhanced - read-only capability report (Windows PowerShell 5.1 / PowerShell 7)
# Only SmartTub's own HTTPS API receives credentials. Nothing is uploaded.
# Share the generated report after reviewing it, never raw API responses or tokens.
# Run normally (no arguments), sign in, and copy the report or attach the .log in your home folder.
# Optional offline check: .\SmartTub-Enhanced-Diagnostic.ps1 -SelfTest (no account or network required).
[CmdletBinding()]
param([switch]$SelfTest)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$base = 'https://api.smarttub.io'
$script:accessToken = $null
$script:stopReason = $null

function Test-Object($value) {
    return ($null -ne $value -and $value -is [pscustomobject])
}

function Test-ResourceId($value) {
    if ($null -eq $value -or ($value -isnot [string] -and $value -isnot [int] -and $value -isnot [long])) { return $false }
    return ([string]$value -cmatch '^[A-Za-z0-9_.:-]{1,128}$' -and [string]$value -notin @('.', '..'))
}

function Get-SafeEnum($value) {
    if ($null -eq $value) { return $null }
    if ($value -is [string] -and $value -match '^[A-Z][A-Z0-9_]{0,59}$') { return $value }
    return '[unrecognized or withheld]'
}

function Get-SafeModel($value) {
    if ($value -is [string] -and $value -match '^[A-Za-z0-9][A-Za-z0-9 .()+/_-]{0,59}$') { return $value }
    return $null
}

function Get-Shape($value, [string]$path = '$', [int]$depth = 0) {
    # Report field names and types, not values. Skip private subtrees and arbitrary map keys.
    if ($null -eq $value) { "$path : null"; return }
    if ($depth -ge 12) { "$path : depth limit"; return }
    if ($value -is [array]) {
        "$path : array"
        foreach ($item in ($value | Select-Object -First 100)) {
            Get-Shape $item ($path + '[]') ($depth + 1)
        }
    } elseif (Test-Object $value) {
        "$path : object"
        foreach ($prop in $value.PSObject.Properties) {
            $name = $prop.Name
            if ($name -match '(?i)token|password|credential|authorization|secret|email|address|serial|ssid|location|latitude|longitude|owner|account|phone|macAddress|imei|iccid|imsi|uuid|userId|deviceId|spaId|networkName|hostname|url|ipAddress|customer|firstName|lastName|^id$|^name$') {
                "$path.[private field] : withheld"
                continue
            }
            if ($name -cnotmatch '^[A-Za-z][A-Za-z0-9_]{0,47}$') {
                "$path.[dynamic key] : withheld"
                continue
            }
            Get-Shape $prop.Value ($path + '.' + $name) ($depth + 1)
        }
    } elseif ($value -is [bool]) { "$path : boolean" }
    elseif ($value -is [string] -or $value -is [datetime]) { "$path : string" }
    elseif ($value -is [ValueType]) { "$path : number" }
    else { "$path : other" }
}

# Only these operational values are exported. Unrecognized fields appear as
# schema/type evidence above, never as raw strings or arbitrary scalar values.
$numericFields = @('intensity','red','green','blue','white','temperature','ambientTemperature','setTemperature','highTemperatureLimit','current','strength','quality','duration','startHour','remainingDuration','durationDays','errorCode','system','connection','tubController','pressure')
$boolFields = @('online','demoMode','flowSwitch','ozone','uv','uvOnDemand','magnet','motion','fill_drain','snoozed','active','dimmable','supportsDimming','supportsColor','supportsColour')
$enumFields = @('zoneType','mode','type','subType','state','speed','heater','heatMode','displayTemperatureFormat','blowoutCycle','cleanupCycle','cycle','status','errorType','spaType','controllerType')
$groups = @('water','primaryFiltration','secondaryFiltration','color','colour','signal','lastWifi','uptime','debugStatus','locks','watercare','capabilities','features')
$enumLists = @('supportedModes','availableModes','modes','supportedEffects','availableEffects','effects','supportedColors','supportedColours','supportedSpeeds','availableSpeeds')
$numberLists = @('brightnessSteps','dimmingSteps','intensitySteps')

function Get-KnownFields($value, [int]$depth = 0) {
    $out = [ordered]@{}
    if ($depth -ge 8 -or -not (Test-Object $value)) { return $out }
    foreach ($prop in $value.PSObject.Properties) {
        $key = $prop.Name
        $v = $prop.Value
        if ($numericFields -contains $key -and $null -ne $v -and $v -is [ValueType] -and $v -isnot [bool] -and $v -isnot [datetime]) {
            $out[$key] = $v
        } elseif ($boolFields -contains $key -and $v -is [bool]) {
            $out[$key] = $v
        } elseif ($enumFields -contains $key -and $null -ne $v) {
            $out[$key] = Get-SafeEnum $v
        } elseif ($key -eq 'versions' -and (Test-Object $v)) {
            $versions = [ordered]@{}
            foreach ($vp in $v.PSObject.Properties) {
                if ($vp.Name -match '^[A-Za-z][A-Za-z0-9_]{0,39}$' -and $vp.Name -notmatch '(?i)serial|token|password|id$|address|owner|account|user|name' -and $vp.Value -is [string] -and $vp.Value -match '^v?\d+(\.\d+){1,5}([_-][A-Za-z0-9]{1,8})?$') {
                    $versions[$vp.Name] = $vp.Value
                }
            }
            $out[$key] = $versions
        } elseif ($groups -contains $key -and (Test-Object $v)) {
            $out[$key] = Get-KnownFields $v ($depth + 1)
        } elseif ($key -in $enumLists -and $v -is [array]) {
            $out[$key] = @($v | Select-Object -First 100 | ForEach-Object { Get-SafeEnum $_ })
        } elseif ($key -in $numberLists -and $v -is [array]) {
            $out[$key] = @($v | Select-Object -First 100 | Where-Object { $_ -is [int] -or $_ -is [long] -or $_ -is [double] })
        }
    }
    return $out
}

function Get-LocalId($value, $aliases, [string]$prefix) {
    if (-not (Test-ResourceId $value)) { return $null }
    $key = [string]$value
    # Small local zone/pump numbers are not spa IDs; preserve them exactly.
    if ($key -cmatch '^[0-9]{1,3}$') { return $key }
    if (-not $aliases.ContainsKey($key)) { $aliases.Add($key, "$prefix-$($aliases.Count + 1)") }
    return $aliases[$key]
}

function Get-Equipment($rows, [string]$resource, $aliases) {
    if ($rows -isnot [array]) { return [ordered]@{ inventory = 'missing_or_not_array'; rows = @() } }
    $items = @(
        foreach ($row in $rows) {
            if (-not (Test-Object $row)) {
                [pscustomobject]@{ invalidRow = $true }
                continue
            }
            $fields = Get-KnownFields $row
            if ($resource -eq 'lights') {
                $fields['zone'] = Get-LocalId $row.zone $aliases 'zone'
                $fields['validForCurrentIntegration'] = ($null -ne $fields['zone'] -and $null -ne $row.intensity -and $row.intensity -is [ValueType] -and $row.intensity -isnot [bool] -and $row.intensity -isnot [datetime] -and $row.intensity -ge 0 -and $row.intensity -le 100)
            } elseif ($resource -eq 'pumps') {
                $fields['id'] = Get-LocalId $row.id $aliases 'pump'
                # Mirror the integration's current classification, not a physical test.
                $fields['integrationEntity'] = 'binary_sensor'
                if ($row.type -cin @('JET','BLOWER')) {
                    if ($row.speed -ceq 'ONE_SPEED') { $fields['integrationEntity'] = 'switch' }
                    elseif ($row.speed -ceq 'TWO_SPEED') { $fields['integrationEntity'] = 'select' }
                }
            }
            if ($resource -eq 'errors' -and ($row.code -is [int] -or $row.code -is [long])) { $fields['code'] = $row.code }
            [pscustomobject]$fields
        }
    )
    $result = [ordered]@{ inventory = 'reported'; rowCount = $rows.Count; rows = $items }
    if ($resource -eq 'lights') {
        $valid = @($items | Where-Object { $null -ne $_.zone })
        $grouped = @($valid | Group-Object -Property zone -CaseSensitive)
        $interior = 0; $exterior = 0; $other = 0; $duplicate = 0
        foreach ($g in $grouped) {
            if ($g.Count -gt 1) { $duplicate++ }
            $kinds = @($g.Group | ForEach-Object { $_.zoneType } | Sort-Object -Unique)
            if ($kinds.Count -eq 1 -and $kinds[0] -eq 'INTERIOR' -and $g.Count -eq 1) { $interior++ }
            elseif ($kinds.Count -eq 1 -and $kinds[0] -eq 'EXTERIOR' -and $g.Count -eq 1) { $exterior++ }
            else { $other++ }
        }
        $result['lightingGroups'] = [ordered]@{
            distinctReportedZoneIds = $grouped.Count
            interior = $interior
            exterior = $exterior
            unknownOrAmbiguous = $other
            duplicateZoneIds = $duplicate
            rowsWithoutValidZone = ($rows.Count - $valid.Count)
        }
    }
    return $result
}

function New-AliasMap {
    return ,([System.Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal))
}

function Get-EndpointReport($payload, [string]$endpoint, $zoneAliases, $pumpAliases) {
    $report = [ordered]@{
        result = 'received'
        schema = @(Get-Shape $payload | Sort-Object -Unique)
    }
    if (-not (Test-Object $payload)) { $report['result'] = 'unexpected_payload'; return $report }
    if ($endpoint -eq 'energyUsage') {
        # Only presence and shape; do not export energy usage or dates.
        $report['bucketCount'] = if ($payload.buckets -is [array]) { $payload.buckets.Count } else { $null }
        return $report
    }
    $report['knownFields'] = Get-KnownFields $payload
    if ($endpoint -eq 'details') {
        $report['brand'] = Get-SafeModel $payload.brand
        $report['model'] = Get-SafeModel $payload.model
    }
    if ($endpoint -in @('lights','fullStatus','status')) {
        $report['lights'] = Get-Equipment $payload.lights 'lights' $zoneAliases
    }
    if ($endpoint -in @('pumps','fullStatus','status')) {
        $report['pumps'] = Get-Equipment $payload.pumps 'pumps' $pumpAliases
    }
    if ($endpoint -in @('fullStatus','status')) {
        $report['sensors'] = Get-Equipment $payload.sensors 'sensors' $null
    } elseif ($endpoint -eq 'reminders') {
        $report['reminders'] = Get-Equipment $payload.reminders 'reminders' $null
    } elseif ($endpoint -eq 'errors') {
        $report['errors'] = Get-Equipment $payload.content 'errors' $null
        if ($payload.totalPages -is [int] -or $payload.totalPages -is [long]) { $report['reportedPages'] = $payload.totalPages }
    }
    return $report
}

function Invoke-Read([string]$path, [string]$label, [switch]$Energy) {
    if ($script:stopReason) { return [pscustomobject]@{ ok = $false; result = 'skipped'; reason = $script:stopReason } }
    Write-Host "  Reading $label..."
    Start-Sleep -Milliseconds 750
    try {
        $headers = @{ Authorization = ('Bearer ' + $script:accessToken); Accept = 'application/json' }
        $request = @{
            Uri = "$base/$path"; Headers = $headers; Method = 'Get'
            TimeoutSec = 30; MaximumRedirection = 0; ErrorAction = 'Stop'
            Verbose = $false; Debug = $false
        }
        if ($Energy) {
            # SmartTub's energyUsage POST is a data query, not a control action.
            $end = [DateTime]::UtcNow.Date
            $request.Method = 'Post'
            $request.ContentType = 'application/json'
            $request.Body = @{ start = $end.AddDays(-1).ToString('yyyy-MM-dd'); end = $end.ToString('yyyy-MM-dd'); interval = 'DAY' } | ConvertTo-Json -Compress
        }
        $payload = Invoke-RestMethod @request
        return [pscustomobject]@{ ok = $true; payload = $payload }
    } catch {
        # Never log exception bodies, request URIs, headers or authentication data.
        $statusCode = $null
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode) { $statusCode = [int]$_.Exception.Response.StatusCode }
        if ($statusCode -in @(401,429)) { $script:stopReason = "HTTP $statusCode; stopped to avoid repeated requests" }
        Write-Host "  $label unavailable (HTTP status: $statusCode)." -ForegroundColor Yellow
        return [pscustomobject]@{ ok = $false; result = 'unavailable'; httpStatus = $statusCode }
    }
}

function Get-AccountId($identity) {
    if ($identity -isnot [string]) { throw 'Sign-in did not return an identity token.' }
    $parts = $identity.Split('.')
    if ($parts.Count -ne 3) { throw 'Unexpected identity token.' }
    $encoded = $parts[1].Replace('-', '+').Replace('_', '/')
    while ($encoded.Length % 4) { $encoded += '=' }
    $claims = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encoded)) | ConvertFrom-Json
    $id = $claims.'custom:account_id'
    if (-not (Test-ResourceId $id)) { throw 'Sign-in did not return a usable account identifier.' }
    return [string]$id
}

function Invoke-SelfTest {
    $fixture = @'
{"id":"private-spa-id","brand":"Jacuzzi","model":"J-19","serialNumber":"PRIVATE_SERIAL","email":"private@example.com","lastWifi":{"ssid":"PRIVATE_WIFI","strength":72},"lights":[{"zone":1,"zoneType":"INTERIOR","mode":"RED","intensity":50,"newCapability":true},{"zone":2,"zoneType":"EXTERIOR","mode":"ON","intensity":100},{"zone":3,"zoneType":"EXTERIOR","mode":"OFF","intensity":0}],"pumps":[{"id":1,"type":"JET","speed":"TWO_SPEED","state":"LOW"}],"sensors":[{"address":"PRIVATE_ADDRESS","type":"COVER","magnet":true}]}
'@ | ConvertFrom-Json
    $zones = New-AliasMap
    $pumps = New-AliasMap
    $r = Get-EndpointReport $fixture 'fullStatus' $zones $pumps
    $json = $r | ConvertTo-Json -Depth 40
    if ($r.lights.lightingGroups.interior -ne 1 -or $r.lights.lightingGroups.exterior -ne 2) { throw 'Lighting count test failed.' }
    if ($r.pumps.rows[0].integrationEntity -ne 'select') { throw 'Pump classification test failed.' }
    if ($json -match 'PRIVATE_|private-spa-id|private@example.com') { throw 'Privacy test failed.' }
    if ($json -notmatch 'newCapability') { throw 'Schema discovery test failed.' }
    $missing = Get-Equipment $null 'lights' $zones
    $empty = Get-Equipment @() 'lights' $zones
    if ($missing.inventory -ne 'missing_or_not_array' -or $empty.lightingGroups.distinctReportedZoneIds -ne 0) { throw 'Missing/empty test failed.' }
    $dupes = '{"lights":[{"zone":1,"zoneType":"INTERIOR"},{"zone":"1","zoneType":"EXTERIOR"}]}' | ConvertFrom-Json
    $d = Get-Equipment $dupes.lights 'lights' $zones
    if ($d.lightingGroups.duplicateZoneIds -ne 1 -or $d.lightingGroups.unknownOrAmbiguous -ne 1) { throw 'Duplicate test failed.' }
    Write-Host 'Offline self-test passed.' -ForegroundColor Green
}

if ($SelfTest) { Invoke-SelfTest; return }

Write-Host ''
Write-Host 'SmartTub Enhanced - Capability Diagnostic' -ForegroundColor Cyan
Write-Host 'Read-only. This checks your linked spas and creates a shareable diagnostic log.'
Write-Host 'Your SmartTub login is sent only to api.smarttub.io. No settings are changed.'
Write-Host 'Review the report before sharing. It is not uploaded automatically.'
Write-Host ''
# Get-Credential can open a hidden Windows credential dialog in Windows Terminal.
# Read-Host keeps both prompts in the same terminal on PowerShell 5.1 and 7.
$email = (Read-Host 'SmartTub account email').Trim()
if ([string]::IsNullOrWhiteSpace($email)) { Write-Host 'Cancelled: no email entered.'; return }
$password = Read-Host 'SmartTub account password (hidden)' -AsSecureString
if ($null -eq $password -or $password.Length -eq 0) {
    if ($null -ne $password) { $password.Dispose() }
    Write-Host 'Cancelled: no password entered.'
    return
}
$credential = [System.Management.Automation.PSCredential]::new($email, $password)
Remove-Variable -Name email -ErrorAction SilentlyContinue

$report = [ordered]@{
    tool = 'SmartTub Enhanced capability diagnostic'
    reportVersion = 2
    integrationComparison = 'SmartTub Enhanced 1.2.5'
    notes = @(
        'One-time read of known API endpoints; not an enumeration of undocumented endpoints.'
        'Unknown fields are represented by schema/type; values are omitted unless explicitly selected operational fields.'
        'Reported zones and effects are not proof of independent physical operation.'
        'Numeric zone/pump IDs are local equipment numbers; other IDs are omitted or pseudonymized.'
        'Review before sending: model, operating state and schema are intentionally included.'
    )
    discovery = 'not_started'
    spas = @()
}
$oldTls = [Net.ServicePointManager]::SecurityProtocol
try {
    if ($PSVersionTable.PSVersion.Major -lt 6) {
        [Net.ServicePointManager]::SecurityProtocol = $oldTls -bor [Net.SecurityProtocolType]::Tls12
    }
    Write-Host 'Signing in...'
    $body = @{ username = $credential.UserName; password = $credential.GetNetworkCredential().Password } | ConvertTo-Json -Compress
    try {
        $login = Invoke-RestMethod -Uri "$base/idp/signin" -Method Post -ContentType 'application/json' -Headers @{ Accept = 'application/json' } -Body $body -TimeoutSec 30 -MaximumRedirection 0 -ErrorAction Stop -Verbose:$false -Debug:$false
        $script:accessToken = $login.token.access_token
        if ($script:accessToken -isnot [string] -or $script:accessToken -cnotmatch '^[!-~]+$') { throw 'Invalid session.' }
        $accountId = Get-AccountId $login.token.id_token
    } catch {
        Write-Host 'Sign-in failed. Check your SmartTub account, password and internet connection.' -ForegroundColor Red
        return
    } finally {
        if ($null -ne $password) { $password.Dispose() }
        Remove-Variable -Name body,login,credential,password -ErrorAction SilentlyContinue
    }
    Write-Host 'Signed in successfully.' -ForegroundColor Green

    $ids = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $owner = [Uri]::EscapeDataString($accountId)
    $page = 0; $pages = 1; $expectedTotal = $null
    $report.discovery = 'complete'
    do {
        $r = Invoke-Read ("spas?ownerId=$owner&page=$page") 'linked spa inventory'
        if (-not $r.ok -or -not (Test-Object $r.payload) -or $r.payload.content -isnot [array]) {
            $report.discovery = 'incomplete'; break
        }
        $p = $r.payload
        if ($null -ne $p.number -and $p.number -ne $page) { $report.discovery = 'incomplete'; break }
        if ($null -ne $p.numberOfElements -and $p.numberOfElements -ne $p.content.Count) { $report.discovery = 'incomplete'; break }
        if ($page -eq 0) {
            if ($null -ne $p.totalPages) { $pages = $p.totalPages }
            $expectedTotal = $p.totalElements
            if ($pages -isnot [int] -and $pages -isnot [long]) { $report.discovery = 'incomplete'; break }
            if ($pages -lt 0 -or $pages -gt 25 -or ($pages -eq 0 -and $p.content.Count -gt 0)) { $report.discovery = 'incomplete'; break }
        } elseif (($null -ne $p.totalPages -and $p.totalPages -ne $pages) -or ($null -ne $p.totalElements -and $p.totalElements -ne $expectedTotal)) {
            $report.discovery = 'incomplete'; break
        }
        foreach ($item in $p.content) {
            if (-not (Test-ResourceId $item.id) -or -not $ids.Add([string]$item.id)) { $report.discovery = 'incomplete' }
        }
        if (($page + 1 -lt $pages -and ($p.last -eq $true -or $p.content.Count -eq 0)) -or ($page + 1 -ge $pages -and $p.last -eq $false)) { $report.discovery = 'incomplete'; break }
        $page++
    } while ($page -lt $pages -and -not $script:stopReason)
    if ($null -ne $expectedTotal -and $expectedTotal -ne $ids.Count) { $report.discovery = 'incomplete' }

    $index = 0
    foreach ($id in $ids) {
        $index++
        Write-Host "Checking spa $index of $($ids.Count)..." -ForegroundColor Cyan
        $spaPath = 'spas/' + [Uri]::EscapeDataString($id)
        $zoneAliases = New-AliasMap
        $pumpAliases = New-AliasMap
        $spaReport = [ordered]@{ spa = $index; endpoints = [ordered]@{} }
        foreach ($endpoint in @('details','fullStatus','lights','pumps','status','reminders','errors','debugStatus','energyUsage')) {
            $path = if ($endpoint -eq 'details') { $spaPath } else { "$spaPath/$endpoint" }
            $read = Invoke-Read $path $endpoint -Energy:($endpoint -eq 'energyUsage')
            if ($read.ok) {
                if ($endpoint -eq 'details' -and [string]$read.payload.id -cne $id) {
                    $spaReport.endpoints[$endpoint] = [ordered]@{ result = 'unexpected_identity' }
                } else {
                    $spaReport.endpoints[$endpoint] = Get-EndpointReport $read.payload $endpoint $zoneAliases $pumpAliases
                }
            } else {
                $spaReport.endpoints[$endpoint] = [ordered]@{ result = $read.result; httpStatus = $read.httpStatus; reason = $read.reason }
            }
        }
        $report.spas += $spaReport
    }
    if ($script:stopReason) { $report['collectionStopped'] = $script:stopReason }
} catch {
    # Never echo exception text or raw payloads to the console or shareable log.
    $report['collectionStopped'] = 'Unexpected error; partial report only.'
    Write-Host 'Collection stopped unexpectedly. Saving the available report.' -ForegroundColor Yellow
} finally {
    $script:accessToken = $null
    if ($null -ne $password) { $password.Dispose() }
    Remove-Variable -Name accountId,owner,credential,password,email,body,login,ids,id,spaPath,r,p,read,item -ErrorAction SilentlyContinue
    [Net.ServicePointManager]::SecurityProtocol = $oldTls
}

$json = $report | ConvertTo-Json -Depth 50
$filename = 'SmartTub-Enhanced-Diagnostic-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.log'
$logPath = Join-Path $HOME $filename
try {
    $json | Set-Content -LiteralPath $logPath -Encoding UTF8
    Write-Host ''
    Write-Host "Log saved: $logPath" -ForegroundColor Green
} catch {
    Write-Host 'Could not save the log in your home folder; you can still copy the report below.' -ForegroundColor Yellow
}
Write-Host ''
Write-Host '----- BEGIN SHAREABLE SMARTTUB REPORT -----' -ForegroundColor Cyan
Write-Output $json
Write-Host '----- END SHAREABLE SMARTTUB REPORT -----' -ForegroundColor Cyan
Write-Host 'Review the log or copy the report above and attach it to the GitHub issue. Never share passwords or tokens.'
