$ErrorActionPreference = 'Stop'
$base = 'C:\Users\lucyp\OneDrive\Desktop\빅데프 팀원'
$outDir = 'C:\Users\lucyp\Documents\Codex\2026-10-31\new-chat\outputs\qa_corrected_no_m003'
$zonesPath = Join-Path $base 'seoul_named_mountain_park_zones_22.geojson'
$coordsPath = 'C:\Users\lucyp\OneDrive\문서\카카오톡 받은 파일\seoul_mountain_weather_coordinates_22.csv'
$geoPath = Join-Path $outDir 'seoul_mountain_trails_clipped.geojson'
$summaryPath = Join-Path $outDir 'seoul_mountain_trail_summary.csv'
$notesPath = Join-Path $outDir 'seoul_trail_spatial_preprocessing.md'

Add-Type -AssemblyName System.IO.Compression.FileSystem
$inv = [Globalization.CultureInfo]::InvariantCulture
$a = 6378137.0
$e2 = 0.006694380022900787
$ep2 = $e2 / (1.0 - $e2)
$lat0 = 38.0 * [Math]::PI / 180.0
$lon0 = 127.0 * [Math]::PI / 180.0
$k0 = 1.0
$fe = 200000.0
$fn = 600000.0

$fastClipSource = @'
using System;
using System.Collections.Generic;
public static class FastClip {
    static double Cross(double ax,double ay,double bx,double by) { return ax*by-ay*bx; }
    static bool RingContains(double x,double y,double[][] ring) {
        bool inside=false;
        for(int i=0,j=ring.Length-1;i<ring.Length;j=i++) {
            double x1=ring[i][0],y1=ring[i][1],x2=ring[j][0],y2=ring[j][1];
            double cross=(x-x1)*(y2-y1)-(y-y1)*(x2-x1);
            if(Math.Abs(cross)<1e-7 && x>=Math.Min(x1,x2)-1e-7 && x<=Math.Max(x1,x2)+1e-7 && y>=Math.Min(y1,y2)-1e-7 && y<=Math.Max(y1,y2)+1e-7) return true;
            if((y1>y)!=(y2>y) && x<(x2-x1)*(y-y1)/(y2-y1)+x1) inside=!inside;
        }
        return inside;
    }
    static bool Contains(double x,double y,double[][][] polygon) {
        if(polygon.Length==0 || !RingContains(x,y,polygon[0])) return false;
        for(int r=1;r<polygon.Length;r++) if(RingContains(x,y,polygon[r])) return false;
        return true;
    }
    public static List<double[][]> Clip(double[][] line,double[][][] polygon) {
        var result=new List<double[][]>(); var current=new List<double[]>();
        for(int s=0;s<line.Length-1;s++) {
            double x0=line[s][0],y0=line[s][1],dx=line[s+1][0]-x0,dy=line[s+1][1]-y0;
            if(Math.Abs(dx)+Math.Abs(dy)<1e-10) continue;
            double minx=Math.Min(x0,x0+dx),maxx=Math.Max(x0,x0+dx),miny=Math.Min(y0,y0+dy),maxy=Math.Max(y0,y0+dy);
            var ts=new List<double>{0.0,1.0};
            foreach(var ring in polygon) for(int e=0;e<ring.Length-1;e++) {
                var a=ring[e];var b=ring[e+1];
                if(Math.Max(a[0],b[0])<minx || Math.Min(a[0],b[0])>maxx || Math.Max(a[1],b[1])<miny || Math.Min(a[1],b[1])>maxy) continue;
                double ex=b[0]-a[0],ey=b[1]-a[1],den=Cross(dx,dy,ex,ey),qx=a[0]-x0,qy=a[1]-y0;
                if(Math.Abs(den)>1e-12) { double t=Cross(qx,qy,ex,ey)/den,u=Cross(qx,qy,dx,dy)/den; if(t>=-1e-10 && t<=1+1e-10 && u>=-1e-10 && u<=1+1e-10) ts.Add(Math.Max(0,Math.Min(1,t))); }
                else if(Math.Abs(Cross(qx,qy,dx,dy))<1e-7) { double dd=dx*dx+dy*dy;ts.Add(Math.Max(0,Math.Min(1,(qx*dx+qy*dy)/dd)));double rx=b[0]-x0,ry=b[1]-y0;ts.Add(Math.Max(0,Math.Min(1,(rx*dx+ry*dy)/dd))); }
            }
            ts.Sort(); var unique=new List<double>(); foreach(double t in ts) if(unique.Count==0 || Math.Abs(t-unique[unique.Count-1])>1e-10) unique.Add(t);
            for(int k=0;k<unique.Count-1;k++) {
                double t0=unique[k],t1=unique[k+1];if(t1-t0<1e-12) continue;double tm=(t0+t1)/2;
                if(Contains(x0+tm*dx,y0+tm*dy,polygon)) {
                    var c0=new double[]{x0+t0*dx,y0+t0*dy};var c1=new double[]{x0+t1*dx,y0+t1*dy};
                    if(current.Count==0) current.Add(c0);
                    else { var last=current[current.Count-1];if(Math.Abs(last[0]-c0[0])>1e-6 || Math.Abs(last[1]-c0[1])>1e-6) {if(current.Count>=2) result.Add(current.ToArray());current.Clear();current.Add(c0);} }
                    current.Add(c1);
                } else if(current.Count>0) {if(current.Count>=2) result.Add(current.ToArray());current.Clear();}
            }
        }
        if(current.Count>=2) result.Add(current.ToArray());return result;
    }
}
'@
Add-Type -TypeDefinition $fastClipSource -Language CSharp

