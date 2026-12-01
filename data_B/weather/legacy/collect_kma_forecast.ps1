param()
$ErrorActionPreference = 'Stop'

# KMA short-term forecast collector for the 21 target mountains (M003 excluded).
# The service key is read only from KMA_SERVICE_KEY and is never printed or written.
$OutputRoot = $PSScriptRoot
$OutputsRoot = Split-Path -Parent $PSScriptRoot
$UniqueGridPath = Join-Path $OutputsRoot 'qa_corrected_no_m003\seoul_kma_unique_grids_21.csv'
$MountainLookupPath = Join-Path $OutputsRoot 'qa_corrected_no_m003\seoul_kma_grid_lookup_21.csv'
$Endpoint = 'https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst'
$RowsPerRequest = 9999
$AvailabilityLagMinutes = 10
$ForecastCategories = @('TMP','TMN','TMX','SKY','PTY','PCP','POP','REH','WSD','VEC','UUU','VVV','SNO','WAV')

function Write-SafeCsv {
    param([string]$Path, [object[]]$Rows)
    if ($Rows.Count -gt 0) {
        $Rows | Export-Csv -LiteralPath $Path -NoTypeInformation -Encoding UTF8
    } else {
        '"status"' | Set-Content -LiteralPath $Path -Encoding UTF8
    }
}

function Get-KstNow {
    $tz = [TimeZoneInfo]::FindSystemTimeZoneById('Korea Standard Time')
    return [TimeZoneInfo]::ConvertTime([DateTimeOffset]::UtcNow, $tz)
}

function Get-LatestAvailableIssue {
    param([DateTimeOffset]$NowKst, [int]$LagMinutes)
    $cutoff = $NowKst.AddMinutes(-$LagMinutes)
    $issueHours = @(2,5,8,11,14,17,20,23)
    for ($dayOffset = 0; $dayOffset -le 1; $dayOffset++) {
        $date = $cutoff.Date.AddDays(-$dayOffset)
        foreach ($hour in ($issueHours | Sort-Object -Descending)) {
            $candidate = [DateTimeOffset]::new($date.Year,$date.Month,$date.Day,$hour,0,0,$NowKst.Offset)
            if ($candidate -le $cutoff) {
                return [pscustomobject]@{
                    BaseDate = $candidate.ToString('yyyyMMdd')
                    BaseTime = $candidate.ToString('HHmm')
                    IssueLocal = $candidate.ToString('yyyy-MM-dd HH:mm:ss zzz')
                    CutoffLocal = $cutoff.ToString('yyyy-MM-dd HH:mm:ss zzz')
                    LagMinutes = $LagMinutes
                }
            }
        }
    }
    throw '최근 발표시각을 계산하지 못했습니다.'
}

function Remove-ServiceKeyText {
    param([string]$Text, [string]$ApiKey)
    if ($null -eq $Text) { return '' }
    $safe = $Text.Replace($ApiKey, '[REDACTED]')
    $encodedKey = [Uri]::EscapeDataString($ApiKey)
    if ($encodedKey -ne $ApiKey) { $safe = $safe.Replace($encodedKey, '[REDACTED]') }
    return $safe
}

function Get-SafeTransportErrorMessage {
    param([System.Exception]$Exception)

    # Never persist exception text from HttpClient. It can contain a request URI,
    # query string, or the service key. Return only a safe, structured summary.
    $current = $Exception
    while ($null -ne $current) {
        if ($current -is [System.Net.Sockets.SocketException]) {
            return 'Socket error: ' + [string]$current.SocketErrorCode
        }
        if ($current -is [System.Net.WebException]) {
            return 'Web error: ' + [string]$current.Status
        }
        if ($current -is [System.Security.Authentication.AuthenticationException]) {
            return 'TLS authentication failed.'
        }
        if ($current -is [System.Threading.Tasks.TaskCanceledException]) {
            return 'Request timed out or was canceled.'
        }
        $current = $current.InnerException
    }
    return 'Transport request failed; exception details redacted.'
}

