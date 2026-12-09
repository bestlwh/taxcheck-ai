from pathlib import Path
import io,json,pandas as pd
from fastapi import FastAPI,UploadFile,File,Form,HTTPException
from fastapi.responses import FileResponse,StreamingResponse
from engine import analyze, COLS
ROOT=Path(__file__).parent
app=FastAPI(title='TaxCheck AI v1.2.2')
@app.get('/')
def home():return FileResponse(ROOT/'index.html')
@app.get('/api/metrics')
def metrics():return json.loads((ROOT/'models/metrics.json').read_text())
@app.get('/api/demo')
def demo():return analyze(pd.read_csv(ROOT/'data/history.csv'),pd.read_csv(ROOT/'data/current.csv'),'2025-12')
@app.get('/api/sample/{kind}')
def sample(kind:str):
 if kind not in ('history','current'):raise HTTPException(404)
 return FileResponse(ROOT/'data'/f'{kind}.csv',filename=f'{kind}_sample.csv')
async def read(file, label):
 data=await file.read(15*1024*1024+1)
 if len(data)>15*1024*1024:raise ValueError(label+': 파일당 최대 15MB')
 if not data:raise ValueError(label+': 빈 파일입니다.')
 # Detect actual file contents, since some browsers omit or alter filenames.
 if data.startswith(b'PK\x03\x04'):
  import zipfile
  try:
   with zipfile.ZipFile(io.BytesIO(data)) as z:
    if 'xl/workbook.xml' not in z.namelist():raise ValueError('ZIP 압축을 먼저 해제한 후 CSV 또는 XLSX 파일을 선택하세요.')
    if sum(i.file_size for i in z.infolist())>100*1024*1024:raise ValueError('압축 해제된 파일이 너무 큽니다.')
   return pd.read_excel(io.BytesIO(data),engine='openpyxl')
  except ValueError as e:raise ValueError(label+': '+str(e)) from e
  except Exception as e:raise ValueError(label+': XLSX 파일을 읽을 수 없습니다.') from e
 if data.startswith(b'\xd0\xcf\x11\xe0'):
  raise ValueError(label+': 구형 XLS 형식은 Excel에서 XLSX로 저장해 주세요.')
 encodings=['utf-16'] if data.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','cp949']
 for encoding in encodings:
  try:
   decoded=data.decode(encoding)
  except UnicodeDecodeError:continue
  if '\x00' in decoded:break
  try:
   df=pd.read_csv(io.StringIO(decoded))
   if len(df.columns)<2:raise ValueError('CSV 열 구분 또는 파일 형식 확인')
   return df
  except Exception as e:raise ValueError(label+': CSV 내용을 읽을 수 없습니다. CSV 또는 XLSX 양식인지 확인하세요.') from e
 raise ValueError(label+': CSV 또는 XLSX 파일 내용을 읽을 수 없습니다.')
@app.post('/api/analyze')
async def upload(history:UploadFile=File(...),current:UploadFile=File(...),month:str=Form(...)):
 try:return analyze(await read(history,'과거 전표'),await read(current,'당월 전표'),month)
 except Exception as e:raise HTTPException(400,str(e))