function MeridionalArc([double]$phi) {
    $e4 = $script:e2 * $script:e2; $e6 = $e4 * $script:e2
    return $script:a * ((1-$script:e2/4-3*$e4/64-5*$e6/256)*$phi - (3*$script:e2/8+3*$e4/32+45*$e6/1024)*[Math]::Sin(2*$phi) + (15*$e4/256+45*$e6/1024)*[Math]::Sin(4*$phi) - (35*$e6/3072)*[Math]::Sin(6*$phi))
}
$m0 = MeridionalArc $lat0

function ToXY([double]$lon, [double]$lat) {
    $phi = $lat * [Math]::PI / 180.0; $lam = $lon * [Math]::PI / 180.0
    $sin = [Math]::Sin($phi); $cos = [Math]::Cos($phi); $tan = [Math]::Tan($phi)
    $n = $script:a / [Math]::Sqrt(1-$script:e2*$sin*$sin); $t = $tan*$tan; $c = $script:ep2*$cos*$cos; $aa = ($lam-$script:lon0)*$cos
    $x = $script:fe + $script:k0*$n*($aa+(1-$t+$c)*[Math]::Pow($aa,3)/6+(5-18*$t+$t*$t+72*$c-58*$script:ep2)*[Math]::Pow($aa,5)/120)
    $y = $script:fn + $script:k0*( (MeridionalArc $phi)-$script:m0 + $n*$tan*($aa*$aa/2+(5-$t+9*$c+4*$c*$c)*[Math]::Pow($aa,4)/24+(61-58*$t+$t*$t+600*$c-330*$script:ep2)*[Math]::Pow($aa,6)/720))
    return ,@($x,$y)
}