function Invoke-KmaGridRequest {
    param(
        [string]$ApiKey,
        [string]$BaseDate,
        [string]$BaseTime,
        [string]$Nx,
        [string]$Ny,
        [string]$RawPath
    )

    $query = 'serviceKey=' + [Uri]::EscapeDataString($ApiKey) +
        '&numOfRows=' + $RowsPerRequest +
        '&pageNo=1&dataType=JSON' +
        '&base_date=' + [Uri]::EscapeDataString($BaseDate) +
        '&base_time=' + [Uri]::EscapeDataString($BaseTime) +
        '&nx=' + [Uri]::EscapeDataString($Nx) +
        '&ny=' + [Uri]::EscapeDataString($Ny)
    $uriBuilder = [UriBuilder]::new($Endpoint)
    $uriBuilder.Query = $query

    $requestTime = (Get-KstNow).ToString('yyyy-MM-ddTHH:mm:sszzz')
    $httpCode = 0
    $resultCode = ''
    $resultMsg = ''
    $totalCount = 0
    $items = @()
    $status = 'request_failed'
    $body = ''
    $transportExceptionType = ''
    $transportInnerExceptionType = ''
    $transportHResult = ''
    $transportErrorMessage = ''
    Add-Type -AssemblyName System.Net.Http -ErrorAction SilentlyContinue
    $client = [System.Net.Http.HttpClient]::new()
    try {
        $response = $client.GetAsync($uriBuilder.Uri).GetAwaiter().GetResult()
        $httpCode = [int]$response.StatusCode
        $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    } catch {
        # Keep only safe diagnostics. Never emit or persist the exception message.
        $transportException = $_.Exception
        $transportExceptionType = $transportException.GetType().FullName
        if ($null -ne $transportException.InnerException) {
            $transportInnerExceptionType = $transportException.InnerException.GetType().FullName
        }
        $transportHResult = ('0x{0:X8}' -f $transportException.HResult)
        $transportErrorMessage = Get-SafeTransportErrorMessage -Exception $transportException
        $body = ''
        $status = 'transport_error'
    } finally {
        $client.Dispose()
    }

    if ($body.Length -gt 0) {
        $safeBody = Remove-ServiceKeyText -Text $body -ApiKey $ApiKey
        [IO.File]::WriteAllText($RawPath, $safeBody, [Text.UTF8Encoding]::new($false))
        try {
            $json = $body | ConvertFrom-Json
            $apiResponse = $json.response
            if ($null -ne $apiResponse.header) {
                $resultCode = [string]$apiResponse.header.resultCode
                $resultMsg = Remove-ServiceKeyText -Text ([string]$apiResponse.header.resultMsg) -ApiKey $ApiKey
                $totalCount = [int]$apiResponse.body.totalCount
                if ($null -ne $apiResponse.body.items.item) {
                    $items = @($apiResponse.body.items.item)
                }
                if ($httpCode -ge 200 -and $httpCode -lt 300 -and $resultCode -eq '00') {
                    if ($items.Count -gt 0 -and $items.Count -ge $totalCount) {
                        $status = 'success'
                    } elseif ($items.Count -eq 0) {
                        $status = 'no_data'
                    } else {
                        $status = 'incomplete_response'
                    }
                } else {
                    $status = 'api_error'
                }
            } else {
                $status = 'unrecognized_response'
            }
        } catch {
            $status = 'unrecognized_response'
        }
    }

    return [pscustomobject]@{
        nx = $Nx
        ny = $Ny
        requested_base_date = $BaseDate
        requested_base_time = $BaseTime
        retrieved_at = $requestTime
        http_status = $httpCode
        result_code = $resultCode
        result_message = $resultMsg
        total_count = $totalCount
        returned_count = $items.Count
        request_status = $status
        transport_exception_type = $transportExceptionType
        transport_inner_exception_type = $transportInnerExceptionType
        transport_hresult = $transportHResult
        transport_error_message = $transportErrorMessage
        items = $items
    }
}