@app.post('/api/export')
def export(body:dict):
 if len(body.get('전표',[]))>50000 or len(body.get('정기거래',[]))>50000:raise HTTPException(400,'최대 50,000건')
 b=io.BytesIO()
 with pd.ExcelWriter(b,engine='openpyxl') as w:
  for key,name in [('전표','전표 검토내역'),('정기거래','정기 거래 누락 의심')]:
   d=pd.DataFrame(body.get(key,[])).rename(columns={'과거기장내역':'과거 전표내역','이전중앙값':'과거 거래금액 중앙값','형식점검':'전표 입력 오류','우선검토':'검토 대상','추천계정과목':'추천 계정과목','확인구분':'확인 구분','확인사항':'확인사항','검토결과':'검토 결과','이전계정과목':'과거 계정과목'})
   for c in d.select_dtypes(include='object'):d[c]=d[c].map(lambda x:"'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
   d.to_excel(w,index=False,sheet_name=name);ws=w.sheets[name];ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
   for col in ws.columns:
    letter=col[0].column_letter;ws.column_dimensions[letter].width=min(55,max(13,len(str(col[0].value))*2+4))
 b.seek(0);return StreamingResponse(b,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=TaxCheck_review.xlsx'})

# Corporate tax adjustment pilot (separate from voucher ML).
from tax_engine import scan_ledger,depreciation,summarize
import csv
TAX_COLS=['거래일자','계정과목','적요','차변금액','대변금액']
TAX_DEMO=[
 ['2026-12-31','법인세비용','당기 법인세 비용 계상',12000000,0],
 ['2026-03-31','미지급법인세','법인세 납부',12000000,0],
 ['2026-06-30','세금과공과','자동차세',520000,0],
 ['2026-08-13','세금과공과','주정차 과태료',80000,0],
 ['2026-09-30','세금과공과','재산세',1250000,0],
 ['2026-10-25','잡손실','부가가치세 가산세',350000,0],
 ['2026-08-31','선급법인세','법인세 중간예납',3000000,0],
 ['2026-12-31','감가상각비','기계장치 감가상각비',25000000,0]]
def demo_ledger():return pd.DataFrame(TAX_DEMO,columns=TAX_COLS)
@app.get('/tax')
def tax_home():return FileResponse(ROOT/'tax.html',headers={'Cache-Control':'no-store'})
@app.get('/api/tax/demo')
def tax_demo():return scan_ledger(demo_ledger())
@app.get('/api/tax/sample')
def tax_sample():
 b=io.StringIO();w=csv.writer(b);w.writerow(TAX_COLS);w.writerows(TAX_DEMO)
 return StreamingResponse(io.BytesIO(b.getvalue().encode('utf-8-sig')),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=tax_ledger_sample.csv'})
@app.post('/api/tax/scan')
async def tax_scan(file:UploadFile=File(...)):
 try:return scan_ledger(await read(file,'계정별원장'))
 except Exception as e:raise HTTPException(400,str(e))
@app.post('/api/tax/depreciation')
def tax_depreciation(body:dict):
 try:return depreciation(body.get('book'),body.get('limit'),body.get('prior'))
 except (ValueError,TypeError) as e:raise HTTPException(400,str(e))
@app.post('/api/tax/summary')
def tax_summary(body:dict):
 try:return summarize(body.get('profit'),body.get('items'))
 except (ValueError,TypeError,AttributeError) as e:raise HTTPException(400,str(e))
@app.post('/api/tax/export')
def tax_export(body:dict):
 try:
  result=summarize(body.get('profit'),body.get('items'))
  overview=pd.DataFrame([{'항목':'법인명','내용':str(body.get('corp',''))[:100]},{'항목':'사업연도','내용':'2026-01-01 ~ 2026-12-31'},{'항목':'비고','내용':'검토용 집계표. 공식 신고서식 아님.'}]+[{'항목':k,'내용':v} for k,v in result.items() if k!='조정내역'])
  detail=pd.DataFrame(result['조정내역'],columns=['항목','조정구분','금액','소득처분','근거'])
  b=io.BytesIO()
  with pd.ExcelWriter(b,engine='openpyxl') as w:
   for name,d in [('소득금액조정 검토표',overview),('조정내역',detail)]:
    for c in d.columns:d[c]=d[c].map(lambda x:"'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
    d.to_excel(w,index=False,sheet_name=name);ws=w.sheets[name];ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    for col in ws.columns:ws.column_dimensions[col[0].column_letter].width=28
  b.seek(0)
  return StreamingResponse(b,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=TaxCheck_corporate_tax.xlsx'})
 except (ValueError,TypeError,AttributeError) as e:raise HTTPException(400,str(e))

def _tax_smoke_test():
 rows=scan_ledger(demo_ledger())
 assert len(rows)==7
 assert sum(r['검토구분']=='손금불산입 검토' for r in rows)==3
 assert sum(r['검토구분']=='비용 계상 여부 확인' for r in rows)==2
 a=depreciation(25000000,18000000,3000000)
 assert a['당기상각부인액']==7000000 and a['차기이월상각부인액']==10000000
 b=depreciation(10000000,18000000,3000000)
 assert b['시인부족액']==8000000 and b['당기추인액']==3000000 and b['차기이월상각부인액']==0
 c=depreciation(18000000,18000000,3000000)
 assert c['당기추인액']==0 and c['차기이월상각부인액']==3000000
 d=summarize(150000000,[{'id':'1','항목':'법인세 등','조정구분':'손금불산입','금액':12430000,'소득처분':'기타사외유출'},{'id':'2','항목':'감가상각비','조정구분':'손금불산입','금액':7000000,'소득처분':'유보'},{'id':'3','항목':'상각부인액 추인','조정구분':'손금산입','금액':2000000,'소득처분':'△유보'}])
 assert d['조정후소득금액']==167430000
 try:depreciation(-1,0,0)
 except ValueError:pass
 else:raise AssertionError('Negative depreciation accepted')
 print('Corporate tax startup checks passed',flush=True)
_tax_smoke_test()

from tax_engine import entertainment, donation, vehicle, extended_checks
extended_checks()
@app.post('/api/tax/extra/{kind}')
def tax_extra(kind:str,body:dict):
 fn={'entertainment':entertainment,'donation':donation,'vehicle':vehicle}.get(kind)
 if fn is None:raise HTTPException(404)
 try:return fn(body)
 except (ValueError,TypeError,AttributeError) as e:raise HTTPException(400,str(e))