function ToLonLat([double]$x, [double]$y) {
    $mu = ($script:m0 + ($y-$script:fn)/$script:k0) / ($script:a*(1-$script:e2/4-3*$script:e2*$script:e2/64-5*[Math]::Pow($script:e2,3)/256))
    $e1 = (1-[Math]::Sqrt(1-$script:e2))/(1+[Math]::Sqrt(1-$script:e2))
    $p1 = $mu+(3*$e1/2-27*[Math]::Pow($e1,3)/32)*[Math]::Sin(2*$mu)+(21*$e1*$e1/16-55*[Math]::Pow($e1,4)/32)*[Math]::Sin(4*$mu)+151*[Math]::Pow($e1,3)/96*[Math]::Sin(6*$mu)+1097*[Math]::Pow($e1,4)/512*[Math]::Sin(8*$mu)
    $sin=[Math]::Sin($p1); $cos=[Math]::Cos($p1); $tan=[Math]::Tan($p1)
    $n1=$script:a/[Math]::Sqrt(1-$script:e2*$sin*$sin); $r1=$script:a*(1-$script:e2)/[Math]::Pow(1-$script:e2*$sin*$sin,1.5)
    $t1=$tan*$tan; $c1=$script:ep2*$cos*$cos; $d=($x-$script:fe)/($n1*$script:k0)
    $phi=$p1-($n1*$tan/$r1)*($d*$d/2-(5+3*$t1+10*$c1-4*$c1*$c1-9*$script:ep2)*[Math]::Pow($d,4)/24+(61+90*$t1+298*$c1+45*$t1*$t1-252*$script:ep2-3*$c1*$c1)*[Math]::Pow($d,6)/720)
    $lam=$script:lon0+($d-(1+2*$t1+$c1)*[Math]::Pow($d,3)/6+(5-2*$c1+28*$t1-3*$c1*$c1+8*$script:ep2+24*$t1*$t1)*[Math]::Pow($d,5)/120)/$cos
    return ,@(([double]$lam*180/[Math]::PI),([double]$phi*180/[Math]::PI))
}

function PointOnRing([double]$x,[double]$y,$ring) {
    $inside=$false
    for($i=0;$i -lt $ring.Count;$i++) {
        $j=if($i -eq 0){$ring.Count-1}else{$i-1}
        $p=$ring[$i];$q=$ring[$j];$dx=[double]$q[0]-[double]$p[0];$dy=[double]$q[1]-[double]$p[1]
        $cross=($x-[double]$p[0])*$dy-($y-[double]$p[1])*$dx
        if([Math]::Abs($cross) -lt 1e-7 -and $x -ge [Math]::Min([double]$p[0],[double]$q[0])-1e-7 -and $x -le [Math]::Max([double]$p[0],[double]$q[0])+1e-7 -and $y -ge [Math]::Min([double]$p[1],[double]$q[1])-1e-7 -and $y -le [Math]::Max([double]$p[1],[double]$q[1])+1e-7) { return $true }
        if((([double]$p[1] -gt $y) -ne ([double]$q[1] -gt $y)) -and ($x -lt (([double]$q[0]-[double]$p[0])*($y-[double]$p[1])/([double]$q[1]-[double]$p[1])+[double]$p[0]))) { $inside = -not $inside }
    }
    return $inside
}

function InPolygon([double]$x,[double]$y,$polygon) {
    if(-not (PointOnRing $x $y $polygon[0])) { return $false }
    for($h=1;$h -lt $polygon.Count;$h++) { if(PointOnRing $x $y $polygon[$h]) { return $true }; if((PointInStrictRing $x $y $polygon[$h])) { return $false } }
    return $true
}
function PointInStrictRing([double]$x,[double]$y,$ring) {
    $inside=$false
    for($i=0;$i -lt $ring.Count;$i++) { $j=if($i -eq 0){$ring.Count-1}else{$i-1};$p=$ring[$i];$q=$ring[$j]; if((([double]$p[1] -gt $y) -ne ([double]$q[1] -gt $y)) -and ($x -lt (([double]$q[0]-[double]$p[0])*($y-[double]$p[1])/([double]$q[1]-[double]$p[1])+[double]$p[0]))) { $inside=-not $inside } }
    return $inside
}

function ClipPath($path,$polygons) {
    $parts=[Collections.Generic.List[object]]::new()
    foreach($poly in $polygons){foreach($piece in [FastClip]::Clip([double[][]]$path,[double[][][]]$poly)){if($piece.Length -ge 2){$parts.Add($piece)}}}
    return ,$parts.ToArray()
}