function New-RunRows {
    param(
        [object[]]$LookupRows,
        [hashtable]$GridResults,
        [string]$BaseDate,
        [string]$BaseTime,
        [string]$DefaultStatus
    )
    $rows = [Collections.Generic.List[object]]::new()
    foreach ($mountain in $LookupRows) {
        $key = [string]$mountain.grid_id
        $grid = $GridResults[$key]
        if ($null -eq $grid -or $grid.request_status -ne 'success') {
            $status = if ($null -ne $grid) { [string]$grid.request_status } else { $DefaultStatus }
            $retrieved = if ($null -ne $grid) { [string]$grid.retrieved_at } else { '' }
            $rows.Add([pscustomobject][ordered]@{
                mountain_id = [string]$mountain.mountain_id
                mountain_name = [string]$mountain.mountain_name
                latitude = [string]$mountain.latitude
                longitude = [string]$mountain.longitude
                nx = [string]$mountain.nx
                ny = [string]$mountain.ny
                grid_id = $key
                requested_base_date = $BaseDate
                requested_base_time = $BaseTime
                response_base_date = ''
                response_base_time = ''
                fcst_date = ''
                fcst_time = ''
                retrieved_at = $retrieved
                request_status = $status
                http_status = if ($null -ne $grid) { $grid.http_status } else { '' }
                result_code = if ($null -ne $grid) { $grid.result_code } else { '' }
                result_message = if ($null -ne $grid) { $grid.result_message } else { '' }
                TMP = ''; TMN = ''; TMX = ''; SKY = ''; PTY = ''; PCP = ''; POP = ''
                REH = ''; WSD = ''; VEC = ''; UUU = ''; VVV = ''; SNO = ''; WAV = ''
            })
            continue
        }

        $timeGroups = $grid.items | Group-Object -Property fcstDate,fcstTime
        foreach ($timeGroup in $timeGroups) {
            $first = $timeGroup.Group[0]
            $values = @{}
            foreach ($item in $timeGroup.Group) {
                $values[[string]$item.category] = [string]$item.fcstValue
            }
            $row = [ordered]@{
                mountain_id = [string]$mountain.mountain_id
                mountain_name = [string]$mountain.mountain_name
                latitude = [string]$mountain.latitude
                longitude = [string]$mountain.longitude
                nx = [string]$mountain.nx
                ny = [string]$mountain.ny
                grid_id = $key
                requested_base_date = $BaseDate
                requested_base_time = $BaseTime
                response_base_date = [string]$first.baseDate
                response_base_time = [string]$first.baseTime
                fcst_date = [string]$first.fcstDate
                fcst_time = [string]$first.fcstTime
                retrieved_at = [string]$grid.retrieved_at
                request_status = [string]$grid.request_status
                http_status = $grid.http_status
                result_code = [string]$grid.result_code
                result_message = [string]$grid.result_message
            }
            foreach ($category in $ForecastCategories) {
                $row[$category] = if ($values.ContainsKey($category)) { $values[$category] } else { '' }
            }
            foreach ($category in ($values.Keys | Where-Object { $_ -notin $ForecastCategories })) {
                $row[$category] = $values[$category]
            }
            $rows.Add([pscustomobject]$row)
        }
    }
    return $rows.ToArray()
}

# Check the credential before output creation or any network activity.
$apiKey = [Environment]::GetEnvironmentVariable('KMA_SERVICE_KEY','Process')
if ([string]::IsNullOrWhiteSpace($apiKey)) {
    throw 'KMA_SERVICE_KEY 환경변수가 없습니다. README.md의 로컬 설정 방법을 확인한 뒤 다시 실행하세요.'
}

if (-not (Test-Path -LiteralPath $UniqueGridPath) -or -not (Test-Path -LiteralPath $MountainLookupPath)) {
    throw '필요한 입력 CSV를 찾지 못했습니다.'
}
$uniqueGrids = @(Import-Csv -LiteralPath $UniqueGridPath -Encoding UTF8)
$mountainLookup = @(Import-Csv -LiteralPath $MountainLookupPath -Encoding UTF8)
if ($uniqueGrids.Count -ne 14 -or $mountainLookup.Count -ne 21) {
    throw '입력 건수가 예상과 다릅니다. 고유 격자 14개와 산별 연결 21행이 필요합니다.'
}
if (@($mountainLookup | Where-Object { $_.mountain_id -eq 'M003' }).Count -gt 0) {
    throw 'M003이 입력 연결표에 남아 있습니다. M003 제외 파생본을 사용하세요.'
}
$gridIdsFromLookup = @($mountainLookup | Select-Object -ExpandProperty grid_id -Unique | Sort-Object)
$gridIdsFromUnique = @($uniqueGrids | Select-Object -ExpandProperty grid_id -Unique | Sort-Object)
if (($gridIdsFromLookup -join '|') -ne ($gridIdsFromUnique -join '|')) {
    throw '산별 연결표와 고유 격자표의 grid_id 목록이 일치하지 않습니다.'
}

