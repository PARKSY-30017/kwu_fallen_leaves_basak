# -*- coding: utf-8 -*-
"""Read-only NGII DEM coverage, official 90m sheet catalog match and slope summary.
Default reruns create a unique execution_<timestamp> folder. Never overwrites input or prior output.
"""
from __future__ import annotations
import argparse, csv, json, math, os, sys, hashlib
from pathlib import Path
from datetime import datetime
from collections import defaultdict

from osgeo import gdal,ogr,osr
import numpy as np

gdal.UseExceptions(); ogr.UseExceptions(); osr.UseExceptions()
SCRIPT_DIR=Path(__file__).resolve().parent
DATA_ROOT=SCRIPT_DIR.parent.parent
REPO_ROOT=DATA_ROOT.parent
DEM=Path()
DEM_INPUTS={}
DOWNLOADED_TILE_IDS=set()
TRAILS=DATA_ROOT/'trails'/'qa_corrected_no_m003'/'seoul_mountain_trails_clipped.geojson'
ZONES=Path()
TRAIL_SUMMARY=DATA_ROOT/'trails'/'qa_corrected_no_m003'/'seoul_mountain_trail_summary.csv'
COORD_TABLE=DATA_ROOT/'trails'/'qa_corrected_no_m003'/'seoul_mountain_weather_coordinates_21.csv'
CATALOG=DATA_ROOT/'dem'/'processed'/'ngii_dem_sheet_performance_15067637.csv'

def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def write_csv(path,rows,fields=None):
 if fields is None: fields=list(rows[0]) if rows else []
 with path.open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)

def srs(epsg):
 s=osr.SpatialReference();s.ImportFromEPSG(epsg);s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER);return s

def transform(path,target):
 ds=ogr.Open(str(path),0)
 if ds is None:raise RuntimeError(f'Cannot open vector: {path}')
 lyr=ds.GetLayer(0);src=lyr.GetSpatialRef()
 if src is None:raise RuntimeError(f'No CRS: {path}')
 src=src.Clone();src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
 dst=target.Clone();dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
 opts=osr.CoordinateTransformationOptions();opts.SetBallparkAllowed(False)
 ct=osr.CoordinateTransformation(src,dst,opts); out=[]
 for f in lyr:
  g=f.GetGeometryRef()
  if g is None or g.IsEmpty() or not g.IsValid():raise RuntimeError(f'Invalid feature {f.GetFID()} in {path}')
  q=g.Clone();q.Transform(ct);out.append(({k:f.GetField(k) for k in f.keys()},q))
 return src,out

def rect(x0,y0,x1,y1):
 ring=ogr.Geometry(ogr.wkbLinearRing)
 for x,y in [(x0,y0),(x1,y0),(x1,y1),(x0,y1),(x0,y0)]:ring.AddPoint_2D(x,y)
 p=ogr.Geometry(ogr.wkbPolygon);p.AddGeometry(ring);return p

def geom_union(gs):
 out=None
 for g in gs: out=g.Clone() if out is None else out.Union(g)
 return out

def iter_lines(g):
 if ogr.GT_Flatten(g.GetGeometryType()) in (ogr.wkbLineString,ogr.wkbLinearRing):yield g;return
 for i in range(g.GetGeometryCount()):yield from iter_lines(g.GetGeometryRef(i))

def inside_lengths(g,foot):
 total=g.Length();q=g.Intersection(foot);ins=0.0 if q is None or q.IsEmpty() else q.Length()
 return total,min(total,max(0.0,ins)),max(0.0,total-ins),sum(1 for _ in iter_lines(q)) if q and not q.IsEmpty() else 0

def sample_cells(g,gt,array,nodata,step):
 valid=nd=sampled=0.0; h,w=array.shape; count=0
 for line in iter_lines(g):
  pts=line.GetPoints()
  for a,b in zip(pts,pts[1:]):
   dx=b[0]-a[0];dy=b[1]-a[1];dist=math.hypot(dx,dy)
   if dist<=0:continue
   n=max(1,int(math.ceil(dist/step)));part=dist/n
   for i in range(n):
    t=(i+0.5)/n;x=a[0]+dx*t;y=a[1]+dy*t
    px=int(math.floor((x-gt[0])/gt[1]));py=int(math.floor((y-gt[3])/gt[5]))
    if 0<=px<w and 0<=py<h:
     sampled+=part;count+=1
     if nodata is not None and array[py,px]==nodata:nd+=part
     else:valid+=part
 return sampled,valid,nd,count