function CsvQ($v) { if($null -eq $v){return '""'}; return '"'+([string]$v).Replace('"','""')+'"' }

$zonesJson = Get-Content -LiteralPath $zonesPath -Raw -Encoding UTF8 | ConvertFrom-Json
$zones = @()
foreach($f in $zonesJson.features) {
    $polys = [Collections.Generic.List[double[][][]]]::new();$polysWgs=[Collections.Generic.List[double[][][]]]::new()
    $srcPolys = [Collections.Generic.List[object]]::new()
    if($f.geometry.type -eq 'Polygon') { $srcPolys.Add($f.geometry.coordinates) } else { foreach($sp0 in $f.geometry.coordinates) { $srcPolys.Add($sp0) } }
    foreach($sp in $srcPolys) { $poly=[Collections.Generic.List[double[][]]]::new();$polyWgs=[Collections.Generic.List[double[][]]]::new(); foreach($ring in $sp) { $pr=[Collections.Generic.List[double[]]]::new();$prWgs=[Collections.Generic.List[double[]]]::new(); foreach($xy in $ring) { $pr.Add([double[]](ToXY ([double]$xy[0]) ([double]$xy[1])));$prWgs.Add([double[]]@([double]$xy[0],[double]$xy[1])) }; $poly.Add($pr.ToArray());$polyWgs.Add($prWgs.ToArray()) }; $polys.Add($poly.ToArray());$polysWgs.Add($polyWgs.ToArray()) }
    $allx=@();$ally=@();foreach($po in $polys){foreach($ri in $po){foreach($pt in $ri){$allx += [double]$pt[0];$ally += [double]$pt[1]}}}
    $zones += [pscustomobject]@{ id=[string]$f.properties.mountain_id; name=[string]$f.properties.mountain_name; polygons=$polys.ToArray(); polygons_wgs=$polysWgs.ToArray(); source_feature=$f; minx=($allx|Measure-Object -Minimum).Minimum;maxx=($allx|Measure-Object -Maximum).Maximum;miny=($ally|Measure-Object -Minimum).Minimum;maxy=($ally|Measure-Object -Maximum).Maximum }
}
# M003은 대상 산 목록 오류로 확인되어 파생 처리 대상에서 제외합니다.
$zones = @($zones | Where-Object { $_.id -ne 'M003' })
$coordRows = Import-Csv -LiteralPath $coordsPath -Encoding UTF8
$coordById=@{}; foreach($r in $coordRows){$coordById[[string]$r.mountain_id]=$r}
$stats=@{}; foreach($z in $zones){$stats[$z.id]=[ordered]@{ mountain_id=$z.id;mountain_name=$z.name;matched_route_features=0;matched_source_segments=0;clipped_parts=0;clipped_length_m=0.0;source_mountain_names='';source_mountain_codes='';match_status='zero_spatial_intersection' }}