$nowKst = Get-KstNow
$issue = Get-LatestAvailableIssue -NowKst $nowKst -LagMinutes $AvailabilityLagMinutes
$runName = $nowKst.ToString('yyyyMMdd_HHmmss')
$runPath = Join-Path $OutputRoot ('runs\' + $runName)
$suffix = 1
while (Test-Path -LiteralPath $runPath) {
    $runPath = Join-Path $OutputRoot ('runs\' + $runName + '_' + $suffix)
    $suffix++
}
$rawPath = Join-Path $runPath 'raw_responses'
New-Item -ItemType Directory -Path $rawPath -Force | Out-Null

# One sample grid first. Only proceed to the other 13 after a valid response.
$gridResults = @{}
$firstGrid = $uniqueGrids | Sort-Object grid_id | Select-Object -First 1
$firstRaw = Join-Path $rawPath ('response_' + $firstGrid.grid_id + '.txt')
$sample = Invoke-KmaGridRequest -ApiKey $apiKey -BaseDate $issue.BaseDate -BaseTime $issue.BaseTime -Nx ([string]$firstGrid.nx) -Ny ([string]$firstGrid.ny) -RawPath $firstRaw
$gridResults[[string]$firstGrid.grid_id] = $sample
$sampleSucceeded = $sample.request_status -eq 'success'

if ($sampleSucceeded) {
    foreach ($grid in ($uniqueGrids | Where-Object { $_.grid_id -ne $firstGrid.grid_id } | Sort-Object grid_id)) {
        $rawFile = Join-Path $rawPath ('response_' + $grid.grid_id + '.txt')
        $gridResults[[string]$grid.grid_id] = Invoke-KmaGridRequest -ApiKey $apiKey -BaseDate $issue.BaseDate -BaseTime $issue.BaseTime -Nx ([string]$grid.nx) -Ny ([string]$grid.ny) -RawPath $rawFile
    }
}

$defaultStatus = if ($sampleSucceeded) { 'request_not_made' } else { 'sample_grid_failed_no_bulk_requests' }
$forecastRows = @(New-RunRows -LookupRows $mountainLookup -GridResults $gridResults -BaseDate $issue.BaseDate -BaseTime $issue.BaseTime -DefaultStatus $defaultStatus)
$gridStatusRows = foreach ($grid in ($uniqueGrids | Sort-Object grid_id)) {
    $result = $gridResults[[string]$grid.grid_id]
    if ($null -eq $result) {
        [pscustomobject]@{
            grid_id = [string]$grid.grid_id; nx = [string]$grid.nx; ny = [string]$grid.ny
            requested_base_date = $issue.BaseDate; requested_base_time = $issue.BaseTime
            retrieved_at = ''; request_status = 'sample_grid_failed_no_bulk_requests'
            http_status = ''; result_code = ''; result_message = ''; total_count = ''; returned_count = ''
            transport_exception_type = ''; transport_inner_exception_type = ''; transport_hresult = ''; transport_error_message = ''
        }
    } else {
        [pscustomobject]@{
            grid_id = [string]$grid.grid_id; nx = [string]$grid.nx; ny = [string]$grid.ny
            requested_base_date = $result.requested_base_date; requested_base_time = $result.requested_base_time
            retrieved_at = $result.retrieved_at; request_status = $result.request_status
            http_status = $result.http_status; result_code = $result.result_code
            result_message = $result.result_message; total_count = $result.total_count; returned_count = $result.returned_count
            transport_exception_type = $result.transport_exception_type
            transport_inner_exception_type = $result.transport_inner_exception_type
            transport_hresult = $result.transport_hresult
            transport_error_message = $result.transport_error_message
        }
    }
}
$runInfo = [pscustomobject]@{
    run_id = $runName
    created_at = $nowKst.ToString('yyyy-MM-ddTHH:mm:sszzz')
    requested_base_date = $issue.BaseDate
    requested_base_time = $issue.BaseTime
    issue_time_kst = $issue.IssueLocal
    availability_cutoff_kst = $issue.CutoffLocal
    availability_lag_minutes = $issue.LagMinutes
    unique_grid_count = $uniqueGrids.Count
    mountain_count = $mountainLookup.Count
    sample_grid_id = [string]$firstGrid.grid_id
    sample_request_status = $sample.request_status
    bulk_requests_started = [bool]$sampleSucceeded
}
Write-SafeCsv -Path (Join-Path $runPath 'seoul_mountain_forecast.csv') -Rows $forecastRows
Write-SafeCsv -Path (Join-Path $runPath 'grid_request_status.csv') -Rows @($gridStatusRows)
$runInfo | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $runPath 'run_metadata.json') -Encoding UTF8
Write-Output ('Run folder: ' + $runPath)
Write-Output ('Base issue: ' + $issue.BaseDate + ' ' + $issue.BaseTime + ' KST')
Write-Output ('Unique grids requested: ' + @($gridResults.Keys).Count + ' / ' + $uniqueGrids.Count)
Write-Output ('Mountain forecast rows: ' + $forecastRows.Count)
Write-Output ('Failed or incomplete grid requests: ' + @($gridStatusRows | Where-Object { $_.request_status -ne 'success' }).Count)