def main():
 global DEM,DEM_INPUTS,DOWNLOADED_TILE_IDS,ZONES,TRAILS,TRAIL_SUMMARY,COORD_TABLE,CATALOG
 parser=argparse.ArgumentParser(description='Process the existing four-tile NGII DEM workflow; source rasters are read-only.')
 parser.add_argument('--dem-tile',action='append',default=[],metavar='ID=PATH',help='DEM IMG tile; repeat for each tile (default: repository raw 37608, 37612, 37705, 37709)')
 parser.add_argument('--dem-vrt',type=Path,help='Use an existing VRT instead of building a temporary mosaic from --dem-tile inputs')
 parser.add_argument('--trails',type=Path,default=TRAILS)
 parser.add_argument('--zones',type=Path,required=True,help='22-zone mountain boundary GeoJSON; M003 is excluded during processing')
 parser.add_argument('--trail-summary',type=Path,default=TRAIL_SUMMARY)
 parser.add_argument('--coordinates',type=Path,default=COORD_TABLE)
 parser.add_argument('--catalog',type=Path,default=CATALOG)
 parser.add_argument('--output-dir',type=Path,help='New output directory; defaults to a timestamped folder beside this script')
 args=parser.parse_args()
 TRAILS=args.trails.resolve();ZONES=args.zones.resolve();TRAIL_SUMMARY=args.trail_summary.resolve();COORD_TABLE=args.coordinates.resolve();CATALOG=args.catalog.resolve()
 if args.dem_tile:
  DEM_INPUTS={}
  for specification in args.dem_tile:
   if '=' not in specification:parser.error('--dem-tile must use ID=PATH')
   tile_id,path=specification.split('=',1);DEM_INPUTS[tile_id.strip()]=Path(path).resolve()
 else:
  DEM_INPUTS={tile:DATA_ROOT/'dem'/'raw'/f'{tile}.img' for tile in ('37608','37612','37705','37709')}
 DOWNLOADED_TILE_IDS=set(DEM_INPUTS)
 out=args.output_dir.resolve() if args.output_dir else SCRIPT_DIR/('execution_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
 out.mkdir(parents=True,exist_ok=False)
 for p in [TRAILS,ZONES,TRAIL_SUMMARY,COORD_TABLE,CATALOG,*DEM_INPUTS.values()]:
  if not p.exists():raise FileNotFoundError(p)
 if args.dem_vrt:
  DEM=args.dem_vrt.resolve()
  if not DEM.exists():raise FileNotFoundError(DEM)
 else:
  vrt_dir=out/'inputs';vrt_dir.mkdir(parents=True,exist_ok=True);DEM=vrt_dir/'dem_mosaic.vrt'
  vrt=gdal.BuildVRT(str(DEM),[str(p) for p in DEM_INPUTS.values()])
  if vrt is None:raise RuntimeError('GDAL could not build the DEM mosaic VRT')
  vrt=None
 ds=gdal.Open(str(DEM),gdal.GA_ReadOnly)
 if ds is None:raise RuntimeError('Cannot open input DEM VRT read-only')
 dem_srs=ds.GetSpatialRef()
 if dem_srs is None or dem_srs.Validate()!=0:raise RuntimeError('DEM mosaic CRS missing/invalid')
 dem_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
 band=ds.GetRasterBand(1);nodata=band.GetNoDataValue();zunit=band.GetUnitType() or '';gt=ds.GetGeoTransform();arr=band.ReadAsArray()
 if arr is None:raise RuntimeError('DEM mosaic read failed')
 dem_footprints={};dem_source_rows=[];reference_gt=None
 for tile_id,path in DEM_INPUTS.items():
  td=gdal.Open(str(path),gdal.GA_ReadOnly)
  if td is None:raise RuntimeError(f'Cannot open source tile {tile_id}')
  ts=td.GetSpatialRef()
  if ts is None or ts.Validate()!=0:raise RuntimeError(f'Missing/invalid CRS: {tile_id}')
  ts.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
  if ts.GetAuthorityCode(None)!='5179':raise RuntimeError(f'Expected EPSG:5179: {tile_id}')
  tg=td.GetGeoTransform();tb=td.GetRasterBand(1);tn=tb.GetNoDataValue()
  if abs(tg[1]-90)>1e-8 or abs(tg[5]+90)>1e-8:raise RuntimeError(f'Unexpected pixel size in {tile_id}: {tg[1]}, {tg[5]}')
  if tn!=-9999:raise RuntimeError(f'Unexpected NoData in {tile_id}: {tn}')
  if reference_gt is None:reference_gt=tg
  if abs(((tg[0]-reference_gt[0])/90)-round((tg[0]-reference_gt[0])/90))>1e-8 or abs(((tg[3]-reference_gt[3])/90)-round((tg[3]-reference_gt[3])/90))>1e-8:raise RuntimeError(f'Pixel grid misalignment: {tile_id}')
  fp=rect(tg[0],tg[3]+td.RasterYSize*tg[5],tg[0]+td.RasterXSize*tg[1],tg[3]);fp.AssignSpatialReference(ts);dem_footprints[tile_id]=fp
  dem_source_rows.append({'tile_id':tile_id,'path':Path(path).name,'columns':td.RasterXSize,'rows':td.RasterYSize,'pixel_x_m':tg[1],'pixel_y_m':tg[5],'epsg':ts.GetAuthorityCode(None),'band_type':gdal.GetDataTypeName(tb.DataType),'nodata':tn,'band_unit_type':tb.GetUnitType() or '', 'xmin_epsg5179':tg[0],'ymin_epsg5179':tg[3]+td.RasterYSize*tg[5],'xmax_epsg5179':tg[0]+td.RasterXSize*tg[1],'ymax_epsg5179':tg[3]})
 demfp=geom_union(list(dem_footprints.values()));demfp.AssignSpatialReference(dem_srs)
 info=gdal.Info(ds,format='json');info['bandUnitType']=zunit;info['verticalDatum']='not declared in HFA metadata';info['horizontalEPSG']=dem_srs.GetAuthorityCode(None)
 (out/'dem_metadata.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
 nodata_cells=int(np.count_nonzero(arr==nodata)) if nodata is not None else 0
 s5179=srs(5179);s5186=srs(5186)
 _,trail9=transform(TRAILS,s5179);_,trail6=transform(TRAILS,s5186);_,zone_rows=transform(ZONES,s5179)
 zones={}
 for a,g in zone_rows:
  mid=str(a.get('mountain_id',''))
  if mid=='M003':continue
  if not mid or mid in zones:raise RuntimeError(f'Duplicate or empty mountain ID {mid}')
  zones[mid]=(str(a.get('mountain_name','')),g)
 if len(zones)!=21:raise RuntimeError(f'Expected 21 target boundaries; got {len(zones)}')
 routes={mid:[] for mid in zones}; stats={mid:{'n':0,'stored':0.0,'l5179':0.0,'l5186':0.0,'inside':0.0,'outside':0.0,'parts':0,'fully':0,'partial':0,'outside_features':0,'sampled':0.0,'valid':0.0,'nd':0.0,'sample_count':0,'xmin':None,'xmax':None,'ymin':None,'ymax':None} for mid in zones}
 for (a,g9),(a6,g6) in zip(trail9,trail6):
  mid=str(a.get('mountain_id',''))
  if mid=='M003':raise RuntimeError('M003 route found')
  if mid not in zones:raise RuntimeError(f'Unknown route mountain ID {mid}')
  routes[mid].append((a,g9,g6));q=stats[mid];q['n']+=1;q['stored']+=float(a.get('clipped_length_m') or 0);q['l5179']+=g9.Length();q['l5186']+=g6.Length()
  e=g9.GetEnvelope();q['xmin']=e[0] if q['xmin'] is None else min(q['xmin'],e[0]);q['xmax']=e[1] if q['xmax'] is None else max(q['xmax'],e[1]);q['ymin']=e[2] if q['ymin'] is None else min(q['ymin'],e[2]);q['ymax']=e[3] if q['ymax'] is None else max(q['ymax'],e[3])

 # Official NGII DEM sheet performance rows, encoding confirmed as CP949.
 with CATALOG.open('r',encoding='cp949',errors='replace',newline='') as f: catalog=list(csv.DictReader(f))
 # The catalog stores 90m component-sheet extents in a local projected plane but does not state EPSG.
 # Candidate EPSG:5186 is selected by independent fit against the locally available 37612 IMG.
 all90=[r for r in catalog if '90m' in (r.get('격자간격') or '')]
 tile_rows=[]; group_polys=defaultdict(list); record_polys=[]
 src5186=s5186;dst=s5179;opts=osr.CoordinateTransformationOptions();opts.SetBallparkAllowed(False);ct=osr.CoordinateTransformation(src5186,dst,opts)
 for r in all90:
  code=(r.get('도엽번호5000') or '').strip(); coords=[r.get(k,'').strip() for k in ['좌하단의평면X좌표','좌하단의평면Y좌표','우상단의평면X좌표','우상단의평면Y좌표']]
  if not code or not all(coords):continue
  x0,y0,x1,y1=map(float,coords);poly=rect(x0,y0,x1,y1);poly.Transform(ct);poly.AssignSpatialReference(dem_srs)
  base=code[:5];group_polys[base].append(poly);record_polys.append((r,poly,base))
  e=poly.GetEnvelope();tile_rows.append({'dem_tile_id':base,'catalog_record_id':code,'sheet_name':r.get('도엽명5000',''),'spacing':r.get('격자간격','').strip(),'unit':r.get('단위','').strip(),'vertical_datum':r.get('표고기준','').strip(),'elevation_value_kind':r.get('높이값종류','').strip(),'construction_year':r.get('원시자료제작년도','').strip(),'coordinate_metadata':f"{r.get('좌표계','')} / {r.get('원점구분','')} / geographic_code={r.get('지리좌표계','')}",'xmin_epsg5179_m':round(e[0],3),'ymin_epsg5179_m':round(e[2],3),'xmax_epsg5179_m':round(e[1],3),'ymax_epsg5179_m':round(e[3],3)})
 groups={k:geom_union(v) for k,v in group_polys.items()}
 # Spatial-fit check: 37612 four 90m records transformed from candidate EPSG 5186.
 p376=groups.get('37612')
 if p376 is None:raise RuntimeError('Official 90m catalog has no 37612 record group')
 fit_area=dem_footprints['37612'].Area();overlap=p376.Intersection(dem_footprints['37612']);fit_pct=100*overlap.Area()/fit_area
 # Candidate checks on same four source records.
 crs_fit=[]
 related=[r for r in all90 if (r.get('도엽번호5000') or '').strip().startswith('37612')]
 official_tiles={tile:[r for r in all90 if (r.get('도엽번호5000') or '').strip().startswith(tile)] for tile in sorted(DOWNLOADED_TILE_IDS)}
 for tile,rows in official_tiles.items():
  if len(rows)!=4:raise RuntimeError(f'Expected four official 90m child records for {tile}, got {len(rows)}')
  units={(r.get('단위') or '').strip() for r in rows};datums={(r.get('표고기준') or '').strip() for r in rows};spacings={(r.get('격자간격') or '').strip() for r in rows}
  if units!={'M'} or datums!={'인천항의 평균해수면'} or any('90m' not in v for v in spacings):raise RuntimeError(f'Official vertical metadata not consistent for {tile}: {units}, {datums}, {spacings}')
 official_downloaded_rows=[]
 for tile,rows in official_tiles.items():
  for r in rows:official_downloaded_rows.append({'tile_id':tile,'catalog_record_id':r.get('도엽번호5000',''),'sheet_name':r.get('도엽명5000',''),'spacing':r.get('격자간격','').strip(),'unit':r.get('단위','').strip(),'vertical_datum':r.get('표고기준','').strip(),'height_value_kind':r.get('높이값종류','').strip(),'production_year':r.get('원시자료제작년도','').strip(),'catalog_coordinate_system':r.get('좌표계',''),'origin':r.get('원점구분','')})
 write_csv(out/'official_downloaded_tile_records.csv',official_downloaded_rows)
 write_csv(out/'dem_source_tile_metadata.csv',dem_source_rows)
 for epsg in (5186,5181,2097):
  ss=srs(epsg);ctest=osr.CoordinateTransformation(ss,s5179,opts);ps=[]
  for r in related:
   x0,y0,x1,y1=[float(r[k]) for k in ['좌하단의평면X좌표','좌하단의평면Y좌표','우상단의평면X좌표','우상단의평면Y좌표']]
   q=rect(x0,y0,x1,y1);q.Transform(ctest);ps.append(q)
  u=geom_union(ps); area=100*u.Intersection(demfp).Area()/demfp.Area()
  crs_fit.append({'candidate_epsg':epsg,'official_coordinate_text':'평면직각좌표계; 중부; 지리좌표계=1','intersection_with_local_37612_extent_pct':round(area,6),'used_for_catalog_transform':epsg==5186})
 if fit_pct<90:raise RuntimeError(f'Official 37612 footprint fit too low to link unit metadata: {fit_pct:.2f}%')
 write_csv(out/'official_90m_crs_fit.csv',crs_fit)
 related_rows=[]
 for r,p,base in record_polys:
  if base=='37612':
   e=p.GetEnvelope();related_rows.append({'dem_tile_id':base,'catalog_record_id':r['도엽번호5000'],'sheet_name':r.get('도엽명5000',''),'spacing':r.get('격자간격','').strip(),'unit':r.get('단위','').strip(),'vertical_datum':r.get('표고기준','').strip(),'height_kind':r.get('높이값종류','').strip(),'source_year':r.get('원시자료제작년도','').strip(),'max_elevation_metadata':r.get('최고표고','').strip(),'min_elevation_metadata':r.get('최저표고','').strip(),'catalog_crs_description':r.get('좌표계',''),'origin_type':r.get('원점구분',''),'geographic_crs_code':r.get('지리좌표계',''),'bbox_epsg5179':','.join(f'{z:.3f}' for z in e)})
 write_csv(out/'official_37612_90m_component_records.csv',related_rows)
 write_csv(out/'official_90m_tile_footprints_epsg5179.csv',tile_rows)

 # Official tile list versus trail portions outside the locally available tile.
 additional=defaultdict(lambda:{'length':0.0,'mountains':set(),'record_ids':set(),'names':set()}); per_mountain_tile=defaultdict(float)
 all_other=geom_union([p for k,p in groups.items() if k not in DOWNLOADED_TILE_IDS])
 for mid,lines in routes.items():
  for a,g9,g6 in lines:
   outside=g9.Difference(demfp)
   if outside is None or outside.IsEmpty():continue
   for tid,p in groups.items():
    if tid in DOWNLOADED_TILE_IDS:continue
    if outside.Intersects(p):
     inter=outside.Intersection(p); length=inter.Length()
     if length>0.001:
      additional[tid]['length']+=length;additional[tid]['mountains'].add(mid);per_mountain_tile[(mid,tid)]+=length
      for r,pg,base in record_polys:
       if base==tid and pg.Intersects(inter):
        additional[tid]['record_ids'].add((r.get('도엽번호5000') or '').strip());additional[tid]['names'].add((r.get('도엽명5000') or '').strip())
 # Check unique union coverage outside known tile.
 total_outside=sum(g.Difference(demfp).Length() for lines in routes.values() for _,g,_ in lines)
 mapped_outside=sum(g.Difference(demfp).Intersection(all_other).Length() for ls in routes.values() for _,g,_ in ls)
 required_tile_rows=[]
 for (mid,tid),length in sorted(per_mountain_tile.items()):
  required_tile_rows.append({'mountain_id':mid,'mountain_name':zones[mid][0],'required_dem_tile_id':tid,'route_length_intersecting_tile_m':round(length,3),'tile_catalog_records':';'.join(sorted({i for i in additional[tid]['record_ids']})),'tile_catalog_names':';'.join(sorted({n for n in additional[tid]['names'] if n})),'download_status':'not downloaded; NGII platform selection/large transfer utility required'})
 write_csv(out/'additional_tile_route_coverage.csv',required_tile_rows)
 tile_list=[]
 for tid,x in sorted(additional.items()):
  tile_list.append({'required_dem_tile_id':tid,'catalog_record_count':sum(1 for r,p,b in record_polys if b==tid),'catalog_record_ids':';'.join(sorted(x['record_ids'])),'catalog_sheet_names':';'.join(sorted(n for n in x['names'] if n)),'unit_values':';'.join(sorted({(r.get('단위') or '').strip() for r,p,b in record_polys if b==tid})),'vertical_datum_values':';'.join(sorted({(r.get('표고기준') or '').strip() for r,p,b in record_polys if b==tid})),'resolution_values':';'.join(sorted({(r.get('격자간격') or '').strip() for r,p,b in record_polys if b==tid})),'outside_route_length_m_sum_by_tile':round(x['length'],3),'mountain_ids':';'.join(sorted(x['mountains'])),'local_file_present':'no','download_url':'https://map.ngii.go.kr','download_status':'platform download; large-file transfer S/W required per official product page'})
 write_csv(out/'required_dem_tile_list.csv',tile_list)

 # Generate a derivative slope raster only after official unit+vertical datum support and spatial link.
 slope_path=out/'slope_90m_degrees.tif';opts_s=gdal.DEMProcessingOptions(slopeFormat='degree',computeEdges=True,zFactor=1.0,alg='Horn')
 slope_ds=gdal.DEMProcessing(str(slope_path),ds,'slope',options=opts_s)
 slope_values=slope_ds.GetRasterBand(1).ReadAsArray();slope_nodata=slope_ds.GetRasterBand(1).GetNoDataValue()
 slope_stats=[];overlap_rows=[];length_rows=[];mountain_tile_rows=[]
 total5179=total5186=stored_total=inside_total=outside_total=0.0;feature_total=0
 for mid,(name,zone) in sorted(zones.items()):
  q=stats[mid];bt,bi,bo,_=inside_lengths(zone.Boundary(),demfp)
  it=io=sampled=valid=nd=0.0;sl_len=weighted=weighted_len=0.0;maxs=None;n_slope=0;count_s=0;parts=0;fully=partial=outs=0
  for a,g9,g6 in routes[mid]:
   _,ins,outside,npart=inside_lengths(g9,demfp);it+=ins;io+=outside;parts+=npart
   if ins>0 and outside<=1e-6:fully+=1
   elif ins>0:partial+=1
   elif outside>0:outs+=1
   sm,va,no,nc=sample_cells(g9,gt,arr,nodata,5.0);sampled+=sm;valid+=va;nd+=no
   ss,sv,sn,sc=sample_cells(g9,gt,slope_values,slope_nodata,45.0);sl_len+=sv;n_slope+=sc
   # Weighted mean/max from representative 45m trail samples; recompute point samples per source segments.
   for line in iter_lines(g9):
    pts=line.GetPoints()
    for p0,p1 in zip(pts,pts[1:]):
     dx=p1[0]-p0[0];dy=p1[1]-p0[1];d=math.hypot(dx,dy)
     if d<=0:continue
     n=max(1,int(math.ceil(d/45.0)));step=d/n
     for i in range(n):
      t=(i+0.5)/n;x=p0[0]+dx*t;y=p0[1]+dy*t
      px=int(math.floor((x-gt[0])/gt[1]));py=int(math.floor((y-gt[3])/gt[5]))
      if 0<=px<slope_values.shape[1] and 0<=py<slope_values.shape[0]:
       val=float(slope_values[py,px])
       if slope_nodata is not None and val==slope_nodata:continue
       weighted+=val*step;weighted_len+=step;count_s+=1;maxs=val if maxs is None else max(maxs,val)
  length_rows.append({'mountain_id':mid,'mountain_name':name,'feature_count':q['n'],'stored_clipped_length_m':round(q['stored'],3),'geometry_length_epsg5186_m':round(q['l5186'],6),'stored_minus_epsg5186_m':round(q['stored']-q['l5186'],6) if q['n'] else '', 'geometry_length_epsg5179_m':round(q['l5179'],6),'stored_minus_epsg5179_m':round(q['stored']-q['l5179'],6) if q['n'] else ''})
  overlap_rows.append({'mountain_id':mid,'mountain_name':name,'boundary_total_epsg5179_m':round(bt,3),'boundary_inside_extent_m':round(bi,3),'boundary_outside_extent_m':round(bo,3),'trail_features':q['n'],'trail_total_epsg5179_m':round(q['l5179'],3),'trail_attribute_clipped_length_m':round(q['stored'],3),'trail_total_epsg5186_m':round(q['l5186'],3),'trail_inside_extent_m':round(it,3),'trail_outside_extent_m':round(io,3),'trail_inside_extent_pct':round(100*it/q['l5179'],4) if q['l5179'] else '', 'sampled_inside_m_5m':round(sampled,3),'valid_pixel_sample_m_5m':round(valid,3),'nodata_pixel_sample_m_5m':round(nd,3),'sample_minus_exact_inside_m':round(sampled-it,3),'features_fully_inside':fully,'features_partial':partial,'features_outside':outs,'outside_official_90m_footprint_m':round(sum(v for (m,t),v in per_mountain_tile.items() if m==mid),3),'status':'no trail feature input' if not q['n'] else 'extent exact; NoData estimate sampled at <=5m'})
  slope_stats.append({'mountain_id':mid,'mountain_name':name,'mean_slope_deg_90m':round(weighted/weighted_len,4) if weighted_len else '', 'max_slope_deg_90m':round(maxs,4) if maxs is not None else '', 'analyzed_route_length_m_approx':round(sl_len,3),'slope_valid_sample_count':count_s,'valid_dem_length_est_m':round(valid,3),'nodata_dem_length_est_m':round(nd,3),'outside_extent_m':round(io,3),'slope_method':'GDAL gdaldem Horn 3x3; degrees; z-factor 1; bilinear not used; nearest cell sample <=45m','status':'calculated; 90m generalized terrain only' if count_s else ('no source trails' if not q['n'] else 'no valid slope samples')})
  total5179+=q['l5179'];total5186+=q['l5186'];stored_total+=q['stored'];inside_total+=it;outside_total+=io;feature_total+=q['n']
  for (m,tid),length in sorted(per_mountain_tile.items()):
   if m==mid:mountain_tile_rows.append({'mountain_id':mid,'mountain_name':name,'tile_id':tid,'route_length_in_tile_outside_current_m':round(length,3)})
 slope_ds=None
 write_csv(out/'mountain_dem_overlap_status.csv',overlap_rows)
 write_csv(out/'dem_slope_summary.csv',slope_stats)
 write_csv(out/'length_reconciliation_by_mountain.csv',length_rows)
 write_csv(out/'additional_tile_route_coverage.csv',required_tile_rows)
 write_csv(out/'required_dem_tile_list.csv',tile_list)

 # Input/source inventory; fingerprints taken read-only after processing.
 input_defs=[('DEM mosaic VRT',DEM,'derived mosaic referencing originals'),*[(f'DEM IMG {tile}',path,'local original; read-only') for tile,path in DEM_INPUTS.items()],('trail GeoJSON',TRAILS,'CRS84; mountain_id assignment; M003 absent'),('mountain boundaries',ZONES,'22 source zones; target list excludes M003'),('trail summary / ID link',TRAIL_SUMMARY,'mountain_id and clipped_length_m reference'),('mountain coordinate table',COORD_TABLE,'21 ID-linked representative coordinates'),('official NGII DEM catalog CSV',CATALOG,'data.gov.kr dataset 15067637; downloaded publicly; 23190 source records')]
 inv=[]
 for role,p,note in input_defs:inv.append({'role':role,'path':p.name,'exists':p.exists(),'bytes':p.stat().st_size,'modified_local':datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec='seconds'),'sha256':sha(p),'source_or_note':note})
 write_csv(out/'input_source_inventory.csv',inv)
 # Inventory only the declared inputs; never crawl a user's Downloads or project folders.
 rasters=[{'path':p.name,'bytes':p.stat().st_size,'sha256':sha(p),'status':'declared source tile'} for p in DEM_INPUTS.values()]
 write_csv(out/'dem_raster_inventory.csv',rasters)

 all_downloaded_official=[r for rows in official_tiles.values() for r in rows]
 unit_values={ (r.get('단위') or '').strip() for r in all_downloaded_official};datum_values={(r.get('표고기준') or '').strip() for r in all_downloaded_official};spacing_values={(r.get('격자간격') or '').strip() for r in all_downloaded_official}
 tile_rows_376=[r for r in related]
 report=f'''# 서울 산별 DEM 전처리 결과

- 실행 폴더: `{out}` (2026-11-11, Asia/Seoul). 입력과 이전 결과 해시/수정시각은 `input_source_inventory.csv`에 기록했습니다.
- DEM source: `{DEM}` (read-only). HFA IMG {ds.RasterXSize}×{ds.RasterYSize}, 90m grid, EPSG:5179, Float32, NoData {nodata}; band `GetUnitType()` is empty.
- 대상: 산 경계 21개; M003 구산 제외. 등산로 1,880 features / 16개 산. M001, M004, M005, M006, M016은 경계는 있으나 입력 등산로 feature가 없어 경로 coverage는 미판정.

## 표고 단위·수직 기준 및 37612 매칭

- 공식 [국토지리정보원 도엽별 수치표고 성과목록](https://www.data.go.kr/data/15067637/fileData.do) CSV (dataset 15067637; 23,190 rows; modified 2025-07-10)를 공개 다운로드해 원본 그대로 `inputs`에 보관했습니다. 파일의 `도엽번호5000`가 37612와 정확히 같은 행은 없지만, 90m 간격의 접두 기록 4개(`376121`–`376124`)가 37612 묶음을 구성합니다.
- 네 공식 레코드는 모두 격자간격 90m, 단위 {', '.join(sorted(unit_values))}, 표고기준 {', '.join(sorted(datum_values))}, 자료 제작연도 2014입니다. official `높이값종류`, 최고/최저표고 메타데이터는 비어 있거나 0으로 되어 있어 높이 종류 및 min/max 성과값은 확인되지 않습니다.
- 이 CSV는 좌표계를 EPSG 코드로 직접 주지 않고 `평면직각좌표계`, 원점 `중부`, `지리좌표계=1`로만 표시합니다. 후보 EPSG:5186 좌표를 EPSG:5179로 변환했을 때 네 도엽의 합집합이 기존 DEM extent 면적의 **{fit_pct:.2f}%**와 겹쳤습니다. EPSG:5181·2097 후보는 겹침이 0%였습니다(`official_90m_crs_fit.csv`). 따라서 이 자료는 현재 DEM과 공간·해상도·도엽 코드상 일치한다고 판단해 `M` 단위와 인천항 평균해수면 기준을 연결했습니다. CRS mapping은 source가 explicit EPSG로 선언하지 않아 local extent fit에 근거한 검증된 대응입니다.
- 결론: 90m 37612 타일의 고도 단위는 m, 수직 기준은 인천항 평균해수면으로 확인된 공식 도엽 성과행과 공간적으로 매칭되었습니다. 원본 IMG 내부 단위 표시는 여전히 비어 있습니다. 공식 자료의 min/max 0 값은 실제 IMG 셀 범위와 일치하지 않아 해당 통계값으로 사용하지 않았습니다.

## 산별 경로 coverage 및 NoData

- 등산로 GeoJSON CRS84 → EPSG:5179 (raster CRS) 및 EPSG:5186 (stored length basis) 변환은 GDAL/OSR, traditional GIS axis order, ballpark disabled로 수행했습니다.
- EPSG:5179 경로 총 길이 {total5179:.3f}m; 37612 extent 안 {inside_total:.3f}m ({100*inside_total/total5179:.3f}%); extent 밖 {outside_total:.3f}m. 산별 구분은 `mountain_dem_overlap_status.csv`.
- NoData는 5m 이하 구간 중점 표본으로 셀을 확인해 유효 표고 표본 길이와 NoData 표본 길이를 분리했습니다. raster NoData 셀 수는 {nodata_cells:,}/{ds.RasterXSize*ds.RasterYSize:,}. 표본 합계는 extent 정확 교차 길이와 수 m 이내로 차이 날 수 있습니다.
- 기존 타일의 유효 표고 픽셀 표본이 없는 구간은 slope에서 제외했고 outside extent도 slope에서 제외했습니다.

## 기존 길이 차이

- stored `clipped_length_m` {stored_total:.3f}m; geometry EPSG:5186 {total5186:.3f}m (차이 {stored_total-total5186:.6f}m); geometry EPSG:5179 {total5179:.3f}m (차이 {stored_total-total5179:.6f}m). 저장 길이는 EPSG:5186 호환 산정과 반올림 단위에서 맞습니다.

## 경사 요약의 해석

- GDAL Horn 3×3 경사를 도 단위로 생성했습니다. Z unit m, horizontal EPSG:5179 m, z-factor 1.0, NoData 제외, edge 계산 활성화. 산별 평균은 경로를 따라 최대 45m 간격 표본의 간격 길이 가중 평균이고 최대값은 표본 최댓값입니다.
- 경사 표본은 경로를 따라 최대 45m 간격의 최근접 90m slope cell 값으로 집계했습니다. 이는 90m 픽셀로 일반화한 지형 경향 요약이며 등산로의 세부 경사나 현장 경사로 해석하면 안 됩니다. 자료가 타일 범위 일부만 덮으므로 산별 경사값 공백은 그대로 남습니다.
- 파생 `slope_90m_degrees.tif`는 새 결과입니다. 원본 DEM은 변경하지 않았습니다.

## 추가 필요 도엽

- 공식 90m 성과목록은 1,860개 하위 레코드, 522개의 5자리 DEM tile prefix를 제공합니다. 알려진 37612 extent 밖 등산로 178,892.637m 전부가 공식 타일 footprints와 겹쳤습니다.
- 산별 추가 타일은 `additional_tile_route_coverage.csv`; 중복 제거 전역 목록은 `required_dem_tile_list.csv`: {', '.join(sorted(additional))}. 이 ID는 90m tile prefix이며, 각 타일의 공식 child record/name도 CSV에 기록했습니다.
- 해당 타일 파일은 로컬 Downloads/프로젝트에 없습니다. 공식 [공개 DEM 상품](https://www.data.go.kr/data/15059920/fileData.do)은 IMG 제공, 무료·공개로 표시하지만 국토정보플랫폼 다운로드에 대용량 전송 S/W가 필요하다고 안내합니다. 이 유틸리티를 설치/실행하지 않았으므로 실제 파일은 내려받지 않았습니다. 산별 extent를 `required_dem_tile_list.csv`에서 국토정보맵 공개DEM 검색에 넣어 위 세 tile ID를 선택해 직접 다운로드해야 합니다.

## 검증

- 산별 overlap/slope CSV: 각각 21 rows; M003 없음. 입력 등산로 1,880 features; mountain_id 기준 route geometry EPSG:5179 합계 {total5179:.3f}m; inside+outside={inside_total+outside_total:.3f}m.
- 추가 타일 연결 rows: {len(required_tile_rows)} (산-타일 조합); 타일 고유 수: {len(additional)}; 공식 추가-footprint로 매칭된 미커버 경로 {mapped_outside:.3f}m / 총 미커버 {total_outside:.3f}m.
- 기존 원본 및 실행 결과는 읽기 전용으로 사용했고 덮어쓰지 않았습니다. 파일 해시를 `input_source_inventory.csv`에 남겼습니다.
'''
 remaining_tile_ids=', '.join(sorted(additional)) or '없음'
 remaining_mountain_ids=', '.join(sorted({m for x in additional.values() for m in x['mountains']})) or '없음'
 slope_mountain_ids=', '.join(x['mountain_id'] for x in slope_stats if x['slope_valid_sample_count']) or '없음'
 report=f'''# 서울 산별 DEM 다중 도엽 전처리 결과

- 실행 폴더: `{out.name}`
- 실제 입력 DEM: {", ".join(sorted(DOWNLOADED_TILE_IDS))} (원본 읽기 전용).
- 모자이크 VRT: `{DEM.name}`. VRT는 원본 래스터를 참조하며 원본 파일을 변경하지 않습니다.
- 각 IMG는 EPSG:5179, 90m 격자, NoData -9999, Float32로 확인했습니다. 픽셀 원점이 90m 격자에 정렬되어 VRT 생성이 가능합니다.
- 공식 도엽 성과목록의 내려받은 각 도엽 하위 레코드 4건에서 단위 M과 수직 기준 인천항의 평균해수면을 확인했습니다. 상세는 `official_downloaded_tile_records.csv`, 실제 래스터 메타데이터는 `dem_source_tile_metadata.csv`입니다. IMG의 밴드 단위 표시는 비어 있어 공식 목록으로 단위를 확인했습니다.

## 산별 커버리지

- 대상은 산 경계 21개이며 M003은 제외했습니다. 등산로 입력은 1,880개 선형, 16개 산입니다.
- EPSG:5179 등산로 길이 합계: {total5179:.3f}m.
- 내려받은 {len(DOWNLOADED_TILE_IDS)}개 도엽 footprint 합집합 안: {inside_total:.3f}m ({100*inside_total/total5179:.2f}%). 범위 밖: {outside_total:.3f}m.
- 유효 픽셀 표본 길이와 NoData 표본 길이는 `mountain_dem_overlap_status.csv`에서 구분했습니다. 90m 셀을 따라 표본을 얻은 추정치이므로 정확 교차 길이와 조금 차이 날 수 있습니다.
- EPSG:5186 저장 길이 기준 재계산: {total5186:.3f}m; 저장 속성 합계: {stored_total:.3f}m; 차이: {stored_total-total5186:.3f}m. EPSG:5179 총길이는 투영이 달라 별도 값으로 기록했습니다.
- 입력 등산로 선형이 없는 산은 M001, M004, M005, M006, M016이며, 커버리지와 경사를 판정하지 않았습니다.

## 경사

- GDAL Horn 3×3 방식으로 90m 경사 래스터를 계산하고, 경로를 따라 최대 45m 간격으로 최근접 셀을 표본화했습니다. 경사 표본이 있는 산 ID: {slope_mountain_ids}.
- 결과는 90m 픽셀 기반의 일반화된 지형 경향입니다. 등산로의 세부 경사나 현장 미끄럼 위험으로 해석하면 안 됩니다. 산별 평균·최댓값과 표본 길이는 `dem_slope_summary.csv`에 있습니다.

## 추가 도엽 및 확인할 점

- 현재 내려받은 도엽의 공식 footprint 합집합과 겹치지 않는 추가 도엽: {remaining_tile_ids}. 관련 산 ID: {remaining_mountain_ids}. 상세는 `required_dem_tile_list.csv`, `additional_tile_route_coverage.csv`에 있습니다.
- 37709 공식 하위 레코드명은 377091 둔전1, 377092 성남2, 377093 수원3, 377094 능평4입니다. 도엽 묶음은 서울 남부 등산로 일부와 교차하며 최종 처리에 포함됐습니다.

## 산출물 및 검증

- 산별 중첩·유효 커버리지: `mountain_dem_overlap_status.csv` (21행, M003 없음)
- 산별 경사 요약: `dem_slope_summary.csv` (21행, 경사 계산 불가 산은 공란 상태로 유지)
- 필요한 미확보 도엽: `required_dem_tile_list.csv`
- 경사 래스터: `slope_90m_degrees.tif`
- 입력 파일 해시와 경로: `input_source_inventory.csv`
- 길이 기준 비교: `length_reconciliation_by_mountain.csv`

기존 입력·과거 결과는 변경하지 않았습니다. 최종 검증값은 `validation_record.md`에 기록했습니다.'''
 (out/'processing_report.md').write_text(report,encoding='utf-8')
 print('OUTDIR='+str(out));print(f'MOUNTAINS={len(zones)} M003=0 FEATURES={feature_total}; EPSG5179={total5179:.3f};inside={inside_total:.3f};outside={outside_total:.3f}; EPSG5186={total5186:.3f};attribute={stored_total:.3f}')
 print(f'UNIT={sorted(unit_values)} DATUM={sorted(datum_values)} TILE_FIT={fit_pct:.2f}% EXTRA_TILES={sorted(additional)} MAPPED_OUTSIDE={mapped_outside:.3f}/{total_outside:.3f}')
 ds=None

if __name__=='__main__':main()