$writer=[IO.StreamWriter]::new($geoPath,$false,[Text.UTF8Encoding]::new($false));$writer.Write('{"type":"FeatureCollection","name":"seoul_mountain_trails_clipped","crs":{"type":"name","properties":{"name":"urn:ogc:def:crs:OGC:1.3:CRS84"}},"features":[')
$firstOut=$true;$allNames=@{};$allCodes=@{};$sourceFeatureTotal=0;$clippedTotal=0;$partSerial=0
$archives=Get-ChildItem -LiteralPath (Join-Path $base 'mountain') -Filter '*_geojson.zip' | Where-Object {$_.BaseName -match '^11'} | Sort-Object Name
foreach($archive in $archives) {
    $zip=[IO.Compression.ZipFile]::OpenRead($archive.FullName)
    try {
        $jsonEntries=$zip.Entries | Where-Object {$_.Name -like '*.json'}
        foreach($routeEntry in $jsonEntries) {
        $reader=[IO.StreamReader]::new($routeEntry.Open(),[Text.Encoding]::UTF8);try{$routeDoc=$reader.ReadToEnd()|ConvertFrom-Json}finally{$reader.Dispose()}
        if($routeDoc.geometryType -ne 'esriGeometryPolyline'){continue}
        foreach($feature in $routeDoc.features) {
            $sourceFeatureTotal++
            $attrs=[ordered]@{};foreach($prop in $feature.attributes.PSObject.Properties){$attrs[$prop.Name]=$prop.Value}
            $sourceCode=[string]$attrs['MNTN_CODE'];$sourceName=[string]$attrs['MNTN_NM'];$sourceId=[string]$attrs['PMNTN_SN']
            if($sourceName){$allNames[$sourceName]=$true};if($sourceCode){$allCodes[$sourceCode]=$true}
            $paths=[Collections.Generic.List[double[][]]]::new();foreach($rawPath in $feature.geometry.paths){$path=[Collections.Generic.List[double[]]]::new();foreach($pt in $rawPath){if($pt -is [string]){$xy=$pt -split '\s+'}else{$xy=$pt};if($xy.Count -ge 2){$path.Add([double[]]@([double]::Parse([string]$xy[0],$inv),[double]::Parse([string]$xy[1],$inv)))}};if($path.Count -ge 2){$paths.Add($path.ToArray())}}
            $px=@();$py=@();foreach($pa in $paths){foreach($pt in $pa){$px += [double]$pt[0];$py += [double]$pt[1]}};$lineMinX=($px|Measure-Object -Minimum).Minimum;$lineMaxX=($px|Measure-Object -Maximum).Maximum;$lineMinY=($py|Measure-Object -Minimum).Minimum;$lineMaxY=($py|Measure-Object -Maximum).Maximum
            foreach($z in $zones) {
                if($lineMaxX -lt $z.minx -or $lineMinX -gt $z.maxx -or $lineMaxY -lt $z.miny -or $lineMinY -gt $z.maxy){continue}
                $partsForZone=[Collections.Generic.List[object]]::new()
                foreach($path in $paths){foreach($piece in (ClipPath $path $z.polygons)){if($piece.Length -ge 2){$partsForZone.Add($piece)}}}
                if($partsForZone.Count -eq 0){continue}
                $finalParts=[Collections.Generic.List[object]]::new()
                foreach($piece in $partsForZone){
                    $dense=[Collections.Generic.List[double[]]]::new();$dense.Add([double[]]@([double]$piece[0][0],[double]$piece[0][1]))
                    for($si=0;$si -lt $piece.Length-1;$si++){$x0=[double]$piece[$si][0];$y0=[double]$piece[$si][1];$dx=[double]$piece[$si+1][0]-$x0;$dy=[double]$piece[$si+1][1]-$y0;$segLen=[Math]::Sqrt($dx*$dx+$dy*$dy);$steps=[int][Math]::Ceiling($segLen/5.0);if($steps -lt 1){$steps=1};for($di=1;$di -le $steps;$di++){$t=[double]$di/[double]$steps;$nx=[double]$x0+([double]$t*[double]$dx);$ny=[double]$y0+([double]$t*[double]$dy);$dense.Add([double[]]@($nx,$ny))}}
                    $wgsPath=[Collections.Generic.List[double[]]]::new();foreach($xy in $dense){$wgsPath.Add([double[]](ToLonLat ([double]$xy[0]) ([double]$xy[1])))}
                    foreach($polyWgs in $z.polygons_wgs){foreach($finalPiece in [FastClip]::Clip($wgsPath.ToArray(),[double[][][]]$polyWgs)){if($finalPiece.Length -ge 2){$finalParts.Add($finalPiece)}}}
                }
                $uniqueFinalParts=[Collections.Generic.List[object]]::new();$localPartKeys=[Collections.Generic.HashSet[string]]::new()
                foreach($fp in $finalParts){$fpKey=(($fp|ForEach-Object {('{0:F8},{1:F8}' -f [double]$_[0],[double]$_[1])}) -join ';');if($localPartKeys.Add($fpKey)){$uniqueFinalParts.Add($fp)}}
                $finalParts=$uniqueFinalParts
                if($finalParts.Count -eq 0){continue}
                $stat=$stats[$z.id];$stat['matched_route_features']++;$stat['matched_source_segments']++;$stat['clipped_parts'] += $finalParts.Count
                if(-not $stat['source_mountain_names']){$stat['source_mountain_names']=$sourceName};if(-not $stat['source_mountain_codes']){$stat['source_mountain_codes']=$sourceCode}
                elseif($stat['source_mountain_names'] -notlike "*$sourceName*"){$stat['source_mountain_names'] += ' | '+$sourceName}
                if($stat['source_mountain_codes'] -notlike "*$sourceCode*"){$stat['source_mountain_codes'] += ' | '+$sourceCode}
                $stat['match_status']='spatial_intersection'
                foreach($piece in $finalParts) {
                    $len=0.0;$coordinates=@();$tmcoords=[Collections.Generic.List[double[]]]::new();foreach($xy in $piece){$coordinates += ,@([double]$xy[0],[double]$xy[1]);$tmcoords.Add([double[]](ToXY ([double]$xy[0]) ([double]$xy[1])))};for($ii=0;$ii -lt $tmcoords.Count-1;$ii++){$len += [Math]::Sqrt([Math]::Pow([double]$tmcoords[$ii+1][0]-[double]$tmcoords[$ii][0],2)+[Math]::Pow([double]$tmcoords[$ii+1][1]-[double]$tmcoords[$ii][1],2))}
                    $stat['clipped_length_m'] += $len;$clippedTotal++;$partSerial++
                    $props=[ordered]@{};foreach($key in $attrs.Keys){$props[$key]=$attrs[$key]};$props['mountain_id']=$z.id;$props['mountain_name']=$z.name;$props['source_mountain_code']=$sourceCode;$props['source_mountain_name']=$sourceName;$props['source_segment_id']=$sourceId;$props['clip_part_id']=('CLIP{0:D8}' -f $partSerial);$props['clipped_length_m']=[Math]::Round($len,3);$props['source_data_date']=[string]$attrs['DATA_STDR_']
                    $geom=@{type='LineString';coordinates=$coordinates};$outFeature=@{type='Feature';properties=$props;geometry=$geom}
                    if(-not $firstOut){$writer.Write(',')};$writer.Write((ConvertTo-Json -InputObject $outFeature -Depth 40 -Compress));$firstOut=$false
                }
            }
        }
        }
    } finally {$zip.Dispose()}
}
$writer.Write(']}');$writer.Dispose()

$summaryRows=@();foreach($z in $zones){$s=$stats[$z.id];$cr=$coordById[$z.id];$summaryRows += [pscustomobject]@{mountain_id=$s.mountain_id;mountain_name=$s.mountain_name;matched_route_features=$s.matched_route_features;matched_source_segments=$s.matched_source_segments;clipped_parts=$s.clipped_parts;clipped_length_m=[Math]::Round($s.clipped_length_m,3);source_mountain_names=$s.source_mountain_names;source_mountain_codes=$s.source_mountain_codes;match_status=$s.match_status;latitude=if($cr){$cr.latitude}else{''};longitude=if($cr){$cr.longitude}else{''};kma_nx=if($cr){$cr.nx}else{''};kma_ny=if($cr){$cr.ny}else{''}}}
$summaryRows | Export-Csv -LiteralPath $summaryPath -NoTypeInformation -Encoding UTF8

$unmatched=@($summaryRows | Where-Object {$_.matched_route_features -eq 0} | ForEach-Object {"$($_.mountain_id) $($_.mountain_name)"})
$uniqueWgs='OGC:CRS84 / WGS 84 longitude-latitude (EPSG:4326 axis order lon,lat)'
$sourceCrs='PCS_ITRF2000_TM; GRS 1980 ellipsoid; Transverse Mercator; central meridian 127°E; latitude of origin 38°N; scale 1; false easting 200000 m; false northing 600000 m (EPSG:5186-compatible definition)'
$tableRows = foreach($r in $summaryRows){$names=([string]$r.source_mountain_names) -replace ' \| ', ', ';$codes=([string]$r.source_mountain_codes) -replace ' \| ', ', ';"| $($r.mountain_id) | $($r.mountain_name) | $(if($names){$names+' / '+$codes}else{'—'}) | $($r.matched_route_features) | $($r.match_status) |"}
$note=@"
# 서울 산별 등산로 공간 전처리

- 입력 선 자료: `mountain/*_geojson.zip` 중 파일명이 `11`로 시작하는 서울 코드 후보 $($archives.Count)개. ZIP 안의 JSON 중 `geometryType=esriGeometryPolyline`인 선 피처만 읽었습니다. `geometryType=esriGeometryPoint`인 시종점·위치 점 자료는 별도 자료로 분리하고 클리핑에서 제외했습니다.
- 대상 산 목록: A가 M003 구산을 목록 오류로 확인해 제외했습니다. 자료 부족이나 공간 교차 0건에 따른 제외가 아닙니다.
- 공원구역: `seoul_named_mountain_park_zones_22.geojson`의 $($zones.Count)개 면. 산 이름 매칭은 하지 않고 각 원본 선과 면의 실제 교차만으로 산 ID를 부여했습니다.
- 산별 좌표·ID·기상청 격자 목록은 산 ID 기준으로 요약 CSV에 연결했습니다. API 키 접근이나 기상청 API 호출은 없습니다.
- 원본 Esri JSON WKT: $sourceCrs.
- 클리핑 계산: 공원면을 원본 TM 좌표계로 변환한 다음 선분-면 교차 구간을 계산했습니다. 출력 경계 보존을 위해 선을 5m 이하 간격으로 보간하고 CRS84 경도·위도 면에 한 번 더 클리핑했습니다. 같은 원본 구간과 산에서 완전히 같은 출력 선 조각은 중복 저장하지 않았습니다. 길이는 결과 좌표를 TM으로 재투영해 계산했습니다.
- 원본 속성은 보존하고 `mountain_id`, `mountain_name`, `source_mountain_code`, `source_mountain_name`, `source_segment_id`, `clip_part_id`, `clipped_length_m`, `source_data_date`를 덧붙였습니다. 한 구간이 여러 공원구역을 통과하면 산별로 내부 부분을 분리 저장했습니다.
- 처리한 원본 선 피처: $sourceFeatureTotal. 생성한 클리핑 선 파트: $clippedTotal. 산별 결과 0개: $($unmatched.Count)개$(if($unmatched.Count){' ('+($unmatched -join ', ')+')'}else{''}). 요약 CSV에는 M003을 제외한 21개 산을 기록했습니다.
- 좌표 변환은 WKT 파라미터의 GRS80 TM 급수식을 사용했습니다. 별도 GIS 라이브러리가 없는 환경에서 실행한 처리이므로, GIS 전용 라이브러리의 지오메트리 유효성 검사/정밀 타원체 데이텀 변환은 수행하지 않았습니다. 서울 범위에서 GRS80/ITRF2000 TM과 공원 GeoJSON의 WGS 84를 위 TM 변환식으로 맞췄습니다.

## 산별 원본 이름 매칭

| 산 ID | 산 이름 | 실제 공간 교차한 원본 산 이름 / 코드 | 구간 수 | 처리 상태 |
|---|---|---|---:|---|
$(($tableRows) -join "`n")
"@
[IO.File]::WriteAllText($notesPath,$note,[Text.UTF8Encoding]::new($true))

Write-Output (ConvertTo-Json -InputObject ([ordered]@{source_archives=$archives.Count;source_route_features=$sourceFeatureTotal;output_clip_parts=$clippedTotal;zone_count=$zones.Count;zero_intersection_mountains=$unmatched;geojson=$geoPath;summary_csv=$summaryPath;notes=$notesPath}) -Depth 5 -Compress)
